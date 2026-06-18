from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .base import BaseProvider


ROOT = Path(__file__).resolve().parents[1]
PROMPT_DIR = ROOT / "prompts"
LOG_DIR = ROOT / "logs"
API_LOG = LOG_DIR / "api_requests.log"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _mask_secret(value: str | None) -> str:
    if not value:
        return "(missing)"
    return "***"


def _fingerprint(value: str | None) -> str:
    if not value:
        return "missing"
    return hashlib.sha256(value.encode("utf-8", errors="ignore")).hexdigest()[:12]


def _read_text(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def load_runtime_config(root: Path | None = None) -> dict[str, Any]:
    root = root or ROOT
    local = root / "config.local.json"
    example = root / "config.example.json"
    if local.exists():
        return _load_json(local)
    if example.exists():
        return _load_json(example)
    raise FileNotFoundError("Missing config.local.json and config.example.json")


def _extract_json_loose(text: str) -> Any:
    raw = text.strip()
    if not raw:
        raise ValueError("Empty response")

    fenced = re.search(r"```(?:json)?\s*(.*?)```", raw, re.S | re.I)
    candidates = []
    if fenced:
        candidates.append(fenced.group(1).strip())
    candidates.append(raw)

    for candidate in candidates:
        try:
            return json.loads(candidate)
        except Exception:
            pass

    for opener, closer in (("{", "}"), ("[", "]")):
        start = raw.find(opener)
        end = raw.rfind(closer)
        if start >= 0 and end > start:
            try:
                return json.loads(raw[start : end + 1])
            except Exception:
                continue
    raise ValueError("Model response did not contain valid JSON")


def _truncate(text: str, limit: int = 240) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _html_title(text: str) -> str | None:
    match = re.search(r"<title>(.*?)</title>", text, re.I | re.S)
    if match:
        title = re.sub(r"\s+", " ", match.group(1)).strip()
        return title or None
    return None


@dataclass
class MirrorSettings:
    base_url: str
    api_key: str
    model: str


class MirrorAPIProvider(BaseProvider):
    def __init__(self, config: dict[str, Any] | None = None, root: Path | None = None) -> None:
        self.root = root or ROOT
        self.config = config or load_runtime_config(self.root)
        mirror = self.config.get("mirror", {})
        self.settings = MirrorSettings(
            base_url=str(mirror.get("base_url", "")).strip(),
            api_key=str(mirror.get("api_key", "")).strip(),
            model=str(mirror.get("model", "")).strip(),
        )
        if not self.settings.base_url:
            raise ValueError("mirror.base_url is required")
        if not self.settings.api_key or self.settings.api_key in {
            "PASTE_YOUR_TOKEN_HERE",
            "PASTE_DASHSCOPE_API_KEY_HERE",
        }:
            raise ValueError("DashScope API key is missing; fill config.local.json first")
        if not self.settings.model:
            raise ValueError("mirror.model is required")

        self.timeout = int(self.config.get("mirror", {}).get("timeout", 120))
        self.api_log = self.root / "logs" / "api_requests.log"
        self.api_log.parent.mkdir(parents=True, exist_ok=True)

    def _log(self, message: str) -> None:
        with self.api_log.open("a", encoding="utf-8", errors="ignore") as f:
            f.write(f"[{_now()}] {message.rstrip()}\n")

    def _endpoint_candidates(self) -> list[str]:
        base = self.settings.base_url.rstrip("/")
        if "dashscope.aliyuncs.com/compatible-mode" in base:
            if base.endswith("/v1/chat/completions"):
                return [base]
            return [f"{base}/v1/chat/completions"]
        candidates = [
            f"{base}/v1/chat/completions",
        ]
        if base.endswith("/v1/chat/completions"):
            candidates.insert(0, base)
        if base.endswith("/responses"):
            candidates.insert(0, base)
        return list(dict.fromkeys(candidates))

    def _post_json(self, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            endpoint,
            data=body,
            headers={
                "Authorization": f"Bearer {self.settings.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8", errors="ignore")
                content_type = response.headers.get("Content-Type", "")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"HTTP {exc.code} from DashScope-compatible API at {endpoint}: {_truncate(raw)}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"DashScope-compatible API network error at {endpoint}: {exc.reason}") from exc

        if "text/html" in content_type.lower():
            title = _html_title(raw)
            raise RuntimeError(
                f"DashScope-compatible API endpoint returned HTML instead of JSON at {endpoint}"
                + (f" (title: {title})" if title else "")
                + f": {_truncate(raw)}"
            )

        try:
            return json.loads(raw)
        except Exception as exc:
            raise RuntimeError(f"DashScope-compatible API returned non-JSON payload from {endpoint}: {_truncate(raw)}") from exc

    def _extract_text(self, response: dict[str, Any]) -> str:
        if isinstance(response.get("output_text"), str):
            return response["output_text"]
        if isinstance(response.get("text"), str):
            return response["text"]
        if isinstance(response.get("choices"), list) and response["choices"]:
            choice = response["choices"][0]
            message = choice.get("message") if isinstance(choice, dict) else None
            if isinstance(message, dict):
                content = message.get("content")
                if isinstance(content, str):
                    return content
                if isinstance(content, list):
                    chunks = []
                    for item in content:
                        if isinstance(item, dict):
                            chunk = item.get("text") or item.get("content")
                            if isinstance(chunk, str):
                                chunks.append(chunk)
                    if chunks:
                        return "".join(chunks)
            if isinstance(choice, dict):
                content = choice.get("text")
                if isinstance(content, str):
                    return content
        if isinstance(response.get("output"), list):
            chunks = []
            for item in response["output"]:
                if isinstance(item, dict):
                    if isinstance(item.get("content"), list):
                        for entry in item["content"]:
                            if isinstance(entry, dict) and isinstance(entry.get("text"), str):
                                chunks.append(entry["text"])
                    elif isinstance(item.get("text"), str):
                        chunks.append(item["text"])
            if chunks:
                return "".join(chunks)
        return json.dumps(response, ensure_ascii=False)

    def _request(
        self,
        *,
        stage: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        json_mode: bool = False,
        max_retries: int = 2,
    ) -> str:
        payload: dict[str, Any] = {
            "model": self.settings.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        token_fp = _fingerprint(self.settings.api_key)
        self._log(
            f"REQUEST stage={stage} model={self.settings.model} token_fp={token_fp} "
            f"prompt_chars={len(system_prompt) + len(user_prompt)} json_mode={json_mode}"
        )
        last_error: Exception | None = None
        for endpoint in self._endpoint_candidates():
            for attempt in range(1, max_retries + 1):
                try:
                    response = self._post_json(endpoint, payload)
                    text = self._extract_text(response)
                    self._log(
                        f"RESPONSE stage={stage} endpoint={endpoint} attempt={attempt} chars={len(text)} ok=1"
                    )
                    return text
                except Exception as exc:
                    last_error = exc
                    self._log(
                        f"RESPONSE stage={stage} endpoint={endpoint} attempt={attempt} ok=0 error={_truncate(str(exc))}"
                    )
                    if attempt < max_retries:
                        continue
        assert last_error is not None
        raise last_error

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        stage: str = "chat",
    ) -> str:
        return self._request(stage=stage, system_prompt=system_prompt, user_prompt=user_prompt, temperature=temperature)

    def call_model(self, *args: Any, **kwargs: Any) -> str:
        return self.chat(*args, **kwargs)

    def translate_chunk(
        self,
        chunk_text: str,
        *,
        chapter_title: str = "",
        source_path: str = "",
        chunk_id: str = "",
        stage: str = "draft_translate",
    ) -> str:
        system_prompt = (
            "You are a precise academic translation engine for English philosophy markdown. "
            "Preserve markdown structure, headings, citations, footnotes, page markers, and code fences. "
            "Do not add explanations, prefacing remarks, or commentary. "
            "Do not translate code blocks."
        )
        user_prompt = "\n".join(
            [
                f"Stage: {stage}",
                f"Chapter: {chapter_title}".strip(),
                f"Source file: {source_path}".strip(),
                f"Chunk id: {chunk_id}".strip(),
                "",
                "Translate the following markdown into polished academic Chinese. "
                "Keep the original markdown layout, preserve inline code verbatim, and do not translate code fences.",
                "",
                "```markdown",
                chunk_text,
                "```",
            ]
        )
        return self._request(stage=stage, system_prompt=system_prompt, user_prompt=user_prompt, temperature=0.2)

    def review_chapter(
        self,
        *,
        source_text: str,
        translated_text: str,
        chapter_title: str = "",
        stage: str = "chapter_review",
    ) -> dict[str, Any]:
        system_prompt = (
            "You are a careful Chinese proofreader for translated academic philosophy chapters. "
            "Compare the source and translation, fix omissions, mistranslations, markdown damage, and terminology drift. "
            "Return strict JSON only."
        )
        prompt = "\n".join(
            [
                _read_text(PROMPT_DIR / "quality_check.md"),
                "",
                f"Chapter: {chapter_title}",
                "",
                "Source markdown:",
                "```markdown",
                source_text,
                "```",
                "",
                "Draft translation:",
                "```markdown",
                translated_text,
                "```",
                "",
                "Return JSON with keys: reviewed_markdown, report, issues.",
            ]
        )
        text = self._request(stage=stage, system_prompt=system_prompt, user_prompt=prompt, json_mode=True)
        data = _extract_json_loose(text)
        if not isinstance(data, dict):
            raise ValueError("chapter_review response must be a JSON object")
        return data

    def unify_terms(
        self,
        *,
        translated_text: str,
        glossary_text: str = "",
        chapter_title: str = "",
        stage: str = "terminology_unify",
    ) -> dict[str, Any]:
        system_prompt = (
            "You normalize terminology in academic Chinese translations of philosophy. "
            "Follow the formal glossary if present. Do not overwrite the formal glossary. "
            "Return strict JSON only."
        )
        prompt = "\n".join(
            [
                f"Chapter: {chapter_title}",
                "",
                "Formal glossary:",
                "```markdown",
                glossary_text or "(empty)",
                "```",
                "",
                "Current translation:",
                "```markdown",
                translated_text,
                "```",
                "",
                "Return JSON with keys: unified_markdown, candidates, report.",
                "The candidates field must list newly discovered terminology candidates for glossary/candidates.md only.",
            ]
        )
        text = self._request(stage=stage, system_prompt=system_prompt, user_prompt=prompt, json_mode=True)
        data = _extract_json_loose(text)
        if not isinstance(data, dict):
            raise ValueError("terminology_unify response must be a JSON object")
        return data

    def detect_hard_passages(
        self,
        *,
        text: str,
        chapter_title: str = "",
        stage: str = "detect_hard_passages",
    ) -> dict[str, Any]:
        system_prompt = (
            "You identify difficult passages in academic philosophy translations. "
            "Return strict JSON only."
        )
        prompt = "\n".join(
            [
                f"Chapter: {chapter_title}",
                "",
                "Text to inspect:",
                "```markdown",
                text,
                "```",
                "",
                "Return JSON with keys: hard_passages, report. "
                "Each hard passage should include an excerpt and a reason that mentions syntax complexity, terminology density, argument structure, instability, or key definitions."
            ]
        )
        text = self._request(stage=stage, system_prompt=system_prompt, user_prompt=prompt, json_mode=True)
        data = _extract_json_loose(text)
        if not isinstance(data, dict):
            raise ValueError("detect_hard_passages response must be a JSON object")
        return data

    def polish_final(
        self,
        *,
        text: str,
        focus_notes: str = "",
        chapter_title: str = "",
        stage: str = "final_polish",
    ) -> dict[str, Any]:
        system_prompt = (
            "You are polishing academic Chinese. Only improve the targeted sections. "
            "Do not soften philosophical terminology into literary prose. Return strict JSON only."
        )
        prompt = "\n".join(
            [
                f"Chapter: {chapter_title}",
                "",
                "Focus notes:",
                "```markdown",
                focus_notes or "(none)",
                "```",
                "",
                "Target text:",
                "```markdown",
                text,
                "```",
                "",
                "Return JSON with keys: polished_markdown, report.",
                "Only polish abstract, introduction, conclusion, and difficult passages. Leave untouched text unchanged."
            ]
        )
        response = self._request(stage=stage, system_prompt=system_prompt, user_prompt=prompt, json_mode=True)
        data = _extract_json_loose(response)
        if not isinstance(data, dict):
            raise ValueError("final_polish response must be a JSON object")
        return data

    def diagnose_error(
        self,
        *,
        log_excerpt: str,
        stage: str = "diagnose_error",
        file_path: str = "",
    ) -> dict[str, Any]:
        system_prompt = (
            "You diagnose translation pipeline errors from logs. Return strict JSON only."
        )
        prompt = _read_text(PROMPT_DIR / "supervisor_diagnose.md") + "\n\n" + "\n".join(
            [
                f"Stage: {stage}",
                f"File: {file_path}",
                "",
                "Log excerpt:",
                "```text",
                log_excerpt,
                "```",
                "",
                "Return JSON with keys: diagnosis, probable_cause, recommended_actions, needs_user_confirmation.",
            ]
        )
        response = self._request(stage=stage, system_prompt=system_prompt, user_prompt=prompt, json_mode=True)
        data = _extract_json_loose(response)
        if not isinstance(data, dict):
            raise ValueError("diagnose_error response must be a JSON object")
        return data

    def quality_check(
        self,
        *,
        source_text: str,
        target_text: str,
        stage: str,
        chapter_title: str = "",
    ) -> dict[str, Any]:
        system_prompt = (
            "You are a rigorous quality checker for translated academic Markdown. Return strict JSON only."
        )
        prompt = "\n".join(
            [
                _read_text(PROMPT_DIR / "quality_check.md"),
                "",
                f"Stage: {stage}",
                f"Chapter: {chapter_title}",
                "",
                "Source markdown:",
                "```markdown",
                source_text,
                "```",
                "",
                "Target markdown:",
                "```markdown",
                target_text,
                "```",
                "",
                "Check for omitted translation, clear mistranslation, broken markdown structure, translated code blocks, abnormal page numbers/footnotes/citations, terminology inconsistency, large English residue, and explanatory filler.",
                "Return JSON with keys: status, issues, should_retry, severity, report, repair_hints.",
            ]
        )
        response = self._request(stage=stage, system_prompt=system_prompt, user_prompt=prompt, json_mode=True)
        data = _extract_json_loose(response)
        if not isinstance(data, dict):
            raise ValueError("quality_check response must be a JSON object")
        return data

    def suggest_repair_plan(
        self,
        *,
        quality_report: dict[str, Any] | str,
        stage: str,
        chapter_title: str = "",
    ) -> dict[str, Any]:
        system_prompt = (
            "You propose conservative repair plans for a translation pipeline. Return strict JSON only."
        )
        if isinstance(quality_report, dict):
            report_text = json.dumps(quality_report, ensure_ascii=False, indent=2)
        else:
            report_text = str(quality_report)
        prompt = "\n".join(
            [
                _read_text(PROMPT_DIR / "repair_plan.md"),
                "",
                f"Stage: {stage}",
                f"Chapter: {chapter_title}",
                "",
                "Quality report:",
                "```json",
                report_text,
                "```",
                "",
                "Return JSON with keys: plan, safe_actions, needs_user_confirmation.",
            ]
        )
        response = self._request(stage=stage, system_prompt=system_prompt, user_prompt=prompt, json_mode=True)
        data = _extract_json_loose(response)
        if not isinstance(data, dict):
            raise ValueError("suggest_repair_plan response must be a JSON object")
        return data
