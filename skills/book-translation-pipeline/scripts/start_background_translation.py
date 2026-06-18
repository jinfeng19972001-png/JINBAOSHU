# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent
LOG_DIR = ROOT / "logs"
LATEST_LOG = LOG_DIR / "latest.log"


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def append_log(log_path: Path, message: str) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8", errors="ignore") as f:
        f.write(message.rstrip() + "\n")


def default_command() -> list[str]:
    return [sys.executable, "translate_repaired_md_qwen.py", "--resume"]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Start the page-by-page translation command in the background and log progress to logs/latest.log."
    )
    parser.add_argument("--model", default=os.getenv("QWEN_MODEL") or os.getenv("TRANSLATION_MODEL") or "")
    parser.add_argument("--log", default=str(LATEST_LOG))
    parser.add_argument(
        "command",
        nargs=argparse.REMAINDER,
        help="Optional command after --, e.g. -- python translate_repaired_md_qwen.py --resume",
    )
    args = parser.parse_args()

    log_path = Path(args.log)
    if not log_path.is_absolute():
        log_path = ROOT / log_path
    log_path.parent.mkdir(parents=True, exist_ok=True)

    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        command = default_command()

    model = args.model or "(model from environment or script default)"
    append_log(log_path, "=" * 72)
    append_log(log_path, f"[{now()}] BACKGROUND_TRANSLATION_START")
    append_log(log_path, f"[{now()}] cwd={ROOT}")
    append_log(log_path, f"[{now()}] model={model}")
    append_log(log_path, f"[{now()}] command={' '.join(command)}")
    append_log(log_path, f"[{now()}] resume_policy=use existing _tmp_pages and script --resume behavior; do not retranslate completed pages")
    append_log(log_path, f"[{now()}] expected_progress=underlying script should print current chapter, page, retry/failure, and output file")

    stdout = log_path.open("a", encoding="utf-8", errors="ignore")
    stderr = subprocess.STDOUT
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS

    process = subprocess.Popen(
        command,
        cwd=ROOT,
        stdout=stdout,
        stderr=stderr,
        stdin=subprocess.DEVNULL,
        env=env,
        creationflags=creationflags,
        close_fds=True,
    )
    append_log(log_path, f"[{now()}] pid={process.pid}")
    print(f"Started background translation PID {process.pid}")
    print(f"Progress log: {log_path}")
    print("Check progress with: Get-Content -Tail 50 logs\\latest.log")


if __name__ == "__main__":
    main()
