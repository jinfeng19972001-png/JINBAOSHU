# -*- coding: utf-8 -*-
from __future__ import annotations

import csv
from pathlib import Path

import win32com.client as win32


INPUT_DIR = Path("split_chapters_docx_clean")
OUTPUT_DIR = Path("chapter_pdfs")
REPORT_CSV = OUTPUT_DIR / "export_pdf_report.csv"


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, str]] = []

    app = win32.Dispatch("Word.Application")
    app.Visible = False
    app.DisplayAlerts = 0

    wd_export_format_pdf = 17
    wd_do_not_save_changes = 0

    try:
        for docx_path in sorted(INPUT_DIR.glob("*.docx")):
            if docx_path.name.startswith("~$"):
                continue
            pdf_path = OUTPUT_DIR / f"{docx_path.stem}.pdf"
            doc = None
            try:
                doc = app.Documents.Open(
                    str(docx_path.resolve()),
                    ReadOnly=True,
                    AddToRecentFiles=False,
                    ConfirmConversions=False,
                    NoEncodingDialog=True,
                    OpenAndRepair=True,
                )
                doc.ExportAsFixedFormat(str(pdf_path.resolve()), wd_export_format_pdf)
                rows.append({"file": docx_path.name, "status": "ok", "message": str(pdf_path)})
                print(f"OK {docx_path.name} -> {pdf_path}")
            except Exception as exc:
                rows.append({"file": docx_path.name, "status": "failed", "message": repr(exc)})
                print(f"FAILED {docx_path.name}: {exc}")
            finally:
                if doc is not None:
                    try:
                        doc.Close(SaveChanges=wd_do_not_save_changes)
                    except Exception:
                        pass
    finally:
        try:
            app.Quit()
        except Exception:
            pass

    with REPORT_CSV.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["file", "status", "message"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"Report: {REPORT_CSV}")


if __name__ == "__main__":
    main()
