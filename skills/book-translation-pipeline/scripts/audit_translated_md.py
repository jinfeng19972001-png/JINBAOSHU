# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

from chapter_config import selected_chapters


ROOT = Path(__file__).resolve().parent
TRANSLATED_DIR = ROOT / "translated_chapters_md"
LOG_DIR = ROOT / "translation_logs"
PAGE_RE = re.compile(r"^【原文第\s*(\d+)\s*页】\s*$", re.M)
ENGLISH_WORD_RE = re.compile(r"\b[A-Za-z][A-Za-z'\-]{2,}\b")


def split_pages(text: str) -> list[tuple[int, str]]:
    matches = list(PAGE_RE.finditer(text))
    pages: list[tuple[int, str]] = []
    for i, match in enumerate(matches):
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        pages.append((int(match.group(1)), text[start:end].strip()))
    return pages


def normalize_for_similarity(text: str) -> str:
    text = PAGE_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def english_stats(text: str) -> tuple[int, int, float]:
    words = ENGLISH_WORD_RE.findall(text)
    tokens = re.findall(r"\w+", text)
    return len(words), len(tokens), len(words) / max(1, len(tokens))


def audit_file(target: Path, chapter: dict) -> list[dict]:
    text = target.read_text(encoding="utf-8", errors="ignore")
    pages = split_pages(text)
    observed = [page for page, _ in pages]
    expected = list(range(int(chapter["body_start"]), int(chapter["body_end"]) + 1))
    rows: list[dict] = []
    prev_page = None
    prev_body = ""

    for page_no, body in pages:
        flags = []
        english_count, token_count, ratio = english_stats(body)
        if page_no not in expected:
            flags.append("页码超范围")
        if observed.count(page_no) > 1:
            flags.append("重复页码")
        if not body.strip():
            flags.append("空页")
        if english_count >= 60 or ratio >= 0.25:
            flags.append("明显英文残留")
        if prev_page is not None:
            sim = SequenceMatcher(None, normalize_for_similarity(prev_body), normalize_for_similarity(body)).ratio()
            if sim >= 0.88 and len(body) > 200:
                flags.append(f"相邻页重复({prev_page})")
        rows.append(
            {
                "page": page_no,
                "english_words": english_count,
                "tokens": token_count,
                "english_ratio": f"{ratio:.3f}",
                "flags": flags or ["正常"],
            }
        )
        prev_page = page_no
        prev_body = body

    missing = [page for page in expected if page not in observed]
    if observed != expected:
        rows.insert(0, {"page": "chapter", "english_words": "", "tokens": "", "english_ratio": "", "flags": [f"页码不连续；缺页：{missing or '无'}"]})
    return rows


def write_report(chapter: dict, rows: list[dict], target: Path) -> None:
    stem = chapter["file_stem"]
    report = LOG_DIR / f"audit_report_{stem}.md"
    retry = LOG_DIR / f"retry_list_{stem}.json"
    retry_rows = [row for row in rows if row["flags"] != ["正常"]]
    lines = [
        f"# audit_report_{stem}",
        "",
        f"- 文件：`{target}`",
        f"- 预期页码：{chapter['body_start']}-{chapter['body_end']}",
        "",
        "| 页码 | 英文词数 | 总词数 | 英文占比 | 标记 |",
        "|---|---:|---:|---:|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['page']} | {row['english_words']} | {row['tokens']} | {row['english_ratio']} | {'；'.join(row['flags'])} |"
        )
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    retry.write_text(json.dumps(retry_rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {report}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default=None)
    parser.add_argument("--include-todo", action="store_true")
    args = parser.parse_args()

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    chapters = selected_chapters(args.only)
    if not chapters:
        raise RuntimeError("No chapters selected. Check chapter_config.json or --only.")

    for chapter in chapters:
        stem = chapter["file_stem"]
        candidates = [TRANSLATED_DIR / f"{stem}.zh.md"]
        if args.include_todo:
            candidates.append(TRANSLATED_DIR / f"{stem}.zh.todo.md")
        target = next((path for path in candidates if path.exists()), None)
        if not target:
            print(f"Skip {stem}: no translated file found")
            continue
        write_report(chapter, audit_file(target, chapter), target)


if __name__ == "__main__":
    main()
