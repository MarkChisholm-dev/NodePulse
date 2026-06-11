"""Command-line interface for NodePulse."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Sequence

from nodepulse.config import ConfigError, load_config
from nodepulse.logging_utils import configure_logging
from nodepulse.monitor import HealthMonitor, render_summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="NodePulse server monitoring utility")
    parser.add_argument("--config", help="Path to a JSON or YAML configuration file")
    parser.add_argument("--verbose", action="store_true", help="Enable informational logs")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    config_path = _resolve_config_path(args.config)
    try:
        config = load_config(config_path)
    except ConfigError as exc:
        print(f"Configuration error: {exc}")
        return 2

    logger = configure_logging("INFO" if args.verbose else config.log_level)
    logger.info(
        "starting monitoring run",
        extra={"event": "start", "details": {"config": config_path}},
    )

    monitor = HealthMonitor(config=config, logger=logger)
    summary = monitor.run()

    logger.info(
        "monitoring run completed",
        extra={"event": "summary", "details": summary.to_dict()},
    )
    print(render_summary(summary))
    return summary.exit_code


def _resolve_config_path(config_argument: str | None) -> str | None:
    if config_argument:
        return config_argument

    for candidate in ("nodepulse.json", "nodepulse.yml", "nodepulse.yaml"):
        if Path(candidate).exists():
            return candidate
    return None