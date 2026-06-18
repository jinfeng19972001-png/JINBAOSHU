from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import fitz


ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "input_pdfs"
CONFIG_PATH = ROOT / "chapter_config.json"


SKIP_TITLES = {"contents", "notes", "index"}
PART_RE = re.compile(r"^part\b", re.I)


def slugify(title: str, max_len: int = 80) -> str:
    title = title.replace(":", " ").replace("/", " ").replace("\\", " ")
    title = re.sub(r"[<>|?*\"]", "", title)
    title = re.sub(r"\s+", " ", title).strip(" .")
    return title[:max_len].rstrip(" .") or "Untitled"


def chapter_entries(toc: list[list], include_front_matter: bool) -> list[dict]:
    candidates = []
    for level, title, page in toc:
        clean = title.strip()
        key = clean.lower()
        if key in SKIP_TITLES or PART_RE.match(clean):
            continue
        if level == 2 or (include_front_matter and level == 1):
            candidates.append({"level": level, "title": clean, "source_start": int(page)})

    candidates.sort(key=lambda item: item["source_start"])
    return candidates


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-pdf", required=True)
    parser.add_argument("--prefix", required=True, help="Short book prefix for generated files, e.g. MsG or NHR.")
    parser.add_argument("--include-front-matter", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    source = Path(args.source_pdf).resolve()
    if not source.exists():
        raise FileNotFoundError(source)

    doc = fitz.open(source)
    toc = doc.get_toc()
    if not toc:
        raise RuntimeError("PDF has no table-of-contents bookmarks; create chapter_config.json manually.")

    entries = chapter_entries(toc, include_front_matter=args.include_front_matter)
    if not entries:
        raise RuntimeError("No chapter-like bookmarks found in the PDF TOC.")

    terminal_pages = [
        int(page)
        for level, title, page in toc
        if title.strip().lower() in {"notes", "index"} and int(page) > entries[0]["source_start"]
    ]
    book_end = min(terminal_pages) - 1 if terminal_pages else doc.page_count

    config = []
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    for index, entry in enumerate(entries, start=1):
        next_starts = [other["source_start"] for other in entries if other["source_start"] > entry["source_start"]]
        source_end = min(next_starts) - 1 if next_starts else book_end
        source_end = min(source_end, book_end, doc.page_count)
        if source_end < entry["source_start"]:
            continue

        file_stem = f"{args.prefix}_{index:02d}-{slugify(entry['title'])}"
        out_path = OUT_DIR / f"{file_stem}.pdf"
        if args.overwrite or not out_path.exists():
            chapter_doc = fitz.open()
            chapter_doc.insert_pdf(doc, from_page=entry["source_start"] - 1, to_page=source_end - 1)
            chapter_doc.save(out_path)
            chapter_doc.close()
            print(f"Wrote {out_path.name}: PDF pages {entry['source_start']}-{source_end}")
        else:
            print(f"Exists, skipped {out_path.name}")

        config.append(
            {
                "file_stem": file_stem,
                "title": entry["title"],
                "body_start": entry["source_start"],
                "body_end": source_end,
                "source_start": entry["source_start"],
                "source_end": source_end,
                "translate": True,
            }
        )

    CONFIG_PATH.write_text(json.dumps({"source_pdf": str(source), "chapters": config}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {CONFIG_PATH}")


if __name__ == "__main__":
    main()
