# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
CONFIG_JSON = ROOT / "chapter_config.json"


DEFAULT_CHAPTERS: list[dict[str, Any]] = []


def _as_bool(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "n", "off"}
    return bool(value)


def _normalize_chapter(item: dict[str, Any], index: int) -> dict[str, Any]:
    try:
        file_stem = str(item["file_stem"]).strip()
        title = str(item.get("title") or file_stem).strip()
        body_start = int(item["body_start"])
        body_end = int(item["body_end"])
    except KeyError as exc:
        raise ValueError(f"chapter_config.json item {index} is missing {exc.args[0]!r}") from exc

    if not file_stem:
        raise ValueError(f"chapter_config.json item {index} has an empty file_stem")
    if body_end < body_start:
        raise ValueError(f"{file_stem}: body_end must be >= body_start")

    normalized = dict(item)
    normalized.update(
        {
            "file_stem": file_stem,
            "title": title,
            "body_start": body_start,
            "body_end": body_end,
            "translate": _as_bool(item.get("translate"), True),
        }
    )
    return normalized


def load_chapters() -> list[dict[str, Any]]:
    if CONFIG_JSON.exists():
        data = json.loads(CONFIG_JSON.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            data = data.get("chapters", [])
        if not isinstance(data, list):
            raise ValueError("chapter_config.json must be a list or an object with a 'chapters' list")
        return [_normalize_chapter(item, i) for i, item in enumerate(data, start=1)]
    return [_normalize_chapter(item, i) for i, item in enumerate(DEFAULT_CHAPTERS, start=1)]


CHAPTERS = load_chapters()


def selected_chapters(only: str | None = None) -> list[dict[str, Any]]:
    chapters = [c for c in CHAPTERS if c.get("translate", True)]
    if not only:
        return chapters
    needle = only.lower().removesuffix(".docx").removesuffix(".pdf").removesuffix(".json").strip()
    return [
        c
        for c in chapters
        if c["file_stem"].lower() == needle
        or c["title"].lower() == needle
        or needle in c["file_stem"].lower()
        or needle in c["title"].lower()
    ]
