# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime
from pathlib import Path


STYLE_SPECS = [
    ("BookChapterTitle", 1),
    ("BookBackMatterTitle", 1),
    ("BookPrintedPageNumber", 9),
    ("BookSectionTitle", 2),
]

PROJECT_DIRS = [
    "00_original",
    "01_working_docx",
    "02_chapter_map",
    "03_split_output_docx",
    "04_audit_reports",
    "input_pdfs",
    "01_markitdown_raw",
    "02_markitdown_cleaned",
    "markitdown_test",
    "translated_chapters_md",
    "translation_logs",
]


def safe_name(path: Path) -> str:
    return path.stem.replace(" ", "_")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def create_chapter_map_template(path: Path) -> None:
    if path.exists():
        return
    template = [
        {
            "id": "CH_01",
            "output": "01-Chapter-Title.docx",
            "title": "1 Chapter Title",
            "start_printed_page": 1,
            "end_printed_page": 20,
            "start_bookmark": "CH_01_START",
            "end_bookmark": "CH_01_END",
            "type": "body",
        },
        {
            "id": "BACK_NOTES",
            "output": "Notes.docx",
            "title": "Notes",
            "start_printed_page": 241,
            "end_printed_page": 258,
            "start_bookmark": "BACK_NOTES_START",
            "end_bookmark": "BACK_NOTES_END",
            "type": "back_matter",
        },
    ]
    path.write_text(json.dumps(template, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ensure_word_styles(docx_path: Path, visible: bool) -> dict:
    try:
        import win32com.client  # type: ignore
    except ImportError:
        return {"ok": False, "message": "pywin32 is not installed. Run: python -m pip install pywin32"}

    word = None
    try:
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = visible
        doc = word.Documents.Open(str(docx_path.resolve()))

        existing = {doc.Styles(i).NameLocal for i in range(1, doc.Styles.Count + 1)}
        created = []
        for style_name, outline_level in STYLE_SPECS:
            if style_name not in existing:
                style = doc.Styles.Add(Name=style_name, Type=1)
                created.append(style_name)
            else:
                style = doc.Styles(style_name)

            style.ParagraphFormat.OutlineLevel = outline_level
            if style_name == "BookChapterTitle":
                style.ParagraphFormat.PageBreakBefore = True
                style.ParagraphFormat.KeepWithNext = True
                style.ParagraphFormat.KeepTogether = True

        stats = {
            "sections": doc.Sections.Count,
            "paragraphs": doc.Paragraphs.Count,
            "tables": doc.Tables.Count,
            "inline_shapes": doc.InlineShapes.Count,
            "shapes": doc.Shapes.Count,
            "footnotes": doc.Footnotes.Count,
            "endnotes": doc.Endnotes.Count,
            "bookmarks": doc.Bookmarks.Count,
        }
        bookmark_names = [doc.Bookmarks(i).Name for i in range(1, doc.Bookmarks.Count + 1)]
        doc.Save()
        doc.Close(False)
        return {"ok": True, "created_styles": created, "stats": stats, "bookmarks": bookmark_names}
    except Exception as exc:
        return {"ok": False, "message": str(exc)}
    finally:
        if word is not None:
            word.Quit()


def validate_chapter_map(map_path: Path, bookmarks: list[str]) -> list[str]:
    if not map_path.exists():
        return ["No chapter_map.json found yet. Fill 02_chapter_map/chapter_map.template.json first."]
    try:
        chapters = json.loads(map_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"Could not read chapter_map.json: {exc}"]

    bookmark_set = set(bookmarks)
    issues = []
    for item in chapters:
        for key in ("start_bookmark", "end_bookmark"):
            name = item.get(key)
            if name and name not in bookmark_set:
                issues.append(f"Missing bookmark: {name} for {item.get('id', item.get('title', 'unknown'))}")
    return issues or ["All chapter_map bookmarks were found."]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-docx", required=True)
    parser.add_argument("--project-dir", default=".")
    parser.add_argument("--book-name", default="")
    parser.add_argument("--chapter-map", default="")
    parser.add_argument("--visible-word", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    project = Path(args.project_dir).resolve()
    source = Path(args.source_docx).resolve()
    if not source.exists():
        raise FileNotFoundError(source)

    for dirname in PROJECT_DIRS:
        (project / dirname).mkdir(parents=True, exist_ok=True)

    book_name = args.book_name or safe_name(source)
    original_copy = project / "00_original" / source.name
    working_copy = project / "01_working_docx" / f"{book_name}_分章切分准备版.docx"

    if args.overwrite or not original_copy.exists():
        shutil.copy2(source, original_copy)
    if args.overwrite or not working_copy.exists():
        shutil.copy2(source, working_copy)

    template_path = project / "02_chapter_map" / "chapter_map.template.json"
    create_chapter_map_template(template_path)

    chapter_map = Path(args.chapter_map).resolve() if args.chapter_map else project / "02_chapter_map" / "chapter_map.json"
    word_result = ensure_word_styles(working_copy, args.visible_word)
    bookmarks = word_result.get("bookmarks", []) if word_result.get("ok") else []
    map_issues = validate_chapter_map(chapter_map, bookmarks)

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    report_lines = [
        "Word preparation report",
        f"Generated: {timestamp}",
        f"Source: {source}",
        f"Original copy: {original_copy}",
        f"Working copy: {working_copy}",
        f"Chapter map: {chapter_map if chapter_map.exists() else template_path}",
        "",
        "Word COM result:",
        json.dumps(word_result, ensure_ascii=False, indent=2),
        "",
        "Chapter map / bookmark audit:",
        *map_issues,
    ]
    write_text(project / "04_audit_reports" / "word_prepare_report.txt", "\n".join(report_lines) + "\n")

    risk_lines = [
        "Risk audit",
        "Review manually if shapes/text boxes are high, if the chapter titles are inside shapes, or if Word COM failed.",
        "",
        json.dumps(word_result.get("stats", {}), ensure_ascii=False, indent=2),
    ]
    write_text(project / "04_audit_reports" / "risk_audit.txt", "\n".join(risk_lines) + "\n")

    print(f"Prepared project: {project}")
    print(f"Working copy: {working_copy}")
    print(f"Report: {project / '04_audit_reports' / 'word_prepare_report.txt'}")


if __name__ == "__main__":
    main()
