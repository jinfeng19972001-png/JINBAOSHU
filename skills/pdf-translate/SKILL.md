---
name: pdf-translate
description: Extract body text from PDF articles or book chapters and translate it into clean Markdown. Use when Codex needs to translate PDFs, produce same-name .md files, remove page headers/footers/footnotes/JSTOR notices, preserve page markers, resume interrupted translation jobs, or prepare plain readable Chinese translations from scholarly PDFs.
---

# PDF Translate

Use this skill when translating PDF articles or chapters into clean Markdown.

## Workflow

1. Inspect the PDF first: page count, whether text is selectable, where body text starts and ends, and whether there are recurring headers, footers, footnotes, watermarks, or download notices.
2. Prefer the bundled script:

```powershell
python "<skill_dir>\scripts\pdf_translate.py" "<input.pdf>" --target zh
```

3. For several files, run one file at a time unless the user explicitly wants batch work.
4. If the user asks to stop after one file, finish that file and do not begin the next.
5. Verify the output mechanically: Markdown exists, page markers are continuous, obvious download notices are absent, and logs do not show fatal errors.

## Translation Style

Default Chinese style: use simple, plain, readable sentences while staying faithful and complete. Split long English sentences when that makes the Chinese clearer. Keep terms consistent.

If the project contains reference translations, read a short sample before translating and incorporate the style in the prompt. Learn rhythm and terminology only; do not copy content.

## Script Notes

The script:

- Writes `<input stem>.md` next to the PDF by default.
- Creates a resumable cache under `_pdf_translate_cache/<input stem>/`.
- Prefixes every translated page with a Chinese source-page marker during final merge, even if the model omits it.
- Uses PyMuPDF (`fitz`) for text extraction.
- Uses an OpenAI-compatible chat API. It reads:
  - `DASHSCOPE_API_KEY` with default base URL `https://dashscope.aliyuncs.com/compatible-mode/v1`, or
  - `OPENAI_API_KEY` with default OpenAI base URL.
- Reads `QWEN_MODEL`, `OPENAI_MODEL`, or `TRANSLATE_MODEL`; otherwise defaults to `qwen3.7-plus-2026-05-26`.

Useful options:

```powershell
python "<skill_dir>\scripts\pdf_translate.py" "paper.pdf" --output-dir "." --target zh
python "<skill_dir>\scripts\pdf_translate.py" "paper.pdf" --start-page 2 --end-page 27
python "<skill_dir>\scripts\pdf_translate.py" "paper.pdf" --extract-only
python "<skill_dir>\scripts\pdf_translate.py" "paper.pdf" --include-footnotes
python "<skill_dir>\scripts\pdf_translate.py" "paper.pdf" --model "qwen3.7-plus-2026-05-26"
```

## Quality Rules

- Treat PDF page 1 with publisher/JSTOR metadata as non-body unless it contains article body.
- Remove recurring page headers, bare page numbers, download notices, and terms-of-use lines.
- Omit footnotes unless the user asks to preserve notes.
- Preserve citation abbreviations, page references, names, book titles, and quoted arguments.
- Do not summarize body text. Translate body text fully.
- If OCR is needed because text extraction is empty or badly scrambled, pause and report that OCR is required unless the user has already approved OCR.
