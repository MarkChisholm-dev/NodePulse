# NodePulse

NodePulse is a lightweight Linux host monitoring CLI. It runs a focused set of health checks for disk usage, memory pressure, system load, CPU temperature, and service availability, then emits a human-readable summary and optional alerts.

It is designed for simple server-side monitoring jobs where you want a small Python tool that can be run manually, from cron, or from a scheduler without standing up a full monitoring stack.

## What It Does

NodePulse performs a single monitoring pass and returns an exit code that can be consumed by automation.

- Checks one or more mount points for disk usage thresholds.
- Reads Linux memory metrics from `/proc/meminfo`.
- Normalizes 1-minute load average by CPU count.
- Reads CPU temperature from common Linux thermal sensor paths when available.
- Verifies named services with `systemctl`, then falls back to `pgrep` if needed.
- Dispatches alerts for unhealthy checks to local files, syslog, and/or HTTP webhooks.
- Emits structured JSON logs to stderr and a readable summary to stdout.

## Supported Environment

- OS: Linux-oriented. Memory and temperature checks rely on Linux system paths.
- Python: 3.10+
- Packaging: setuptools with a `nodepulse` console script

## Installation

Install from the repository:

```bash
python -m pip install .
```

For development:

```bash
python -m pip install -e .[dev]
```

After installation, the CLI is available as:

```bash
nodepulse --help
```

You can also run it directly from the repository:

```bash
python main.py --help
```

## Command-Line Usage

```bash
nodepulse --config examples/config.yml
```

Options:

- `--config`: path to a JSON or YAML configuration file
- `--verbose`: enables informational JSON logs

If `--config` is not provided, NodePulse looks for these files in the current working directory:

- `nodepulse.json`
- `nodepulse.yml`
- `nodepulse.yaml`

If none of them exist, NodePulse runs with built-in defaults.

## Default Behavior

When no config file is supplied, NodePulse uses these defaults:

- `mount_points`: `[/]`
- `disk_threshold_percent`: `85`
- `memory_threshold_percent`: `90`
- `load_threshold_per_cpu`: `1.5`
- `cpu_temp_threshold_celsius`: disabled
- `services`: none
- `alerts.log_file`: disabled
- `alerts.syslog`: disabled
- `alerts.webhook_url`: disabled
- `log_level`: `WARNING`

## Health Checks

### Disk Usage

Checks each configured mount point with `shutil.disk_usage()`.

- Healthy when usage is below the configured threshold.
- Warns when usage is greater than or equal to the threshold.
- Includes total, used, free, and percent-used values per mount point.

### Memory Usage

Reads `/proc/meminfo` and calculates used memory from `MemAvailable` when present.

- Healthy when used percent is below the configured threshold.
- Warns when used percent is greater than or equal to the threshold.
- Includes total, available, used, percent-used, and threshold values.

### Load Average

Reads `os.getloadavg()` and divides the 1-minute load average by CPU count.

- Healthy when load per CPU is below the configured threshold.
- Warns when normalized load is greater than or equal to the threshold.
- Includes 1, 5, and 15 minute load values, CPU count, normalized load, and threshold.

### CPU Temperature

Reads from these Linux sensor locations:

- `/sys/class/thermal/thermal_zone*/temp`
- `/sys/class/hwmon/hwmon*/temp*_input`

Behavior:

- If no supported sensor is found, the check stays healthy and reports `supported: false`.
- If a threshold is configured, the check warns when temperature is greater than or equal to it.
- If no threshold is configured, temperature is observed and reported but never alerts.

### Service Availability

Checks configured services in this order:

1. `systemctl is-active <service>`
2. `pgrep -f <service>`

Behavior:

- Healthy when the service appears to be running.
- Marks the check as `critical` when the service is not running.
- Includes the detection method in the result details.

## Alerts

Alerts are generated only for unhealthy checks.

Supported sinks:

- Local file: appends one JSON object per line
- Syslog: writes JSON payloads to an available syslog socket or localhost UDP syslog
- Webhook: sends an HTTP `POST` with a JSON body

If alert delivery fails, NodePulse records the failure as a runtime error and exits with code `2`.

## Output and Exit Codes

NodePulse prints a readable summary to stdout in this format:

```text
NodePulse status: OK
- disk: OK - Disk usage is within threshold
	mount_points: {'/': {'used_bytes': 123, 'free_bytes': 456, 'total_bytes': 579, 'used_percent': 21.24}}
	threshold_percent: 85
Exit code: 0
```

Exit codes:

- `0`: all checks healthy, no runtime errors
- `1`: one or more alerts were generated
- `2`: configuration or runtime error, including failed alert delivery

When `--verbose` is enabled, NodePulse also emits structured JSON logs to stderr.

## Configuration

NodePulse accepts JSON and simple YAML configuration files.

Top-level fields:

```yaml
mount_points:
	- /
	- /var
disk_threshold_percent: 85
memory_threshold_percent: 90
load_threshold_per_cpu: 1.5
cpu_temp_threshold_celsius: 80
services:
	- nginx
	- postgresql
alerts:
	log_file: /var/log/nodepulse-alerts.log
	syslog: true
	syslog_ident: nodepulse
	syslog_facility: user
	webhook_url: http://localhost:9000/alerts
	webhook_timeout_seconds: 5
log_level: INFO
```

Equivalent JSON example:

```json
{
	"mount_points": ["/", "/var"],
	"disk_threshold_percent": 85,
	"memory_threshold_percent": 90,
	"load_threshold_per_cpu": 1.5,
	"cpu_temp_threshold_celsius": 80,
	"services": ["nginx", "postgresql", "docker"],
	"alerts": {
		"log_file": "/var/log/nodepulse-alerts.log",
		"syslog": true,
		"syslog_ident": "nodepulse",
		"syslog_facility": "user",
		"webhook_url": "http://localhost:9000/alerts",
		"webhook_timeout_seconds": 5
	},
	"log_level": "INFO"
}
```

Example files are included in `examples/config.yml` and `examples/config.json`.

### Configuration Notes

- `mount_points` accepts a string or list of strings.
- `services` accepts a string or list of strings.
- `syslog_facility` defaults to `user`.
- `webhook_timeout_seconds` defaults to `5`.
- `log_level` controls structured logger verbosity and is normalized to uppercase.

The YAML parser is intentionally small and supports the subset used by the example configs: mappings, lists, numbers, booleans, nulls, and quoted strings.

## Example Runs

Run with defaults:

```bash
nodepulse
```

Run with a YAML config and verbose logging:

```bash
nodepulse --config examples/config.yml --verbose
```

Run with a JSON config from the repository entrypoint:

```bash
python main.py --config examples/config.json
```

## Development

Install development dependencies:

```bash
python -m pip install -e .[dev]
```

Run linting:

```bash
ruff check .
```

Run tests:

```bash
python -m unittest discover -s tests -p 'test_*.py' -v
```

Build distributions:

```bash
python -m build
```

## CI/CD

GitHub Actions workflows are included.

### CI

The CI workflow runs on pushes to `main` and `master`, plus pull requests.

It currently:

- tests on Python 3.10, 3.11, 3.12, and 3.13
- runs Ruff linting
- runs the unit test suite
- builds source and wheel distributions

### Release

The release workflow runs when a tag matching `v*` is pushed.

It:

- reinstalls the package with dev tooling
- reruns lint and tests
- builds release artifacts
- publishes to PyPI via GitHub Actions trusted publishing
- creates a GitHub Release and attaches the generated files from `dist/`

## Repository Layout

```text
main.py
nodepulse/
	alerts.py
	checks.py
	cli.py
	config.py
	logging_utils.py
	models.py
	monitor.py
examples/
	config.json
	config.yml
tests/
	test_nodepulse.py
```

## Current Scope

NodePulse is intentionally small. It does not include:

- a daemon or background service mode
- a metrics exporter
- persistent state between runs
- a full YAML parser beyond the supported simple config subset

That makes it a good fit for cron, systemd timers, container health scripts, or lightweight scheduled checks in CI or ops automation.
