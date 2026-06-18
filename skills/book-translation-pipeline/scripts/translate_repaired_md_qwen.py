# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

from chapter_config import selected_chapters


ROOT = Path(__file__).resolve().parent
SOURCE_DIR = ROOT / "markitdown_test"
OUTPUT_DIR = ROOT / "translated_chapters_md"
TMP_DIR = OUTPUT_DIR / "_offline_workspace"
LOG_DIR = ROOT / "translation_logs"
REPORT_CSV = LOG_DIR / "offline_translation_workspace_report.csv"
PAGE_MARKER_RE = re.compile(r"^【原文第\s*(\d+)\s*页】\s*$", re.M)


def split_pages(text: str) -> list[tuple[int, str]]:
    matches = list(PAGE_MARKER_RE.finditer(text))
    pages: list[tuple[int, str]] = []
    for i, match in enumerate(matches):
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        pages.append((int(match.group(1)), text[start:end].strip()))
    return pages


def source_path_for(stem: str) -> Path:
    return SOURCE_DIR / f"repaired_{stem}.auto.md"


def build_workspace(chapter: dict) -> list[dict[str, str]]:
    stem = chapter["file_stem"]
    source = source_path_for(stem)
    if not source.exists():
        raise FileNotFoundError(source)

    pages = split_pages(source.read_text(encoding="utf-8", errors="ignore"))
    chapter_dir = TMP_DIR / stem
    chapter_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, str]] = []

    for page_no, body in pages:
        out = chapter_dir / f"page_{page_no:03d}.zh.todo.md"
        if not out.exists():
            out.write_text(
                "\n".join(
                    [
                        f"【原文第 {page_no}页】",
                        "",
                        "[在这里写中文译文；保留上面的页码标记，删除本提示和下方英文原文。]",
                        "",
                        "## English source",
                        "",
                        body,
                        "",
                    ]
                ),
                encoding="utf-8",
            )
        rows.append({"chapter": stem, "page": str(page_no), "workspace_file": str(out)})

    merged = OUTPUT_DIR / f"{stem}.zh.todo.md"
    if not merged.exists():
        merged.write_text(
            f"# {chapter['title']}\n\n"
            f"离线翻译草稿工作台已生成在 `{chapter_dir}`。\n"
            "逐页翻译完成后，可把各页中文按页码合并到本文件，并保留 `【原文第 N页】` 标记。\n",
            encoding="utf-8",
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create an offline page-by-page translation workspace. This script does not call any external API."
    )
    parser.add_argument("--only", default=None)
    parser.add_argument("--make-workspace", action="store_true")
    args = parser.parse_args()

    if not args.make_workspace:
        raise SystemExit(
            "External API translation is disabled in this project. "
            "Run with --make-workspace to create page-by-page offline translation files."
        )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, str]] = []
    chapters = selected_chapters(args.only)
    if not chapters:
        raise RuntimeError("No chapters selected. Check chapter_config.json or --only.")
    for chapter in chapters:
        rows.extend(build_workspace(chapter))

    with REPORT_CSV.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["chapter", "page", "workspace_file"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {REPORT_CSV}")


if __name__ == "__main__":
    main()
