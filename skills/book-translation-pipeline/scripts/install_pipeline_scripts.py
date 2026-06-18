# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import shutil
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-dir", default=".")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    source_dir = Path(__file__).resolve().parent
    project = Path(args.project_dir).resolve()
    project.mkdir(parents=True, exist_ok=True)

    copied = []
    for script in sorted(source_dir.glob("*.py")):
        if script.name == "install_pipeline_scripts.py":
            continue
        target = project / script.name
        if target.exists() and not args.overwrite:
            continue
        shutil.copy2(script, target)
        copied.append(target.name)

    for dirname in [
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
        "logs",
    ]:
        (project / dirname).mkdir(exist_ok=True)

    print(f"Installed {len(copied)} scripts into {project}")
    for name in copied:
        print(f"- {name}")


if __name__ == "__main__":
    main()
