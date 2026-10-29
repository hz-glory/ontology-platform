"""Validation result types shared by the ontology kernel and API."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


class ValidationStage(StrEnum):
    PACK_SCHEMA = "pack_schema"
    PACK_SEMANTIC = "pack_semantic"
    OVERLAY_SCHEMA = "overlay_schema"
    OVERLAY_SEMANTIC = "overlay_semantic"
    DATA_COMPATIBILITY = "data_compatibility"


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    """One machine-readable validation problem."""

    code: str
    message: str
    path: str = ""
    severity: Severity = Severity.ERROR
    stage: ValidationStage = ValidationStage.PACK_SEMANTIC
    suggestion: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "path": self.path,
            "message": self.message,
            "severity": self.severity.value,
            "stage": self.stage.value,
            "suggestion": self.suggestion,
        }


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """A collection of validation issues with error/warning helpers."""

    issues: tuple[ValidationIssue, ...] = ()

    @property
    def errors(self) -> tuple[ValidationIssue, ...]:
        return tuple(issue for issue in self.issues if issue.severity is Severity.ERROR)

    @property
    def warnings(self) -> tuple[ValidationIssue, ...]:
        return tuple(issue for issue in self.issues if issue.severity is Severity.WARNING)

    @property
    def ok(self) -> bool:
        return not self.errors

    def merge(self, other: ValidationResult) -> ValidationResult:
        return ValidationResult(issues=self.issues + other.issues)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "errors": [issue.to_dict() for issue in self.errors],
            "warnings": [issue.to_dict() for issue in self.warnings],
        }

    def __bool__(self) -> bool:
        return self.ok
