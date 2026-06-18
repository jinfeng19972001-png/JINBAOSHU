import argparse
import os
import re
import sys
import time
from pathlib import Path

try:
    import fitz
except ImportError as exc:
    raise SystemExit("PyMuPDF is required: pip install pymupdf") from exc

try:
    from openai import OpenAI
except ImportError as exc:
    raise SystemExit("openai is required: pip install openai") from exc


DEFAULT_DASHSCOPE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_MODEL = "qwen3.7-plus-2026-05-26"


SYSTEM_PROMPT = """You are a careful scholarly translator.
Translate PDF body text into clean Markdown.
For Chinese output: use short, plain, modern Chinese sentences. Do not sound ornate.
Be faithful and complete. Do not summarize, omit arguments, or add explanations.
Split overloaded English sentences when needed. Keep terms consistent.
Preserve names, work titles, citation abbreviations, and page references.
Output only the translated page text."""


def compact(text: str) -> str:
    return " ".join(text.split())


def normalize_text(text: str) -> str:
    text = text.replace("\r", "\n").replace("\u2010", "-")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"-\n(?=[a-z])", "", text)
    text = re.sub(r"(?<![.!?:;\"')\]])\n(?=[A-Za-z\[\(\"])", " ", text)
    text = re.sub(r"\n(?=[,.;:])", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def is_notice(text: str) -> bool:
    s = compact(text)
    notices = [
        "This content downloaded from",
        "All use subject to JSTOR",
        "Your use of the JSTOR archive",
        "Terms & Conditions of Use",
        "Stable URL:",
        "REFERENCES Linked references",
    ]
    return any(n in s for n in notices)


def is_probable_header(text: str, y0: float, page_height: float) -> bool:
    s = compact(text)
    if y0 > page_height * 0.12:
        return False
    if re.fullmatch(r"\d{1,4}", s):
        return True
    if re.match(r"^\d{1,4}\s+[A-Z][A-Z -]{8,}$", s):
        return True
    if re.search(r"\b\d{2,4}\b$", s) and len(s) < 90:
        return True
    upper = re.sub(r"[^A-Z ]", "", s)
    return len(s) < 120 and len(upper) > 12 and upper.strip() == s.upper().strip()


def starts_footnote(text: str, y0: float, page_height: float) -> bool:
    if y0 < page_height * 0.52:
        return False
    s = compact(text)
    if re.match(r"^\d{1,3}\s+[A-Z\"'‘“]", s):
        return True
    if re.match(r"^['‘]\s*[A-Z]", s):
        return True
    if re.match(r"^[*†‡]\s+", s):
        return True
    if y0 > page_height * 0.55 and re.match(r"^[A-Z][A-Za-z-]+,[^0-9]{0,4}[0-9]+", s):
        return True
    if y0 > page_height * 0.55 and re.match(r"^[I1][ ]+On", s):
        return True
    if y0 > page_height * 0.69 and re.search(
        r"\b(op\. cit\.|ibid\.|pp?\.|ed\.|tr\.|vols?\.|University Press|Journal|Review|History and Theory)\b",
        s,
    ):
        return True
    return False


def extract_pages(pdf_path: Path, args: argparse.Namespace) -> list[tuple[int, str]]:
    doc = fitz.open(pdf_path)
    start = args.start_page or 1
    end = args.end_page or doc.page_count
    pages: list[tuple[int, str]] = []

    for page_no in range(start, end + 1):
        page = doc[page_no - 1]
        blocks = sorted(page.get_text("blocks"), key=lambda item: (item[1], item[0]))
        body_blocks: list[str] = []
        in_footnotes = False

        for block in blocks:
            x0, y0, x1, y1, text, *_ = block
            if not text.strip() or is_notice(text):
                continue
            if is_probable_header(text, y0, page.rect.height):
                continue
            if not args.include_footnotes and starts_footnote(text, y0, page.rect.height):
                in_footnotes = True
            if in_footnotes and not args.include_footnotes:
                continue
            cleaned = normalize_text(text)
            if cleaned:
                body_blocks.append(cleaned)

        page_text = normalize_text("\n\n".join(body_blocks))
        if page_text:
            pages.append((page_no, page_text))
    return pages


def make_client(args: argparse.Namespace) -> OpenAI:
    api_key = args.api_key or os.environ.get("DASHSCOPE_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise SystemExit("Set DASHSCOPE_API_KEY or OPENAI_API_KEY, or pass --api-key.")

    base_url = args.base_url
    if not base_url:
        base_url = DEFAULT_DASHSCOPE_BASE_URL if os.environ.get("DASHSCOPE_API_KEY") else None
    return OpenAI(api_key=api_key, base_url=base_url, timeout=args.timeout)


def model_name(args: argparse.Namespace) -> str:
    return (
        args.model
        or os.environ.get("TRANSLATE_MODEL")
        or os.environ.get("QWEN_MODEL")
        or os.environ.get("OPENAI_MODEL")
        or DEFAULT_MODEL
    )


def translate_page(client: OpenAI, model: str, text: str, args: argparse.Namespace) -> str:
    prompt = f"""Target language: {args.target}
Style note: {args.style}

Translate this PDF page body. Output only the translation.

【原文第 {args.current_page}页】

{text}"""

    last_error: Exception | None = None
    for attempt in range(1, args.retries + 1):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                temperature=args.temperature,
            )
            return (response.choices[0].message.content or "").strip()
        except Exception as exc:
            last_error = exc
            if attempt >= args.retries:
                break
            wait = min(60, attempt * 5)
            print(f"page {args.current_page}: attempt {attempt} failed: {exc}; retry in {wait}s", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"page {args.current_page} failed after {args.retries} attempts: {last_error}")


def strip_existing_marker(text: str) -> str:
    return re.sub(r"^【原文第\s*\d+\s*页】\s*", "", text.strip()).strip()


def write_merged(output_path: Path, title: str, page_files: list[tuple[int, Path]]) -> None:
    parts = []
    for page_no, page_file in page_files:
        translated = strip_existing_marker(page_file.read_text(encoding="utf-8"))
        parts.append(f"【原文第 {page_no}页】\n\n{translated}")
    output_path.write_text(f"# {title}\n\n" + "\n\n".join(parts) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract PDF body text and translate it to Markdown.")
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--target", default="zh", help="Target language, default: zh")
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--cache-dir", type=Path, default=None)
    parser.add_argument("--start-page", type=int, default=None)
    parser.add_argument("--end-page", type=int, default=None)
    parser.add_argument("--include-footnotes", action="store_true")
    parser.add_argument("--extract-only", action="store_true")
    parser.add_argument("--model", default=None)
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--retries", type=int, default=4)
    parser.add_argument("--temperature", type=float, default=0.2)
    parser.add_argument(
        "--style",
        default="一句话尽量简单，平白通俗，不要故作文绉绉。但必须忠实、完整，不删减，不概括。必要时把英文长句拆成更清楚的中文短句，术语前后一致。",
    )
    args = parser.parse_args()

    pdf_path = args.pdf.resolve()
    if not pdf_path.exists():
        raise SystemExit(f"PDF not found: {pdf_path}")

    output_dir = (args.output_dir or pdf_path.parent).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{pdf_path.stem}.md"
    cache_dir = (args.cache_dir or (pdf_path.parent / "_pdf_translate_cache" / pdf_path.stem)).resolve()
    cache_dir.mkdir(parents=True, exist_ok=True)

    pages = extract_pages(pdf_path, args)
    if not pages:
        raise SystemExit("No selectable body text was extracted. OCR may be required.")

    source_path = cache_dir / "extracted_source.md"
    source_path.write_text(
        "\n\n".join(f"【原文第 {page_no}页】\n\n{text}" for page_no, text in pages) + "\n",
        encoding="utf-8",
    )
    print(f"extracted {len(pages)} pages -> {source_path}", flush=True)

    if args.extract_only:
        return

    client = make_client(args)
    model = model_name(args)
    page_files: list[tuple[int, Path]] = []
    for page_no, text in pages:
        page_file = cache_dir / f"page-{page_no:04d}.{args.target}.md"
        page_files.append((page_no, page_file))
        if page_file.exists() and page_file.read_text(encoding="utf-8").strip():
            print(f"reuse page {page_no}", flush=True)
            continue
        print(f"translate page {page_no}", flush=True)
        args.current_page = page_no
        translated = translate_page(client, model, text, args)
        page_file.write_text(translated + "\n", encoding="utf-8")

    write_merged(output_path, pdf_path.stem, page_files)
    print(f"wrote {output_path}", flush=True)


if __name__ == "__main__":
    main()
