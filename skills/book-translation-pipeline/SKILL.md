---
name: book-translation-pipeline
description: Use for converting Hume research books or chapter PDFs into cleaned English Markdown, translated Chinese chapter Markdown, proof/audit reports, and optional final-polish outputs. Triggers when the user asks to prepare/split a messy Word/PDF book, run MarkItDown on chapter PDFs, repair reading order/page markers, translate repaired Markdown by page, proofread terminology, or audit translated chapter Markdown.
---

# Book Translation Pipeline

Use this skill for the established book workflow:

```text
rough Word / chapter PDFs
-> prepared chapter sources
-> MarkItDown Markdown
-> cleaned Markdown
-> repaired English Markdown
-> page-by-page Qwen translation
-> Chinese Markdown audit
```

Do not use exploratory OCR or direct PDF-to-translation unless MarkItDown or Word extraction fails and the user approves a fallback.

## First Action

Copy the bundled scripts into the active project directory before running them. The scripts use their own file location as the project root.

```powershell
python "<skill_dir>\scripts\install_pipeline_scripts.py" --project-dir "<project_dir>" --overwrite
```

Then run project-local copies from `<project_dir>`, not from the skill folder.

## Inputs

Common accepted starting points:

- One rough full-book `.docx`.
- Already split chapter `.docx` files.
- Already split chapter `.pdf` files.
- Already generated `repaired_*.auto.md` files.

Use the latest available stable input. Do not redo earlier stages unless needed.

## Stage 0: Rough Word Preparation

Use this stage when the source is a messy full-book Word file and chapter files do not yet exist.

Read `references/word-prep.md` only if the task involves preparing or splitting a rough Word file.

Run:

```powershell
python prepare_word_project.py --source-docx "<source.docx>" --project-dir "." --book-name "<book-name>"
```

This creates the standard project folders, copies the original into `00_original`, creates a working copy in `01_working_docx`, adds stable Word styles, creates a `chapter_map.template.json`, and writes preparation audits.

Next, ensure `chapter_map.json` is filled and chapter START/END bookmarks exist in the working Word file. Do not guess chapter boundaries when they are ambiguous.

## Stage 1: Split Word and Export PDF

If chapter DOCX files are needed:

```powershell
python split_docx_by_bookmarks_word_clean.py
```

If chapter PDFs are needed from chapter DOCX files:

```powershell
python 01_export_docx_to_pdf.py
```

Prefer Word COM for preserving formatting. If Word COM reports file corruption, do not force overwrite; write the failure into the audit and use the PDF/MarkItDown route where possible.

## Stage 1A: Split Bookmark-Based PDF Books

Use this stage when the source is a full-book PDF with table-of-contents bookmarks.

Put the source PDF in:

```text
00_original/
```

Run:

```powershell
python split_pdf_by_chapter.py --source-pdf "00_original/<book>.pdf" --prefix "<BOOKPREFIX>" --include-front-matter --overwrite
```

This writes chapter PDFs to `input_pdfs/` and creates `chapter_config.json`.
The project-local `chapter_config.py` loads `chapter_config.json`, so it should no longer contain hard-coded chapters from a previous book.

## Stage 2: MarkItDown Extraction

Put chapter PDFs in:

```text
input_pdfs/
```

Run:

```powershell
python batch_markitdown_convert.py
python clean_markitdown_outputs.py
```

Outputs:

```text
01_markitdown_raw/*.markitdown.raw.md
02_markitdown_cleaned/*.markitdown.cleaned.md
```

Do not feed PDFs directly into the translation model when cleaned Markdown exists.

## Stage 3: Repair English Markdown

Create or review `chapter_config.json` before repair. The project-local `chapter_config.py` reads it and treats it as the source of truth for:

- file stem
- chapter title
- body start page
- body end page
- whether to translate

Run the repair script:

```powershell
python repair_markitdown_reading_order.py
```

Expected outputs are repaired English files such as:

```text
markitdown_test/repaired_<BOOKPREFIX>_01-<Chapter Title>.auto.md
markitdown_test/repair_report_*.md
markitdown_test/suspect_list_*.md
markitdown_test/page_boundary_audit_*.md
```

Repair rules:

- Preserve English source meaning.
- Keep explicit page markers: `【原文第 xx页】`.
- Remove headers, footers, bare page numbers, and Notes from body output.
- Repair obvious MarkItDown reading-order errors and broken lines.
- Cross-page sentence rule: If a sentence starts at the end of page N and continues at the beginning of page N+1, repair it during the English repaired Markdown stage. Prefer assigning the complete sentence to page N, while keeping the page marker for page N+1. Record the merge in the repair report or suspect list. Do not rely on the translation model to resolve cross-page half sentences.
- Mark note references only as `（尾注N）` or `（疑似尾注N）`.
- Do not insert full Notes content.

## Stage 4: Translate Repaired Markdown In Background

If the user forbids external APIs, do not use Qwen/OpenAI/DashScope. Instead create a local page-by-page workspace:

```powershell
python translate_repaired_md_qwen.py --make-workspace
```

This creates `translated_chapters_md/_offline_workspace/**/*.zh.todo.md` files without making any network translation call.

If the user explicitly approves the API-backed workflow in a project that still has an API translator script, translate only `repaired_*.auto.md`; never re-read PDFs for translation.

Translation must run as a background job. Codex should start the job and return control to the user; do not wait for the whole book to finish in the active Codex turn.

Set API key through the environment:

```powershell
$env:DASHSCOPE_API_KEY="<key>"
$env:QWEN_MODEL="qwen-plus"
python start_background_translation.py --model "$env:QWEN_MODEL" -- python translate_repaired_md_qwen.py --resume
```

For API-backed projects, use Alibaba Cloud DashScope's OpenAI-compatible endpoint for Tongyi Qianwen/Qwen models:

```json
{
  "provider": "mirror",
  "mirror": {
    "base_url": "https://dashscope.aliyuncs.com/compatible-mode",
    "api_key": "PASTE_DASHSCOPE_API_KEY_HERE",
    "model": "qwen3.7-plus-2026-05-26"
  }
}
```

DashScope must use `/v1/chat/completions`. Do not probe or retry `/chat/completions`; that path is not available for DashScope and wastes retries.

For one chapter:

```powershell
python start_background_translation.py --model "$env:QWEN_MODEL" -- python translate_repaired_md_qwen.py --only "05-4 Reason and Induction" --resume
```

Background logging requirements:

- All translation progress goes to `logs/latest.log`.
- The log must record the current chapter, current page, model name, failed attempts/retries, and output file paths.
- If the underlying script writes progress to stdout/stderr, `start_background_translation.py` redirects it into `logs/latest.log`.
- Codex progress checks must read only the last 50 lines:

```powershell
Get-Content -Tail 50 logs\latest.log
```

- Do not use long shell loops to watch the full run. If the user asks for status, read the last 50 log lines and summarize.
- If the task is interrupted, restart the same background command with `--resume`; the script must use `_tmp_pages` and existing merged files to avoid retranslating completed pages.

Translation rules:

- Split only by `【原文第 xx页】`.
- Translate one page per API call.
- Do not pass previous or next page context.
- Assume cross-page sentences were already repaired in the English Markdown stage; do not ask the model to infer missing sentence fragments from adjacent pages.
- Each model output must contain only the current page translation.
- The script writes the chapter title once at the final merged file top.
- Preserve page markers and note markers.
- Preserve citation abbreviations such as `THN`, `EHU`, `PI`, `TLP`, `OC`, `RPP`, `LW`, `LPP`, `NB`.
- Do not translate Notes as body text.

Default Chinese translation style:

- Follow the user's standing style preference unless they explicitly override it: sentences should be simple, plain, and easy to read.
- Prefer short Chinese clauses over long winding sentences. Split overloaded English sentences when needed.
- Use natural modern Chinese, not ornate literary phrasing and not stiff translationese.
- Keep philosophical accuracy and term consistency; do not simplify by deleting distinctions, arguments, citations, or qualifications.
- When available in the active project or its parent literature-library folder, use these Chinese Markdown files as style references: `休谟-论激情-第1节.md`, `休谟-论激情-第2节.md`, `休谟-论激情-第3节.md`, `休谟-论激情-第4节.md`, `休谟-论激情-第5节.md`, `休谟-论激情-第6节.md`, `休谟-论灵魂不朽.md`, and `休谟-论自杀.md`.
- Read a short sample from one or two of those files before drafting or editing translator prompts for Hume-related work. Learn their plain sentence rhythm, direct phrasing, and terminology preferences; do not copy their content into the new translation.
- Use this prompt fragment in API translators by default:

```text
风格：一句话尽量简单，平白通俗，不要故作文绉绉。但必须忠实、完整，不删减，不概括。必要时把英文长句拆成更清楚的中文短句，术语前后一致。
可参考项目中的《休谟-论激情》《休谟-论灵魂不朽》《休谟-论自杀》等中文 Markdown 的语言风格：句子短，表达直白，术语稳定；只学习风格，不照抄内容。
```

Style example:

```text
原文：Hume thinks that beliefs are appropriately basic only if one's having them can be explained by reference to what Hume calls "original" propensities of human nature.
译文：休谟认为，只有当一个人持有某种信念这件事，可以用休谟所谓人性的“原初”倾向来解释时，这种信念才算是适当基础的。
```

## Stage 5: Audit Chinese Markdown

Run:

```powershell
python audit_translated_md.py
```

Audit checks:

- page continuity
- missing or extra pages
- repeated chapter title
- empty pages
- adjacent-page duplication
- obvious English residue

Use retry lists for targeted reruns only. Do not retranslate a whole chapter for a single bad page unless the script cannot isolate the page.

## Stable Scripts

- `prepare_word_project.py`
- `split_docx_by_bookmarks_word_clean.py`
- `01_export_docx_to_pdf.py`
- `batch_markitdown_convert.py`
- `clean_markitdown_outputs.py`
- `chapter_config.py`
- `split_pdf_by_chapter.py`
- `repair_markitdown_reading_order.py`
- `start_background_translation.py`
- `translate_repaired_md_qwen.py`
- `audit_translated_md.py`
- `check_deps.py`

## Hume Book Generalization Rules

- Never reuse chapter titles, page ranges, or file stems from a previous book.
- Prefer `chapter_config.json` over editing Python constants. If the PDF has bookmarks, generate it with `split_pdf_by_chapter.py`; otherwise create it manually from the book's table of contents.
- Use a short, book-specific prefix in every generated `file_stem` so outputs from different Hume books cannot collide.
- Keep Hume-study citation abbreviations intact where they appear, but do not assume every Hume book uses the same chapter list, page offset, or notes format.

## Stop Conditions

Pause and report instead of forcing output when:

- Word COM cannot open the working DOCX.
- Chapter bookmarks are missing or inconsistent with `chapter_map.json`.
- MarkItDown output is empty for a chapter PDF.
- Repaired Markdown lacks expected page markers.
- Translation output contains extra page markers or file-name titles after retries.
