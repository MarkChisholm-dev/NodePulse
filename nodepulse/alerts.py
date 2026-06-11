"""Alert delivery backends."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from logging.handlers import SysLogHandler
from pathlib import Path
from typing import Protocol
from urllib import error, request

from nodepulse.models import AlertEvent


class NotificationError(RuntimeError):
    """Raised when a notification handler fails."""


class AlertSink(Protocol):
    def send(self, alert: AlertEvent) -> None:
        raise NotImplementedError


class LocalFileAlertSink:
    """Append alerts to a local file as JSON lines."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def send(self, alert: AlertEvent) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(alert.to_dict(), sort_keys=True))
            handle.write("\n")


class SyslogAlertSink:
    """Send alerts to syslog."""

    def __init__(self, ident: str = "nodepulse", facility: str = "user") -> None:
        self.ident = ident
        self.facility = facility
        self.logger: logging.Logger | None = None

    def _ensure_logger(self) -> logging.Logger:
        if self.logger is not None:
            return self.logger

        logger = logging.getLogger(f"nodepulse.syslog.{self.ident}")
        logger.handlers.clear()
        logger.propagate = False
        facility_value = getattr(
            SysLogHandler,
            f"LOG_{self.facility.upper()}",
            SysLogHandler.LOG_USER,
        )
        addresses: list[object] = ["/dev/log", "/var/run/syslog", ("localhost", 514)]
        last_error: Exception | None = None

        for address in addresses:
            try:
                handler = SysLogHandler(address=address, facility=facility_value)
                handler.setFormatter(logging.Formatter("%(message)s"))
                logger.addHandler(handler)
                logger.setLevel(logging.INFO)
                self.logger = logger
                return logger
            except OSError as exc:
                last_error = exc

        raise NotificationError(f"Syslog is not available: {last_error}")

    def send(self, alert: AlertEvent) -> None:
        logger = self._ensure_logger()
        logger.info(json.dumps(alert.to_dict(), sort_keys=True))


class WebhookAlertSink:
    """POST alerts to a webhook endpoint."""

    def __init__(self, url: str, timeout_seconds: int = 5) -> None:
        self.url = url
        self.timeout_seconds = timeout_seconds

    def send(self, alert: AlertEvent) -> None:
        payload = json.dumps(alert.to_dict()).encode("utf-8")
        http_request = request.Request(
            self.url,
            data=payload,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with request.urlopen(http_request, timeout=self.timeout_seconds) as response:
                if response.status >= 400:
                    raise NotificationError(f"Webhook returned HTTP {response.status}")
        except error.URLError as exc:
            raise NotificationError(f"Webhook delivery failed: {exc}") from exc


@dataclass(slots=True)
class AlertDispatcher:
    """Fan alerts out to zero or more sinks."""

    sinks: list[AlertSink]

    def dispatch(self, alerts: list[AlertEvent]) -> list[str]:
        failures: list[str] = []
        for alert in alerts:
            for sink in self.sinks:
                try:
                    sink.send(alert)
                except Exception as exc:  # pragma: no cover - defensive
                    failures.append(f"{sink.__class__.__name__}: {exc}")
        return failures