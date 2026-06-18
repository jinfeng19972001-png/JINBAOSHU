from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from providers.mirror_api import MirrorAPIProvider, load_runtime_config


ROOT = Path(__file__).resolve().parent
LOG_DIR = ROOT / "logs"
CACHE_DIR = ROOT / "cache"
REPORT_DIR = ROOT / "reports"
OUTPUT_DIR = ROOT / "output"
INPUT_DIR = ROOT / "input"
GLOSSARY_DIR = ROOT / "glossary"

PIPELINE_LOG = LOG_DIR / "pipeline.log"
API_LOG = LOG_DIR / "api_requests.log"
RUN_SUMMARY = REPORT_DIR / "run_summary.md"
QUALITY_REPORT = REPORT_DIR / "quality_report.md"
ERROR_DIAGNOSIS = REPORT_DIR / "error_diagnosis.md"
HARD_PASSAGES = REPORT_DIR / "hard_passages.md"
GLOSSARY_CANDIDATES = GLOSSARY_DIR / "candidates.md"
FORMAL_GLOSSARY = GLOSSARY_DIR / "formal.md"

STAGE_OUTPUT_DIRS = {
    "draft_translate": OUTPUT_DIR / "draft",
    "chapter_review": OUTPUT_DIR / "reviewed",
    "terminology_unify": OUTPUT_DIR / "unified",
    "final_polish": OUTPUT_DIR / "final",
}

STAGE_SUFFIX = {
    "draft_translate": "draft",
    "chapter_review": "reviewed",
    "terminology_unify": "unified",
    "final_polish": "final",
}

SKIP_DIR_NAMES = {
    "cache",
    "logs",
    "reports",
    "providers",
    "prompts",
    "glossary",
    "scripts",
    "agents",
    "references",
    "__pycache__",
}

PAGE_MARKER_RE = re.compile(r"^【原文第\s*(\d+)\s*页】\s*$", re.M)
CODE_FENCE_RE = re.compile(r"^```")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
TERMINOLOGY_HEURISTIC_RE = re.compile(r"\b[A-Z][A-Za-z][A-Za-z'\-]{2,}\b")
ENGLISH_WORD_RE = re.compile(r"\b[A-Za-z][A-Za-z'\-]{2,}\b")


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log_line(path: Path, message: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", errors="ignore") as f:
        f.write(f"[{now()}] {message.rstrip()}\n")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def ensure_directories() -> None:
    for path in [LOG_DIR, CACHE_DIR, REPORT_DIR, OUTPUT_DIR, INPUT_DIR, GLOSSARY_DIR]:
        path.mkdir(parents=True, exist_ok=True)
    for path in STAGE_OUTPUT_DIRS.values():
        path.mkdir(parents=True, exist_ok=True)


def ensure_runtime_files() -> None:
    if not RUN_SUMMARY.exists():
        write_text(RUN_SUMMARY, "# Run Summary\n")
    if not QUALITY_REPORT.exists():
        write_text(QUALITY_REPORT, "# Quality Report\n")
    if not ERROR_DIAGNOSIS.exists():
        write_text(ERROR_DIAGNOSIS, "# Error Diagnosis\n")
    if not HARD_PASSAGES.exists():
        write_text(HARD_PASSAGES, "# Hard Passages\n")
    if not GLOSSARY_CANDIDATES.exists():
        write_text(GLOSSARY_CANDIDATES, "# Glossary Candidates\n\n| Term | Suggested Chinese | Source | Notes |\n|---|---|---|---|\n")
    if not (ROOT / "config.local.json").exists() and not (ROOT / "config.example.json").exists():
        raise FileNotFoundError("Missing config.local.json and config.example.json")


def reset_report_files() -> None:
    write_text(RUN_SUMMARY, "# Run Summary\n")
    write_text(QUALITY_REPORT, "# Quality Report\n")
    write_text(ERROR_DIAGNOSIS, "# Error Diagnosis\n")
    write_text(HARD_PASSAGES, "# Hard Passages\n")


def sanitize_secret(text: str, secret: str | None) -> str:
    if not secret:
        return text
    return text.replace(secret, "***")


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", errors="ignore")).hexdigest()[:12]


def stage_dir(stage: str) -> Path:
    if stage not in STAGE_OUTPUT_DIRS:
        raise ValueError(f"Unknown stage: {stage}")
    return STAGE_OUTPUT_DIRS[stage]


def strip_stage_suffix(stem: str) -> str:
    for suffix in (".draft", ".reviewed", ".unified", ".final"):
        if stem.endswith(suffix):
            return stem[: -len(suffix)]
    return stem


def output_path_for(source: Path, stage: str, input_root: Path) -> Path:
    base = strip_stage_suffix(source.stem)
    rel = source.relative_to(input_root) if source.is_relative_to(input_root) else Path(source.name)
    if source.is_file() and source.parent == input_root:
        rel_parent = Path()
    else:
        rel_parent = rel.parent if rel != Path(".") else Path()
    return stage_dir(stage) / rel_parent / f"{base}.{STAGE_SUFFIX[stage]}.md"


def lineage_path(output_path: Path, stage: str) -> Path:
    rel = output_path.relative_to(OUTPUT_DIR)
    return CACHE_DIR / "lineage" / stage / rel.with_suffix(".json")


def load_lineage(output_path: Path, stage: str) -> dict[str, Any]:
    path = lineage_path(output_path, stage)
    if path.exists():
        return load_json(path)
    return {}


def save_lineage(output_path: Path, stage: str, payload: dict[str, Any]) -> None:
    path = lineage_path(output_path, stage)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def collect_markdown_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    files = []
    for path in sorted(root.rglob("*.md")):
        if any(part in SKIP_DIR_NAMES for part in path.relative_to(root).parts):
            continue
        files.append(path)
    return files


def split_blocks(text: str) -> list[dict[str, str]]:
    lines = text.splitlines()
    blocks: list[dict[str, str]] = []
    current: list[str] = []
    in_code = False
    code_fence = "```"

    def flush_text() -> None:
        nonlocal current
        if current:
            body = "\n".join(current).strip("\n")
            if body.strip():
                blocks.append({"kind": "text", "text": body})
            current = []

    i = 0
    while i < len(lines):
        line = lines[i]
        if CODE_FENCE_RE.match(line.strip()):
            if in_code:
                current.append(line)
                blocks.append({"kind": "code", "text": "\n".join(current)})
                current = []
                in_code = False
            else:
                flush_text()
                current = [line]
                in_code = True
            i += 1
            continue

        if in_code:
            current.append(line)
            i += 1
            continue

        if not line.strip():
            flush_text()
            blocks.append({"kind": "blank", "text": ""})
            i += 1
            continue

        current.append(line)
        i += 1

    if current:
        if in_code:
            blocks.append({"kind": "code", "text": "\n".join(current)})
        else:
            body = "\n".join(current).strip("\n")
            if body.strip():
                blocks.append({"kind": "text", "text": body})

    return blocks


def group_text_blocks(blocks: list[dict[str, str]], max_chars: int) -> list[list[dict[str, str]]]:
    grouped: list[list[dict[str, str]]] = []
    current: list[dict[str, str]] = []
    current_size = 0

    def flush() -> None:
        nonlocal current, current_size
        if current:
            grouped.append(current)
            current = []
            current_size = 0

    for block in blocks:
        if block["kind"] != "text":
            flush()
            grouped.append([block])
            continue

        size = len(block["text"])
        if current and current_size + size > max_chars:
            flush()
        current.append(block)
        current_size += size

        if size > max_chars:
            flush()

    flush()
    return grouped


def render_block_group(blocks: list[dict[str, str]]) -> str:
    parts = []
    for block in blocks:
        if block["kind"] == "blank":
            parts.append("")
        else:
            parts.append(block["text"].rstrip())
    return "\n\n".join(part for part in parts if part is not None).strip() + "\n"


def split_into_sections(text: str) -> list[dict[str, str]]:
    lines = text.splitlines()
    sections: list[dict[str, str]] = []
    current_title = ""
    current_lines: list[str] = []
    for line in lines:
        match = HEADING_RE.match(line)
        if match:
            if current_lines:
                sections.append({"title": current_title, "text": "\n".join(current_lines).strip()})
                current_lines = []
            current_title = match.group(2).strip()
            current_lines = [line]
            continue
        current_lines.append(line)
    if current_lines:
        sections.append({"title": current_title, "text": "\n".join(current_lines).strip()})
    return sections


def is_target_section(title: str, body: str, hard_passage_text: str) -> bool:
    haystack = f"{title}\n{body}\n{hard_passage_text}".lower()
    keywords = ["abstract", "introduction", "conclusion", "summary", "overview", "摘要", "引言", "导论", "结论", "总结"]
    return any(keyword.lower() in haystack for keyword in keywords)


def english_ratio(text: str) -> float:
    words = ENGLISH_WORD_RE.findall(text)
    tokens = re.findall(r"\w+", text)
    return len(words) / max(1, len(tokens))


def local_quality_flags(source_text: str, target_text: str) -> list[str]:
    flags: list[str] = []
    if len(target_text.strip()) == 0:
        flags.append("empty_output")
    if len(PAGE_MARKER_RE.findall(source_text)) and not len(PAGE_MARKER_RE.findall(target_text)):
        flags.append("page_markers_missing")
    if english_ratio(target_text) >= 0.25 or len(ENGLISH_WORD_RE.findall(target_text)) >= 60:
        flags.append("english_residue")
    if "作为AI" in target_text or "以下是" in target_text or "我将" in target_text:
        flags.append("model_chatter")
    source_code = re.findall(r"```.*?```", source_text, re.S)
    target_code = re.findall(r"```.*?```", target_text, re.S)
    if len(source_code) != len(target_code):
        flags.append("code_block_count_changed")
    return flags


def read_formal_glossary() -> str:
    return FORMAL_GLOSSARY.read_text(encoding="utf-8", errors="ignore") if FORMAL_GLOSSARY.exists() else ""


def read_candidates_terms() -> set[str]:
    if not GLOSSARY_CANDIDATES.exists():
        return set()
    text = GLOSSARY_CANDIDATES.read_text(encoding="utf-8", errors="ignore")
    terms = set()
    for line in text.splitlines():
        if line.startswith("| "):
            parts = [part.strip() for part in line.split("|")]
            if len(parts) > 2 and parts[1] not in {"Term", "---"}:
                terms.add(parts[1])
    return terms


def append_candidates(items: list[dict[str, Any]], source_label: str) -> None:
    if not items:
        return
    existing = read_candidates_terms()
    lines = GLOSSARY_CANDIDATES.read_text(encoding="utf-8", errors="ignore").splitlines()
    if not lines:
        lines = ["# Glossary Candidates", "", "| Term | Suggested Chinese | Source | Notes |", "|---|---|---|---|"]
    for item in items:
        if not isinstance(item, dict):
            continue
        term = str(item.get("term", "")).strip()
        if not term or term in existing:
            continue
        suggested = str(item.get("suggested_translation", item.get("translation", ""))).strip()
        notes = str(item.get("reason", item.get("note", ""))).strip()
        lines.append(f"| {term} | {suggested} | {source_label} | {notes} |")
        existing.add(term)
    write_text(GLOSSARY_CANDIDATES, "\n".join(lines).rstrip() + "\n")


def cache_dir(stage: str, source: Path) -> Path:
    key = sha1(str(source.resolve()))
    path = CACHE_DIR / stage / key
    path.mkdir(parents=True, exist_ok=True)
    return path


def chunk_cache_path(stage: str, source: Path, chunk_index: int, chunk_text: str) -> Path:
    key = sha1(f"{source.resolve()}::{chunk_index}::{chunk_text}")
    return cache_dir(stage, source) / f"chunk_{chunk_index:04d}_{key}.md"


def file_manifest_path(stage: str, source: Path) -> Path:
    return cache_dir(stage, source) / "manifest.json"


@dataclass
class StageRecord:
    source: str
    output: str
    stage: str
    status: str
    chunks: int = 0
    issues: list[str] = field(default_factory=list)
    report: str = ""


class Supervisor:
    def __init__(self, provider: MirrorAPIProvider, config: dict[str, Any]) -> None:
        self.provider = provider
        self.config = config
        self.supervisor_cfg = config.get("supervisor", {})
        self.translation_cfg = config.get("translation", {})
        self.enable_quality_check = bool(self.supervisor_cfg.get("enable_quality_check", True))
        self.enable_auto_retry = bool(self.supervisor_cfg.get("enable_auto_retry", True))
        self.enable_auto_repair = bool(self.supervisor_cfg.get("enable_auto_repair", True))
        self.allow_code_modification = bool(self.supervisor_cfg.get("allow_code_modification", False))
        self.allow_delete_files = bool(self.supervisor_cfg.get("allow_delete_files", False))
        self.allow_overwrite_glossary = bool(self.supervisor_cfg.get("allow_overwrite_glossary", False))
        self.records: list[StageRecord] = []
        self.run_started = now()

    def note(self, message: str) -> None:
        print(message)
        log_line(PIPELINE_LOG, message)

    def _translate_file(self, source_path: Path, input_root: Path) -> StageRecord:
        text = source_path.read_text(encoding="utf-8", errors="ignore")
        out_path = output_path_for(source_path, "draft_translate", input_root)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        chapter_title = source_path.stem
        blocks = split_blocks(text)
        grouped = group_text_blocks(blocks, max_chars=1800)
        rendered: list[str] = []
        chunk_index = 0
        manifest: list[dict[str, Any]] = []

        for group in grouped:
            chunk_index += 1
            if len(group) == 1 and group[0]["kind"] == "code":
                rendered.append(group[0]["text"])
                manifest.append({"chunk": chunk_index, "kind": "code", "cache": None})
                self.note(f"draft_translate | {source_path.name} | chunk {chunk_index} | code block copied")
                continue

            chunk_text = render_block_group(group)
            chunk_cache = chunk_cache_path("draft_translate", source_path, chunk_index, chunk_text)
            if chunk_cache.exists():
                translated = chunk_cache.read_text(encoding="utf-8", errors="ignore")
                status = "cache_hit"
            else:
                self.note(f"draft_translate | {source_path.name} | chunk {chunk_index} | translating")
                translated = self.provider.translate_chunk(
                    chunk_text,
                    chapter_title=chapter_title,
                    source_path=str(source_path),
                    chunk_id=f"{source_path.stem}:{chunk_index}",
                    stage="draft_translate",
                )
                chunk_cache.write_text(translated, encoding="utf-8")
                status = "translated"
            rendered.append(translated.strip())
            manifest.append({"chunk": chunk_index, "kind": "text", "cache": str(chunk_cache), "status": status})

        output_text = "\n\n".join(part for part in rendered if part is not None).strip() + "\n"
        write_text(out_path, output_text)
        save_lineage(
            out_path,
            "draft_translate",
            {
                "stage": "draft_translate",
                "source_path": str(source_path),
                "output_path": str(out_path),
                "input_root": str(input_root),
                "chunks": chunk_index,
                "created_at": now(),
            },
        )
        write_text(file_manifest_path("draft_translate", source_path), json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        qc = self.run_quality_check(source_text=text, target_text=output_text, stage="draft_translate", chapter_title=source_path.stem)
        if qc["issues"]:
            self.record_diagnosis("draft_translate", source_path, qc)
            if self.enable_auto_retry and qc["should_retry"]:
                retried_text = self._retry_with_smaller_chunks(
                    source_path=source_path,
                    out_path=out_path,
                    source_text=text,
                    current_text=output_text,
                    stage="draft_translate",
                )
                output_text = retried_text
                qc = self.run_quality_check(source_text=text, target_text=output_text, stage="draft_translate", chapter_title=source_path.stem)
                write_text(out_path, output_text)
        self.append_quality_report("draft_translate", source_path, out_path, qc.get("issues", []), qc.get("report", ""))
        record = StageRecord(str(source_path), str(out_path), "draft_translate", "ok", chunks=chunk_index, issues=list(map(str, qc.get("issues", []))))
        self.records.append(record)
        return record

    def _review_file(self, reviewed_source: Path) -> StageRecord:
        lineage = load_lineage(reviewed_source, "draft_translate")
        source_path = Path(lineage.get("source_path", reviewed_source))
        source_text = source_path.read_text(encoding="utf-8", errors="ignore") if source_path.exists() else reviewed_source.read_text(encoding="utf-8", errors="ignore")
        draft_text = reviewed_source.read_text(encoding="utf-8", errors="ignore")
        out_path = output_path_for(reviewed_source, "chapter_review", reviewed_source.parent)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        response = self.provider.review_chapter(
            source_text=source_text,
            translated_text=draft_text,
            chapter_title=reviewed_source.stem,
            stage="chapter_review",
        )
        reviewed_text = str(response.get("reviewed_markdown") or draft_text)
        report = str(response.get("report") or "")
        issues = response.get("issues") if isinstance(response.get("issues"), list) else []
        if self.enable_quality_check:
            qc = self.run_quality_check(source_text=source_text, target_text=reviewed_text, stage="chapter_review", chapter_title=reviewed_source.stem)
            if qc["issues"]:
                issues = list(dict.fromkeys([*(issues or []), *qc["issues"]]))
                if self.enable_auto_retry and qc["should_retry"]:
                    retry = self.provider.review_chapter(
                        source_text=source_text,
                        translated_text=reviewed_text,
                        chapter_title=reviewed_source.stem,
                        stage="chapter_review",
                    )
                    reviewed_text = str(retry.get("reviewed_markdown") or reviewed_text)
                    report = "\n\n".join(part for part in [report, str(retry.get("report") or "")] if part).strip()
                    qc = self.run_quality_check(source_text=source_text, target_text=reviewed_text, stage="chapter_review", chapter_title=reviewed_source.stem)
                    if qc["issues"]:
                        issues = list(dict.fromkeys([*(issues or []), *qc["issues"]]))
        write_text(out_path, reviewed_text.strip() + "\n")
        save_lineage(
            out_path,
            "chapter_review",
            {
                "stage": "chapter_review",
                "source_path": str(source_path),
                "previous_output_path": str(reviewed_source),
                "output_path": str(out_path),
                "created_at": now(),
            },
        )
        self.append_quality_report("chapter_review", reviewed_source, out_path, issues, report)
        if issues:
            self.record_diagnosis("chapter_review", reviewed_source, {"issues": issues, "report": report, "stage": "chapter_review"})
        record = StageRecord(str(reviewed_source), str(out_path), "chapter_review", "ok", issues=list(issues), report=report)
        self.records.append(record)
        return record

    def _unify_terms_file(self, source_file: Path) -> StageRecord:
        reviewed_text = source_file.read_text(encoding="utf-8", errors="ignore")
        out_path = output_path_for(source_file, "terminology_unify", source_file.parent)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        glossary = read_formal_glossary()
        response = self.provider.unify_terms(
            translated_text=reviewed_text,
            glossary_text=glossary,
            chapter_title=source_file.stem,
            stage="terminology_unify",
        )
        unified_text = str(response.get("unified_markdown") or reviewed_text)
        qc = self.run_quality_check(source_text=reviewed_text, target_text=unified_text, stage="terminology_unify", chapter_title=source_file.stem)
        if qc["issues"]:
            self.record_diagnosis("terminology_unify", source_file, qc)
            if self.enable_auto_retry and qc["should_retry"]:
                retry = self.provider.unify_terms(
                    translated_text=unified_text,
                    glossary_text=glossary,
                    chapter_title=source_file.stem,
                    stage="terminology_unify",
                )
                unified_text = str(retry.get("unified_markdown") or unified_text)
                response_report = str(retry.get("report") or response.get("report") or "")
                response["report"] = response_report
                qc = self.run_quality_check(source_text=reviewed_text, target_text=unified_text, stage="terminology_unify", chapter_title=source_file.stem)
        write_text(out_path, unified_text.strip() + "\n")
        save_lineage(
            out_path,
            "terminology_unify",
            {
                "stage": "terminology_unify",
                "source_path": str(load_lineage(source_file, "chapter_review").get("source_path", source_file)),
                "previous_output_path": str(source_file),
                "output_path": str(out_path),
                "created_at": now(),
            },
        )
        candidates = response.get("candidates")
        if isinstance(candidates, list):
            append_candidates(candidates, source_file.stem)
        report = str(response.get("report") or "")
        self.append_quality_report("terminology_unify", source_file, out_path, list(map(str, qc.get("issues", []))) if 'qc' in locals() else [], report)
        if 'qc' in locals() and qc["issues"]:
            self.record_diagnosis("terminology_unify", source_file, qc)
        record = StageRecord(str(source_file), str(out_path), "terminology_unify", "ok", issues=list(map(str, qc.get("issues", []))) if 'qc' in locals() else [], report=report)
        self.records.append(record)
        return record

    def _detect_hard_passages_file(self, source_file: Path) -> StageRecord:
        text = source_file.read_text(encoding="utf-8", errors="ignore")
        out = self.detect_hard_passages_from_text(text, source_file.stem)
        prefix = HARD_PASSAGES.read_text(encoding="utf-8", errors="ignore") if HARD_PASSAGES.exists() else "# Hard Passages\n"
        combined = prefix.rstrip() + "\n\n" + out["report_md"].strip() + "\n"
        write_text(HARD_PASSAGES, combined)
        record = StageRecord(str(source_file), str(HARD_PASSAGES), "detect_hard_passages", "ok", report=out["report_md"])
        self.records.append(record)
        return record

    def detect_hard_passages_from_text(self, text: str, chapter_title: str) -> dict[str, Any]:
        heuristic_sections: list[dict[str, Any]] = []
        sections = split_into_sections(text)
        for section in sections:
            body = section["text"]
            score = 0
            score += 1 if len(re.findall(r"[,:;()]", body)) >= 12 else 0
            score += 1 if len(body.split()) >= 180 else 0
            score += 1 if english_ratio(body) >= 0.12 else 0
            score += 1 if len(TERMINOLOGY_HEURISTIC_RE.findall(body)) >= 8 else 0
            if score >= 2 or is_target_section(section["title"], body, text):
                heuristic_sections.append(
                    {
                        "title": section["title"] or chapter_title,
                        "excerpt": body[:700],
                        "reason": "句法复杂、术语密度高、或论证结构较重",
                    }
                )

        response = self.provider.detect_hard_passages(text=text, chapter_title=chapter_title, stage="detect_hard_passages")
        hard_passages = response.get("hard_passages") if isinstance(response.get("hard_passages"), list) else []
        combined = []
        seen = set()
        for item in heuristic_sections + hard_passages:
            if not isinstance(item, dict):
                continue
            key = (str(item.get("title", "")), str(item.get("excerpt", ""))[:120])
            if key in seen:
                continue
            seen.add(key)
            combined.append(item)

        report_lines = [
            "# Hard Passages",
            "",
            f"- Chapter: `{chapter_title}`",
            "",
        ]
        if not combined:
            report_lines.append("- No hard passages identified.")
        else:
            for idx, item in enumerate(combined, start=1):
                report_lines.extend(
                    [
                        f"## {idx}. {item.get('title', chapter_title)}",
                        "",
                        f"- Reason: {item.get('reason', '')}",
                        f"- Excerpt: {item.get('excerpt', '')}",
                        "",
                    ]
                )
        report_md = "\n".join(report_lines).rstrip() + "\n"
        return {"hard_passages": combined, "report_md": report_md, "model_report": response.get("report", "")}

    def _polish_file(self, source_file: Path) -> StageRecord:
        text = source_file.read_text(encoding="utf-8", errors="ignore")
        hard_passage_report = HARD_PASSAGES.read_text(encoding="utf-8", errors="ignore") if HARD_PASSAGES.exists() else ""
        sections = split_into_sections(text)
        out_path = output_path_for(source_file, "final_polish", source_file.parent)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        polished_sections: list[str] = []
        changes = 0

        for section in sections:
            if is_target_section(section["title"], section["text"], hard_passage_report):
                response = self.provider.polish_final(
                    text=section["text"],
                    focus_notes=hard_passage_report,
                    chapter_title=source_file.stem,
                    stage="final_polish",
                )
                polished = str(response.get("polished_markdown") or section["text"])
                polished_sections.append(polished.strip())
                changes += 1
            else:
                polished_sections.append(section["text"].strip())

        output_text = "\n\n".join(part for part in polished_sections if part).strip() + "\n"
        write_text(out_path, output_text)
        save_lineage(
            out_path,
            "final_polish",
            {
                "stage": "final_polish",
                "source_path": str(load_lineage(source_file, "terminology_unify").get("source_path", source_file)),
                "previous_output_path": str(source_file),
                "output_path": str(out_path),
                "created_at": now(),
            },
        )
        qc = self.run_quality_check(source_text=text, target_text=output_text, stage="final_polish", chapter_title=source_file.stem)
        if qc["issues"]:
            self.record_diagnosis("final_polish", source_file, qc)
            if self.enable_auto_retry and qc["should_retry"]:
                retry = self.provider.polish_final(
                    text=output_text,
                    focus_notes=hard_passage_report,
                    chapter_title=source_file.stem,
                    stage="final_polish",
                )
                output_text = str(retry.get("polished_markdown") or output_text)
                write_text(out_path, output_text)
                qc = self.run_quality_check(source_text=text, target_text=output_text, stage="final_polish", chapter_title=source_file.stem)
        self.append_quality_report("final_polish", source_file, out_path, qc.get("issues", []), qc.get("report", ""))
        record = StageRecord(str(source_file), str(out_path), "final_polish", "ok", chunks=changes, issues=list(map(str, qc.get("issues", []))))
        self.records.append(record)
        return record

    def _retry_with_smaller_chunks(
        self,
        source_path: Path,
        out_path: Path,
        source_text: str,
        current_text: str,
        stage: str,
    ) -> str:
        if not self.enable_auto_retry:
            return current_text
        if stage != "draft_translate":
            return current_text
        self.note(f"{stage} | {source_path.name} | retrying with smaller chunks")
        blocks = split_blocks(source_text)
        grouped = group_text_blocks(blocks, max_chars=900)
        pieces: list[str] = []
        for idx, group in enumerate(grouped, start=1):
            if len(group) == 1 and group[0]["kind"] == "code":
                pieces.append(group[0]["text"])
                continue
            chunk_text = render_block_group(group)
            if stage == "chapter_review":
                translated = self.provider.translate_chunk(
                    chunk_text,
                    chapter_title=source_path.stem,
                    source_path=str(source_path),
                    chunk_id=f"retry:{idx}",
                    stage=stage,
                )
            else:
                translated = self.provider.translate_chunk(
                    chunk_text,
                    chapter_title=source_path.stem,
                    source_path=str(source_path),
                    chunk_id=f"retry:{idx}",
                    stage="draft_translate",
                )
            pieces.append(translated.strip())
        retried = "\n\n".join(pieces).strip() + "\n"
        write_text(out_path, retried)
        return retried

    def record_diagnosis(self, stage: str, source_file: Path, qc: dict[str, Any]) -> None:
        diagnosis = {
            "stage": stage,
            "source": str(source_file),
            "quality": qc,
        }
        plan = {}
        if self.enable_auto_repair:
            try:
                plan = self.provider.suggest_repair_plan(quality_report=qc, stage=stage, chapter_title=source_file.stem)
            except Exception as exc:
                plan = {"error": str(exc)}
        lines = [
            f"## {stage} - {source_file.name}",
            "",
            "### Quality",
            "",
            "```json",
            json.dumps(diagnosis, ensure_ascii=False, indent=2),
            "```",
        ]
        if plan:
            lines.extend(
                [
                    "",
                    "### Repair Plan",
                    "",
                    "```json",
                    json.dumps(plan, ensure_ascii=False, indent=2),
                    "```",
                ]
            )
        lines.append("")
        with ERROR_DIAGNOSIS.open("a", encoding="utf-8") as f:
            f.write("\n".join(lines))

    def run_quality_check(self, source_text: str, target_text: str, stage: str, chapter_title: str) -> dict[str, Any]:
        if not self.enable_quality_check:
            return {"status": "skipped", "issues": [], "should_retry": False, "severity": "low", "report": ""}
        response = self.provider.quality_check(
            source_text=source_text,
            target_text=target_text,
            stage=stage,
            chapter_title=chapter_title,
        )
        issues = response.get("issues") if isinstance(response.get("issues"), list) else []
        if not isinstance(issues, list):
            issues = []
        local_flags = local_quality_flags(source_text, target_text)
        for flag in local_flags:
            if flag not in issues:
                issues.append(flag)
        should_retry = bool(response.get("should_retry")) or any(flag in {"empty_output", "page_markers_missing", "code_block_count_changed"} for flag in local_flags)
        severity = str(response.get("severity") or ("high" if should_retry else "medium"))
        report = str(response.get("report") or "")
        return {
            "status": response.get("status", "ok" if not issues else "warn"),
            "issues": issues,
            "should_retry": should_retry,
            "severity": severity,
            "report": report,
            "raw": response,
        }

    def append_quality_report(self, stage: str, source_file: Path, output_path: Path, issues: list[Any], report: str) -> None:
        lines = [
            f"## {stage} - {source_file.name}",
            "",
            f"- Source: `{source_file}`",
            f"- Output: `{output_path}`",
            f"- Issues: {', '.join(map(str, issues)) if issues else 'none'}",
        ]
        if report:
            lines.extend(["", report.strip()])
        lines.append("")
        with QUALITY_REPORT.open("a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    def stage_all(self, input_path: Path) -> None:
        self.note(f"run_all | input={input_path}")
        draft_outputs = self.run_stage("draft_translate", input_path)
        review_inputs = [Path(item.output) for item in draft_outputs]
        reviewed_outputs = self.run_stage("chapter_review", review_inputs)
        unified_outputs = self.run_stage("terminology_unify", [Path(item.output) for item in reviewed_outputs])
        hard_inputs = [Path(item.output) for item in unified_outputs] if unified_outputs else [Path(item.output) for item in reviewed_outputs]
        if hard_inputs:
            self.run_stage("detect_hard_passages", hard_inputs)
        if unified_outputs:
            self.run_stage("final_polish", [Path(item.output) for item in unified_outputs])

    def run_stage(self, stage: str, input_path: Path | list[Path]) -> list[StageRecord]:
        if isinstance(input_path, list):
            files = input_path
            if files:
                common_root = Path(os.path.commonpath([str(p.parent) for p in files]))
                input_root = common_root
            else:
                input_root = ROOT
        else:
            files = collect_markdown_files(input_path)
            input_root = input_path if input_path.is_dir() else input_path.parent

        records: list[StageRecord] = []
        if stage == "draft_translate":
            for source in files:
                records.append(self._translate_file(source, input_root))
            return records
        if stage == "chapter_review":
            for source in files:
                records.append(self._review_file(source))
            return records
        if stage == "terminology_unify":
            for source in files:
                records.append(self._unify_terms_file(source))
            return records
        if stage == "detect_hard_passages":
            for source in files:
                records.append(self._detect_hard_passages_file(source))
            return records
        if stage == "final_polish":
            for source in files:
                records.append(self._polish_file(source))
            return records
        raise ValueError(stage)

    def finish_reports(self) -> None:
        lines = [
            "# Run Summary",
            "",
            f"- Started: {self.run_started}",
            f"- Finished: {now()}",
            f"- Model: {self.provider.settings.model}",
            f"- Base URL: {self.provider.settings.base_url}",
            f"- Token fingerprint: {provider_token_fingerprint(self.provider)}",
            "",
            "| Stage | Source | Output | Status | Chunks | Issues |",
            "|---|---|---|---|---:|---|",
        ]
        for record in self.records:
            lines.append(
                f"| {record.stage} | `{record.source}` | `{record.output}` | {record.status} | {record.chunks} | {', '.join(map(str, record.issues)) if record.issues else 'none'} |"
            )
        write_text(RUN_SUMMARY, "\n".join(lines).rstrip() + "\n")


def provider_token_fingerprint(provider: MirrorAPIProvider) -> str:
    token = getattr(provider.settings, "api_key", "")
    return hashlib.sha256(token.encode("utf-8", errors="ignore")).hexdigest()[:12] if token else "missing"


def resolve_input_path(raw: str | None) -> Path:
    if not raw:
        raise ValueError("--input is required")
    path = Path(raw)
    if not path.is_absolute():
        path = (ROOT / path).resolve()
    return path


def tail_text(path: Path, limit: int = 60) -> str:
    if not path.exists():
        return ""
    lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    return "\n".join(lines[-limit:])


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the mirror API backed translation supervisor.")
    parser.add_argument(
        "--stage",
        required=True,
        choices=["all", "draft_translate", "chapter_review", "terminology_unify", "detect_hard_passages", "final_polish"],
    )
    parser.add_argument("--input", required=True)
    args = parser.parse_args()

    ensure_directories()
    ensure_runtime_files()
    config = load_json(ROOT / "config.local.json") if (ROOT / "config.local.json").exists() else load_json(ROOT / "config.example.json")
    provider = MirrorAPIProvider(config=config, root=ROOT)
    supervisor = Supervisor(provider, config)
    reset_report_files()

    input_path = resolve_input_path(args.input)
    if not input_path.exists():
        raise FileNotFoundError(input_path)

    log_line(PIPELINE_LOG, f"START stage={args.stage} input={input_path}")
    log_line(PIPELINE_LOG, f"config_ok provider={config.get('provider', 'mirror')} model={provider.settings.model} token_fp={provider_token_fingerprint(provider)}")

    try:
        if args.stage == "all":
            supervisor.stage_all(input_path)
        else:
            supervisor.run_stage(args.stage, input_path)
        supervisor.finish_reports()
        log_line(PIPELINE_LOG, f"END stage={args.stage} input={input_path}")
        print(f"Completed stage={args.stage}. Reports written to {REPORT_DIR}")
    except Exception as exc:
        log_line(PIPELINE_LOG, f"ERROR stage={args.stage} input={input_path} error={exc}")
        excerpt = "\n".join(
            [
                f"Exception: {exc}",
                "",
                "[pipeline.log tail]",
                tail_text(PIPELINE_LOG, 50),
                "",
                "[api_requests.log tail]",
                tail_text(API_LOG, 50),
            ]
        )
        try:
            diagnosis = provider.diagnose_error(log_excerpt=excerpt, stage=args.stage, file_path=str(input_path))
            supervisor.record_diagnosis(args.stage, input_path, diagnosis)
        except Exception as diagnosis_exc:
            with ERROR_DIAGNOSIS.open("a", encoding="utf-8") as f:
                f.write(
                    "\n".join(
                        [
                            f"## {args.stage} - {input_path.name}",
                            "",
                            "### Local Error",
                            "",
                            "```text",
                            excerpt,
                            "```",
                            "",
                            "### Diagnosis Fallback",
                            "",
                            f"- Mirror diagnosis failed: {diagnosis_exc}",
                            "",
                        ]
                    )
                    + "\n"
                )
        supervisor.finish_reports()
        raise


if __name__ == "__main__":
    main()
