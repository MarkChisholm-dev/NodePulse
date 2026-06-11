"""Health check implementations."""

from __future__ import annotations

import os
import shutil
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nodepulse.models import CheckResult, Severity


class HealthCheck(ABC):
    """Base class for monitor checks."""

    name: str

    @abstractmethod
    def run(self) -> CheckResult:
        raise NotImplementedError


@dataclass(slots=True)
class DiskUsageCheck(HealthCheck):
    mount_points: list[str]
    threshold_percent: int
    name: str = "disk"

    def run(self) -> CheckResult:
        details: dict[str, Any] = {"mount_points": {}}
        offenders: list[dict[str, Any]] = []

        for mount_point in self.mount_points:
            usage = shutil.disk_usage(mount_point)
            percent = round((usage.used / usage.total) * 100.0, 2)
            details["mount_points"][mount_point] = {
                "used_bytes": usage.used,
                "free_bytes": usage.free,
                "total_bytes": usage.total,
                "used_percent": percent,
            }
            if percent >= self.threshold_percent:
                offenders.append({"mount_point": mount_point, "used_percent": percent})

        if offenders:
            return CheckResult(
                name=self.name,
                healthy=False,
                severity=Severity.WARNING,
                message="Disk usage exceeds threshold",
                details={
                    **details,
                    "threshold_percent": self.threshold_percent,
                    "offenders": offenders,
                },
            )

        return CheckResult(
            name=self.name,
            healthy=True,
            severity=Severity.INFO,
            message="Disk usage is within threshold",
            details={**details, "threshold_percent": self.threshold_percent},
        )


@dataclass(slots=True)
class MemoryUsageCheck(HealthCheck):
    threshold_percent: int
    name: str = "memory"

    def run(self) -> CheckResult:
        meminfo = _read_meminfo()
        total = meminfo["MemTotal"]
        available = meminfo.get("MemAvailable")
        if available is None:
            available = (
                meminfo.get("MemFree", 0)
                + meminfo.get("Buffers", 0)
                + meminfo.get("Cached", 0)
                + meminfo.get("SReclaimable", 0)
                - meminfo.get("Shmem", 0)
            )
        used = max(total - available, 0)
        percent = round((used / total) * 100.0, 2) if total else 0.0
        healthy = percent < self.threshold_percent
        return CheckResult(
            name=self.name,
            healthy=healthy,
            severity=Severity.WARNING if not healthy else Severity.INFO,
            message=(
                "Memory utilization exceeds threshold"
                if not healthy
                else "Memory utilization is within threshold"
            ),
            details={
                "total_bytes": total * 1024,
                "available_bytes": available * 1024,
                "used_bytes": used * 1024,
                "used_percent": percent,
                "threshold_percent": self.threshold_percent,
            },
        )


@dataclass(slots=True)
class LoadAverageCheck(HealthCheck):
    threshold_per_cpu: float
    name: str = "load"

    def run(self) -> CheckResult:
        load1, load5, load15 = os.getloadavg()
        cpu_count = max(os.cpu_count() or 1, 1)
        normalized = load1 / cpu_count
        healthy = normalized < self.threshold_per_cpu
        return CheckResult(
            name=self.name,
            healthy=healthy,
            severity=Severity.WARNING if not healthy else Severity.INFO,
            message=(
                "CPU load exceeds threshold"
                if not healthy
                else "CPU load is within threshold"
            ),
            details={
                "load1": round(load1, 2),
                "load5": round(load5, 2),
                "load15": round(load15, 2),
                "cpu_count": cpu_count,
                "load_per_cpu": round(normalized, 2),
                "threshold_per_cpu": self.threshold_per_cpu,
            },
        )


@dataclass(slots=True)
class CpuTemperatureCheck(HealthCheck):
    threshold_celsius: float | None = None
    name: str = "cpu_temperature"

    def run(self) -> CheckResult:
        temperature = _read_cpu_temperature()
        if temperature is None:
            return CheckResult(
                name=self.name,
                healthy=True,
                severity=Severity.INFO,
                message="CPU temperature is not available on this host",
                details={"supported": False},
            )

        healthy = self.threshold_celsius is None or temperature < self.threshold_celsius
        return CheckResult(
            name=self.name,
            healthy=healthy,
            severity=Severity.WARNING if not healthy else Severity.INFO,
            message=(
                "CPU temperature exceeds threshold"
                if not healthy
                else "CPU temperature is within threshold"
            ),
            details={
                "supported": True,
                "temperature_celsius": round(temperature, 2),
                "threshold_celsius": self.threshold_celsius,
            },
        )


@dataclass(slots=True)
class ServiceCheck(HealthCheck):
    service_name: str
    name: str = "service"

    def run(self) -> CheckResult:
        running, method = _service_running(self.service_name)
        return CheckResult(
            name=f"service:{self.service_name}",
            healthy=running,
            severity=Severity.CRITICAL if not running else Severity.INFO,
            message=(
                f"Service {self.service_name} is not running"
                if not running
                else f"Service {self.service_name} is running"
            ),
            details={"service": self.service_name, "running": running, "method": method},
        )


def _read_meminfo() -> dict[str, int]:
    meminfo: dict[str, int] = {}
    with Path("/proc/meminfo").open("r", encoding="utf-8") as handle:
        for line in handle:
            key, value = line.split(":", 1)
            number = int(value.strip().split()[0])
            meminfo[key] = number
    if "MemTotal" not in meminfo:
        raise RuntimeError("MemTotal not found in /proc/meminfo")
    return meminfo


def _read_cpu_temperature() -> float | None:
    candidates: list[float] = []

    for sensor_path in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        try:
            value = sensor_path.read_text(encoding="utf-8").strip()
            candidates.append(float(value) / 1000.0)
        except (OSError, ValueError):
            continue

    for sensor_path in Path("/sys/class/hwmon").glob("hwmon*/temp*_input"):
        try:
            value = sensor_path.read_text(encoding="utf-8").strip()
            candidates.append(float(value) / 1000.0)
        except (OSError, ValueError):
            continue

    if not candidates:
        return None
    return max(candidates)


def _service_running(service_name: str) -> tuple[bool, str]:
    systemctl = shutil.which("systemctl")
    if systemctl is not None:
        try:
            result = subprocess.run(
                [systemctl, "is-active", service_name],
                check=False,
                capture_output=True,
                text=True,
            )
            status = result.stdout.strip()
            if status:
                return status == "active", "systemctl"
        except OSError:
            pass

    pgrep = shutil.which("pgrep")
    if pgrep is not None:
        candidates = [service_name, f"^{service_name}$"]
        for candidate in candidates:
            try:
                result = subprocess.run(
                    [pgrep, "-f", candidate],
                    check=False,
                    capture_output=True,
                    text=True,
                )
                if result.returncode == 0:
                    return True, "pgrep"
            except OSError:
                continue

    return False, "unknown"