# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, field
from pathlib import Path

import fitz

from chapter_config import selected_chapters


ROOT = Path(__file__).resolve().parent
TEST_DIR = ROOT / "markitdown_test"
INPUT_DIR = ROOT / "02_markitdown_cleaned"
PDF_DIR = ROOT / "input_pdfs"
PAGE_MARKER = "【原文第 {page}页】"
PAGE_MARKER_RE = re.compile(r"^【原文第\s*(\d+)\s*页】\s*$", re.M)


@dataclass
class Page:
    number: int
    paragraphs: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    fixes: list[str] = field(default_factory=list)
    suspects: list[str] = field(default_factory=list)
    source_pdf_page: int | None = None


def one_line(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"([A-Za-z])-\s+([a-z])", r"\1\2", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def sentence_complete(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    final_word = stripped.split()[-1].strip(".,;:!?\"'“”‘’()[]").lower()
    if final_word in {"in", "of", "to", "with", "and", "or", "the", "a", "an", "for", "by", "from"}:
        return False
    return bool(re.search(r'[.!?][)"”’\]]?$', stripped))


def split_first_sentence(text: str) -> tuple[str, str]:
    for match in re.finditer(r'[.!?][)"”’\]]?(?=\s+[A-Z“"]|$)', text):
        return text[: match.end()].strip(), text[match.end() :].strip()
    return text.strip(), ""


def likely_noise(text: str, page_no: int, chapter_title: str) -> bool:
    compact = re.sub(r"\s+", " ", text).strip()
    if not compact:
        return True
    if compact == str(page_no):
        return True
    if compact.lower() in {"contents", "notes", "index"}:
        return True
    if re.fullmatch(r"[ivxlcdmIVXLCDM]{1,8}", compact):
        return True
    title_words = [w for w in re.findall(r"[A-Za-z]+", chapter_title.lower()) if len(w) > 3]
    if title_words and len(compact) < 90:
        hits = sum(1 for word in title_words if word in compact.lower())
        if hits >= max(2, min(4, len(title_words))):
            return True
    if re.fullmatch(rf"{page_no}\s+.+|.+\s+{page_no}", compact) and len(compact) < 90:
        return True
    return False


def mark_probable_endnotes(text: str) -> str:
    citation_abbrevs = r"(THN|EHU|ECHU|LDH|PC|PHK|PP|MFP|NE|EPM|T|E|D|NHR)"
    pattern = re.compile(r"([a-zA-Z\)\]”’\".;:])(\d{1,2})(?=(\s|$))")

    def repl(match: re.Match[str]) -> str:
        prefix = text[max(0, match.start() - 35): match.start()]
        token = prefix + match.group(1)
        if re.search(rf"{citation_abbrevs}\s*$", token):
            return match.group(0)
        if re.search(r"\b[IVXivx]+(?:\.[ivx]+)+\.$", token):
            return match.group(0)
        return f"{match.group(1)}（疑似尾注{match.group(2)}）"

    return pattern.sub(repl, text)


def collect_pages(chapter: dict) -> list[Page]:
    pdf_path = PDF_DIR / f"{chapter['file_stem']}.pdf"
    if not pdf_path.exists():
        raise FileNotFoundError(pdf_path)

    start = int(chapter["body_start"])
    end = int(chapter["body_end"])
    doc = fitz.open(pdf_path)
    pages: list[Page] = []
    for local_index, pdf_page in enumerate(doc, start=0):
        page_no = start + local_index
        if page_no > end:
            break
        page = Page(number=page_no, source_pdf_page=local_index + 1)
        for block in pdf_page.get_text("blocks", sort=True):
            text = one_line(block[4])
            if likely_noise(text, page_no, chapter["title"]):
                if text:
                    page.removed.append(text)
                continue
            if re.search(r"(?i)^notes\b|^index\b|notes to pages", text):
                page.fixes.append("遇到 Notes/Index 标记，已停止该页后续正文抽取。")
                break
            page.paragraphs.append(mark_probable_endnotes(text))
        pages.append(page)
    return pages


def repair_cross_page_sentences(pages: list[Page]) -> None:
    for current, nxt in zip(pages, pages[1:]):
        if not current.paragraphs or not nxt.paragraphs:
            continue
        if sentence_complete(current.paragraphs[-1]):
            continue
        prefix, rest = split_first_sentence(nxt.paragraphs[0])
        if not prefix:
            current.suspects.append(f"第 {current.number} 页末疑似跨页断句，但下一页无法定位句末。")
            continue
        current.paragraphs[-1] = f"{current.paragraphs[-1]} {prefix}".strip()
        if rest:
            nxt.paragraphs[0] = rest
        else:
            nxt.paragraphs.pop(0)
        current.fixes.append(f"跨页续接：从第 {nxt.number} 页开头补全第 {current.number} 页页末句。")
        nxt.fixes.append(f"跨页续接：页首句片段已移交第 {current.number} 页。")


def render_pages(pages: list[Page]) -> str:
    lines: list[str] = []
    for page in pages:
        lines.append(PAGE_MARKER.format(page=page.number))
        lines.append("")
        for para in page.paragraphs:
            lines.append(para)
            lines.append("")
    return "\n".join(lines).strip() + "\n"


def write_reports(chapter: dict, pages: list[Page], repaired_text: str) -> None:
    stem = chapter["file_stem"]
    report = TEST_DIR / f"repair_report_{stem}.md"
    suspect = TEST_DIR / f"suspect_list_{stem}.md"
    audit = TEST_DIR / f"page_boundary_audit_{stem}.md"
    input_md = INPUT_DIR / f"{stem}.markitdown.cleaned.md"
    pdf_path = PDF_DIR / f"{stem}.pdf"

    auto_lines = []
    for page in pages:
        auto_lines.extend(f"- 第 {page.number} 页：{item}" for item in page.fixes)
        auto_lines.extend(f"- 第 {page.number} 页：删除疑似页眉/页码：{item}" for item in page.removed[:5])

    report.write_text(
        "\n".join(
            [
                f"# repair_report_{stem}",
                "",
                "## 范围",
                "",
                f"- 章节：{chapter['title']}",
                f"- 输入 cleaned：`{input_md}`",
                f"- PDF：`{pdf_path}`",
                f"- 处理范围：原 PDF 页 {chapter['body_start']}-{chapter['body_end']}。",
                "",
                "## 自动修复",
                "",
                "\n".join(auto_lines) if auto_lines else "- 无",
                "",
                "## 未执行事项",
                "",
                "- 未翻译。",
                "- 未调用任何翻译 API。",
                "- 未把 Notes 全文插入正文。",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    suspect_lines = [f"# suspect_list_{stem}", ""]
    has_suspect = False
    for page in pages:
        if page.suspects:
            has_suspect = True
            suspect_lines.append(f"## 第 {page.number} 页")
            suspect_lines.extend(f"- {item}" for item in page.suspects)
            suspect_lines.append("")
    if not has_suspect:
        suspect_lines.append("- 未发现必须人工确认的问题。")
    suspect.write_text("\n".join(suspect_lines) + "\n", encoding="utf-8")

    observed = [int(m.group(1)) for m in PAGE_MARKER_RE.finditer(repaired_text)]
    expected = list(range(int(chapter["body_start"]), int(chapter["body_end"]) + 1))
    audit_lines = [
        f"# page_boundary_audit_{stem}",
        "",
        f"- 页码连续性：{'是' if observed == expected else '否'}",
        f"- 预期页码：{expected[0]}-{expected[-1]}",
        f"- 实际页码：{observed[0] if observed else '无'}-{observed[-1] if observed else '无'}",
        "",
        "| 页码 | 段落数 | 删除项数 | 可疑项数 |",
        "|---|---:|---:|---:|",
    ]
    for page in pages:
        audit_lines.append(f"| {page.number} | {len(page.paragraphs)} | {len(page.removed)} | {len(page.suspects)} |")
    audit.write_text("\n".join(audit_lines) + "\n", encoding="utf-8")


def repair_chapter(chapter: dict) -> None:
    TEST_DIR.mkdir(parents=True, exist_ok=True)
    pages = collect_pages(chapter)
    repair_cross_page_sentences(pages)
    repaired = render_pages(pages)
    out_path = TEST_DIR / f"repaired_{chapter['file_stem']}.auto.md"
    out_path.write_text(repaired, encoding="utf-8")
    write_reports(chapter, pages, repaired)
    print(f"Wrote {out_path}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default=None)
    args = parser.parse_args()

    chapters = selected_chapters(args.only)
    if not chapters:
        raise RuntimeError("No chapters selected. Check chapter_config.json or --only.")
    for chapter in chapters:
        repair_chapter(chapter)


if __name__ == "__main__":
    main()
