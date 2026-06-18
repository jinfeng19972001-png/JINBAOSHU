# Word Preparation Rules

Use this reference when the source is a rough Word document and chapter DOCX files do not yet exist.

## Goal

Prepare the original Word file so chapters can be split without rebuilding the body text. Preserve original content, formatting, headers, footers, notes, red marks, images, tables, text boxes, and printed page numbers as much as possible.

## Directory Layout

```text
00_original/
01_working_docx/
02_chapter_map/
03_split_output_docx/
04_audit_reports/
scripts/
```

## Stable Principles

- Do not edit the original file directly.
- Do not OCR or rewrite body text during Word preparation.
- Do not convert Word to Markdown before splitting Word.
- Use Word-native structure where possible: styles, section breaks, bookmarks, footnotes/endnotes.
- Use `chapter_map.json` as the source of truth for output names, printed page ranges, and bookmark names.

## Required Styles

- `BookChapterTitle`: true chapter title only. Not for table of contents, headers, footers, or section headings.
- `BookBackMatterTitle`: Notes, References, Index, or other back matter.
- `BookPrintedPageNumber`: printed page-number paragraphs inside the main text flow.
- `BookSectionTitle`: headings inside chapters; not split boundaries.

## Bookmark Convention

Use `START` and `END` bookmarks for every output unit.

```text
CH_01_START / CH_01_END
CH_02_START / CH_02_END
...
BACK_NOTES_START / BACK_NOTES_END
```

`START` goes at the chapter title paragraph. `END` goes immediately before the next chapter title, or before Notes/References/Index for the final body chapter.

## chapter_map.json

Minimal item:

```json
{
  "id": "CH_01",
  "output": "01-Chapter-Title.docx",
  "title": "1 Chapter Title",
  "start_printed_page": 1,
  "end_printed_page": 20,
  "start_bookmark": "CH_01_START",
  "end_bookmark": "CH_01_END",
  "type": "body"
}
```

## Checks Before Splitting

- Each chapter title is a separate paragraph in the main document flow.
- Each true chapter title uses `BookChapterTitle`.
- Contents-page titles do not use `BookChapterTitle`.
- A next-page section break appears before each chapter title.
- `chapter_map.json` bookmarks exist in the Word document.
- High shape/text-box/table counts are reported as risks, not silently ignored.
