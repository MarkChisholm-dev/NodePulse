"""Configuration loading for NodePulse."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class ConfigError(ValueError):
    """Raised when configuration cannot be parsed or validated."""


@dataclass(slots=True)
class AlertConfig:
    log_file: str | None = None
    syslog: bool = False
    syslog_ident: str = "nodepulse"
    syslog_facility: str = "user"
    webhook_url: str | None = None
    webhook_timeout_seconds: int = 5


@dataclass(slots=True)
class MonitoringConfig:
    mount_points: list[str] = field(default_factory=lambda: ["/"])
    disk_threshold_percent: int = 85
    memory_threshold_percent: int = 90
    load_threshold_per_cpu: float = 1.5
    cpu_temp_threshold_celsius: float | None = None
    services: list[str] = field(default_factory=list)


@dataclass(slots=True)
class AppConfig:
    monitoring: MonitoringConfig = field(default_factory=MonitoringConfig)
    alerts: AlertConfig = field(default_factory=AlertConfig)
    log_level: str = "WARNING"


def load_config(path: str | Path | None) -> AppConfig:
    if path is None:
        return AppConfig()

    config_path = Path(path)
    if not config_path.exists():
        raise ConfigError(f"Config file not found: {config_path}")

    payload = _load_payload(config_path)
    return _build_config(payload)


def _load_payload(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix == ".json":
        loaded = json.loads(text)
        if not isinstance(loaded, dict):
            raise ConfigError("JSON config must contain an object at the top level")
        return loaded

    if suffix in {".yml", ".yaml"}:
        return _parse_simple_yaml(text)

    try:
        loaded = json.loads(text)
    except json.JSONDecodeError:
        return _parse_simple_yaml(text)
    if not isinstance(loaded, dict):
        raise ConfigError("Config must contain an object at the top level")
    return loaded


def _build_config(payload: dict[str, Any]) -> AppConfig:
    monitoring_data = _as_dict(payload.get("monitoring", {}))
    alerts_data = _as_dict(payload.get("alerts", {}))

    monitoring = MonitoringConfig(
        mount_points=_coerce_string_list(
            payload.get("mount_points", monitoring_data.get("mount_points", ["/"]))
        ),
        disk_threshold_percent=_coerce_int(
            payload.get(
                "disk_threshold_percent",
                monitoring_data.get("disk_threshold_percent", 85),
            ),
            "disk_threshold_percent",
        ),
        memory_threshold_percent=_coerce_int(
            payload.get(
                "memory_threshold_percent",
                monitoring_data.get("memory_threshold_percent", 90),
            ),
            "memory_threshold_percent",
        ),
        load_threshold_per_cpu=_coerce_float(
            payload.get(
                "load_threshold_per_cpu",
                monitoring_data.get("load_threshold_per_cpu", 1.5),
            ),
            "load_threshold_per_cpu",
        ),
        cpu_temp_threshold_celsius=_optional_float(
            payload.get(
                "cpu_temp_threshold_celsius",
                monitoring_data.get("cpu_temp_threshold_celsius"),
            ),
            "cpu_temp_threshold_celsius",
        ),
        services=_coerce_string_list(
            payload.get("services", monitoring_data.get("services", []))
        ),
    )

    alerts = AlertConfig(
        log_file=_optional_string(payload.get("log_file", alerts_data.get("log_file"))),
        syslog=_coerce_bool(payload.get("syslog", alerts_data.get("syslog", False))),
        syslog_ident=_coerce_string(
            payload.get("syslog_ident", alerts_data.get("syslog_ident", "nodepulse")),
            "syslog_ident",
        ),
        syslog_facility=_coerce_string(
            payload.get("syslog_facility", alerts_data.get("syslog_facility", "user")),
            "syslog_facility",
        ),
        webhook_url=_optional_string(
            payload.get("webhook_url", alerts_data.get("webhook_url"))
        ),
        webhook_timeout_seconds=_coerce_int(
            payload.get(
                "webhook_timeout_seconds",
                alerts_data.get("webhook_timeout_seconds", 5),
            ),
            "webhook_timeout_seconds",
        ),
    )

    log_level = _coerce_string(payload.get("log_level", "WARNING"), "log_level")
    return AppConfig(monitoring=monitoring, alerts=alerts, log_level=log_level.upper())


def _parse_simple_yaml(text: str) -> dict[str, Any]:
    lines = [_clean_yaml_line(line) for line in text.splitlines()]
    filtered = [line for line in lines if line is not None]
    if not filtered:
        return {}

    index = 0

    def parse_block(expected_indent: int) -> tuple[Any, int]:
        nonlocal index
        items: dict[str, Any] = {}
        sequence: list[Any] | None = None

        while index < len(filtered):
            line = filtered[index]
            indent = len(line) - len(line.lstrip(" "))
            stripped = line.strip()

            if indent < expected_indent:
                break

            if stripped.startswith("- "):
                if sequence is None:
                    sequence = []
                item_text = stripped[2:].strip()
                index += 1
                if item_text:
                    sequence.append(_parse_scalar(item_text))
                    continue
                nested, _ = parse_block(indent + 2)
                sequence.append(nested)
                continue

            if sequence is not None:
                break

            key, value = _split_yaml_mapping(stripped)
            index += 1
            if value is None:
                nested, _ = parse_block(indent + 2)
                items[key] = nested
                continue
            items[key] = _parse_scalar(value)

        return (sequence if sequence is not None else items), index

    parsed, _ = parse_block(0)
    if not isinstance(parsed, dict):
        raise ConfigError("Top-level YAML content must be a mapping")
    return parsed


def _clean_yaml_line(raw_line: str) -> str | None:
    line = raw_line.rstrip()
    if not line.strip() or line.lstrip().startswith("#"):
        return None
    return line


def _split_yaml_mapping(text: str) -> tuple[str, str | None]:
    if ":" not in text:
        raise ConfigError(f"Invalid YAML mapping line: {text}")
    key, value = text.split(":", 1)
    value = value.strip()
    return key.strip(), value or None


def _parse_scalar(text: str) -> Any:
    lowered = text.lower()
    if lowered in {"true", "yes", "on"}:
        return True
    if lowered in {"false", "no", "off"}:
        return False
    if lowered in {"null", "none", "~"}:
        return None
    if text.startswith(("'", '"')) and text.endswith(("'", '"')):
        return text[1:-1]
    try:
        if "." in text:
            return float(text)
        return int(text)
    except ValueError:
        return text


def _coerce_string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        result: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise ConfigError("List items must be strings")
            result.append(item)
        return result
    raise ConfigError("Expected a list of strings")


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.lower()
        if lowered in {"true", "yes", "on", "1"}:
            return True
        if lowered in {"false", "no", "off", "0"}:
            return False
    raise ConfigError("Expected a boolean value")


def _coerce_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool):
        raise ConfigError(f"{field_name} must be an integer")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError as exc:
            raise ConfigError(f"{field_name} must be an integer") from exc
    raise ConfigError(f"{field_name} must be an integer")


def _coerce_float(value: Any, field_name: str) -> float:
    if isinstance(value, bool):
        raise ConfigError(f"{field_name} must be a number")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError as exc:
            raise ConfigError(f"{field_name} must be a number") from exc
    raise ConfigError(f"{field_name} must be a number")


def _optional_float(value: Any, field_name: str) -> float | None:
    if value is None:
        return None
    return _coerce_float(value, field_name)


def _coerce_string(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{field_name} must be a non-empty string")
    return value


def _optional_string(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ConfigError("Expected a non-empty string")
    return value


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError("Expected a mapping")
    return value