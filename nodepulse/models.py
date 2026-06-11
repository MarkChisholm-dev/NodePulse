"""Shared data models for NodePulse."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class Severity(str, Enum):
    """Alert severity levels."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass(slots=True)
class CheckResult:
    """Result from a single health check."""

    name: str
    healthy: bool
    severity: Severity
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "healthy": self.healthy,
            "severity": self.severity.value,
            "message": self.message,
            "details": self.details,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass(slots=True)
class AlertEvent:
    """Notification payload for alert handlers."""

    source: str
    severity: Severity
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "severity": self.severity.value,
            "message": self.message,
            "details": self.details,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass(slots=True)
class MonitorSummary:
    """Aggregate outcome for a monitoring run."""

    results: list[CheckResult]
    alerts: list[AlertEvent]
    runtime_errors: list[str]

    @property
    def has_alerts(self) -> bool:
        return bool(self.alerts)

    @property
    def exit_code(self) -> int:
        if self.runtime_errors:
            return 2
        if self.alerts:
            return 1
        return 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "results": [result.to_dict() for result in self.results],
            "alerts": [alert.to_dict() for alert in self.alerts],
            "runtime_errors": self.runtime_errors,
            "exit_code": self.exit_code,
        }