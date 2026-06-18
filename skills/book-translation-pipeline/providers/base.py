from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BaseProvider(ABC):
    """Shared interface for model-backed pipeline providers."""

    @abstractmethod
    def chat(self, *args: Any, **kwargs: Any) -> str:
        raise NotImplementedError

    def call_model(self, *args: Any, **kwargs: Any) -> str:
        return self.chat(*args, **kwargs)

    @abstractmethod
    def translate_chunk(self, *args: Any, **kwargs: Any) -> str:
        raise NotImplementedError

    @abstractmethod
    def review_chapter(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def unify_terms(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def detect_hard_passages(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def polish_final(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def diagnose_error(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def quality_check(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def suggest_repair_plan(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise NotImplementedError

