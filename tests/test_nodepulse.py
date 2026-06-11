from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest import TestCase, mock

from nodepulse.alerts import AlertDispatcher, LocalFileAlertSink, WebhookAlertSink
from nodepulse.checks import (
    CpuTemperatureCheck,
    DiskUsageCheck,
    LoadAverageCheck,
    MemoryUsageCheck,
    ServiceCheck,
)
from nodepulse.config import load_config
from nodepulse.models import AlertEvent, Severity
from nodepulse.monitor import HealthMonitor, render_summary


class ConfigTests(TestCase):
    def test_load_json_config(self) -> None:
        payload = {
            "mount_points": ["/", "/var"],
            "disk_threshold_percent": 80,
            "memory_threshold_percent": 88,
            "load_threshold_per_cpu": 1.25,
            "services": ["nginx"],
            "alerts": {"log_file": "/tmp/nodepulse.log", "syslog": False},
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            config = load_config(path)

        self.assertEqual(config.monitoring.mount_points, ["/", "/var"])
        self.assertEqual(config.monitoring.disk_threshold_percent, 80)
        self.assertEqual(config.monitoring.services, ["nginx"])
        self.assertEqual(config.alerts.log_file, "/tmp/nodepulse.log")

    def test_load_yaml_config(self) -> None:
        text = """
mount_points:
  - /
  - /srv
disk_threshold_percent: 90
memory_threshold_percent: 91
load_threshold_per_cpu: 2.0
services:
  - docker
alerts:
  log_file: /tmp/nodepulse.log
  syslog: true
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.yml"
            path.write_text(text, encoding="utf-8")
            config = load_config(path)

        self.assertEqual(config.monitoring.mount_points, ["/", "/srv"])
        self.assertTrue(config.alerts.syslog)


class CheckTests(TestCase):
    def test_disk_usage_alerts_when_threshold_exceeded(self) -> None:
        check = DiskUsageCheck(mount_points=["/"], threshold_percent=50)
        with mock.patch("nodepulse.checks.shutil.disk_usage") as disk_usage:
            disk_usage.return_value = mock.Mock(total=100, used=60, free=40)
            result = check.run()

        self.assertFalse(result.healthy)
        self.assertEqual(result.severity, Severity.WARNING)

    def test_memory_usage_uses_meminfo(self) -> None:
        check = MemoryUsageCheck(threshold_percent=80)
        with mock.patch(
            "nodepulse.checks._read_meminfo",
            return_value={"MemTotal": 1000, "MemAvailable": 100},
        ):
            result = check.run()

        self.assertFalse(result.healthy)
        self.assertIn("used_percent", result.details)

    def test_load_average_normalizes_per_cpu(self) -> None:
        check = LoadAverageCheck(threshold_per_cpu=1.0)
        with mock.patch("nodepulse.checks.os.getloadavg", return_value=(4.0, 2.0, 1.0)), mock.patch(
            "nodepulse.checks.os.cpu_count", return_value=2
        ):
            result = check.run()

        self.assertFalse(result.healthy)
        self.assertEqual(result.details["load_per_cpu"], 2.0)

    def test_cpu_temp_reports_unsupported_hosts(self) -> None:
        check = CpuTemperatureCheck(threshold_celsius=80)
        with mock.patch("nodepulse.checks._read_cpu_temperature", return_value=None):
            result = check.run()

        self.assertTrue(result.healthy)
        self.assertFalse(result.details["supported"])

    def test_service_check_uses_service_probe(self) -> None:
        check = ServiceCheck(service_name="nginx")
        with mock.patch("nodepulse.checks._service_running", return_value=(False, "systemctl")):
            result = check.run()

        self.assertFalse(result.healthy)
        self.assertEqual(result.details["method"], "systemctl")


class DeliveryTests(TestCase):
    def test_local_file_sink_writes_json_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "alerts.log"
            sink = LocalFileAlertSink(path)
            sink.send(AlertEvent(source="disk", severity=Severity.WARNING, message="high disk"))
            contents = path.read_text(encoding="utf-8").strip()

        payload = json.loads(contents)
        self.assertEqual(payload["source"], "disk")

    def test_webhook_sink_posts_json(self) -> None:
        sink = WebhookAlertSink("http://example.test/alerts", timeout_seconds=1)
        fake_response = mock.Mock(status=200)
        fake_response.__enter__ = mock.Mock(return_value=fake_response)
        fake_response.__exit__ = mock.Mock(return_value=False)
        with mock.patch("nodepulse.alerts.request.urlopen", return_value=fake_response) as urlopen:
            sink.send(AlertEvent(source="memory", severity=Severity.WARNING, message="high memory"))

        self.assertTrue(urlopen.called)

    def test_alert_dispatcher_collects_failures(self) -> None:
        class BrokenSink:
            def send(self, alert: AlertEvent) -> None:
                raise RuntimeError("broken")

        dispatcher = AlertDispatcher(sinks=[BrokenSink()])
        failures = dispatcher.dispatch(
            [AlertEvent(source="disk", severity=Severity.WARNING, message="high")]
        )
        self.assertTrue(failures)


class MonitorTests(TestCase):
    def test_monitor_renders_summary_and_exit_code(self) -> None:
        config = load_config(None)
        monitor = HealthMonitor(config=config)
        with mock.patch.object(HealthMonitor, "build_checks", return_value=[]):
            summary = monitor.run()

        rendered = render_summary(summary)
        self.assertIn("NodePulse status: OK", rendered)
        self.assertEqual(summary.exit_code, 0)