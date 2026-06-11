"""Monitoring orchestration."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from nodepulse.alerts import AlertDispatcher, LocalFileAlertSink, SyslogAlertSink, WebhookAlertSink
from nodepulse.checks import (
    CpuTemperatureCheck,
    DiskUsageCheck,
    LoadAverageCheck,
    MemoryUsageCheck,
    ServiceCheck,
)
from nodepulse.config import AppConfig
from nodepulse.models import AlertEvent, MonitorSummary, Severity


@dataclass(slots=True)
class HealthMonitor:
    """Coordinate checks and alert delivery."""

    config: AppConfig
    logger: logging.Logger | None = None

    def build_checks(self) -> list:
        checks = [
            DiskUsageCheck(
                mount_points=self.config.monitoring.mount_points,
                threshold_percent=self.config.monitoring.disk_threshold_percent,
            ),
            MemoryUsageCheck(threshold_percent=self.config.monitoring.memory_threshold_percent),
            LoadAverageCheck(threshold_per_cpu=self.config.monitoring.load_threshold_per_cpu),
            CpuTemperatureCheck(threshold_celsius=self.config.monitoring.cpu_temp_threshold_celsius),
        ]
        checks.extend(
            ServiceCheck(service_name=service)
            for service in self.config.monitoring.services
        )
        return checks

    def run(self) -> MonitorSummary:
        results = []
        runtime_errors: list[str] = []

        for check in self.build_checks():
            try:
                results.append(check.run())
            except Exception as exc:
                runtime_errors.append(f"{check.__class__.__name__}: {exc}")
                if self.logger is not None:
                    self.logger.exception(
                        "health check failed",
                        extra={"check": check.__class__.__name__},
                    )

        alerts = [
            AlertEvent(
                source=result.name,
                severity=result.severity if not result.healthy else Severity.INFO,
                message=result.message,
                details=result.details,
            )
            for result in results
            if not result.healthy
        ]

        dispatcher = self._build_dispatcher()
        notification_failures = dispatcher.dispatch(alerts)
        runtime_errors.extend(notification_failures)
        return MonitorSummary(results=results, alerts=alerts, runtime_errors=runtime_errors)

    def _build_dispatcher(self) -> AlertDispatcher:
        sinks = []
        alerts = self.config.alerts
        if alerts.log_file:
            sinks.append(LocalFileAlertSink(alerts.log_file))
        if alerts.syslog:
            sinks.append(
                SyslogAlertSink(
                    ident=alerts.syslog_ident,
                    facility=alerts.syslog_facility,
                )
            )
        if alerts.webhook_url:
            sinks.append(
                WebhookAlertSink(
                    alerts.webhook_url,
                    timeout_seconds=alerts.webhook_timeout_seconds,
                )
            )
        return AlertDispatcher(sinks=sinks)


def render_summary(summary: MonitorSummary) -> str:
    status = "OK" if summary.exit_code == 0 else "ALERTS" if summary.exit_code == 1 else "ERROR"
    lines = [f"NodePulse status: {status}"]
    for result in summary.results:
        state = "OK" if result.healthy else result.severity.value.upper()
        lines.append(f"- {result.name}: {state} - {result.message}")
        for key, value in result.details.items():
            lines.append(f"  {key}: {value}")
    if summary.runtime_errors:
        lines.append("Runtime issues:")
        for item in summary.runtime_errors:
            lines.append(f"- {item}")
    lines.append(f"Exit code: {summary.exit_code}")
    return "\n".join(lines)