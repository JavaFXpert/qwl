"""Settings of the service, read from environment variables of the host. None of them is a secret.

The IBM account is not configured here: ``qwl`` reads ``QISKIT_IBM_TOKEN`` and ``QISKIT_IBM_INSTANCE`` from the
environment the service was started in, and the service never reads them except to keep them out of what it
returns and logs (see ``redact``).
"""

from __future__ import annotations

import dataclasses
import os
import pathlib
import shlex
import sys

from .auth import parse

# The environment this service was built and tested with. /health reports any difference.
PINS = {"qwl": "0.3.10", "qiskit": "2.6.3", "qiskit-aer": "0.18.4", "qiskit-ibm-runtime": "0.52.1"}

SECRET_VARIABLES = ("QISKIT_IBM_TOKEN", "QISKIT_IBM_INSTANCE")


def _flag(value: str | None) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


@dataclasses.dataclass(frozen=True)
class Config:
    workloads: pathlib.Path          # the only workloads (and Python modules) the service will run
    home: pathlib.Path               # QWL_HOME: run records, saved plans, simulations. Persistent storage.
    hardware: bool = False           # whether anything may contact IBM: plans, backends, submissions, collection
    collect_interval: float = 25.0   # seconds between two passes of the background collector
    settle: float = 30.0             # seconds 'qwl submit' and 'qwl collect' wait for the step they start
    simulate_timeout: float = 300.0
    ibm_timeout: float = 240.0       # plan, backends
    qwl: tuple = (sys.executable, "-m", "qwl.cli")
    planner_keys: dict = dataclasses.field(default_factory=dict)    # name -> SHA-256 of the key
    approver_keys: dict = dataclasses.field(default_factory=dict)
    approval_hours: float = 24.0     # how long an approval stays good for its one run
    queue_limit: int = 20            # simulations that may wait their turn at once; more are refused (429)
    require_keys: bool = False       # refuse to start without API keys: for a service on a public address

    @classmethod
    def from_env(cls, env=None) -> "Config":
        env = os.environ if env is None else env
        home = env.get("QWL_HOME") or "~/.qwl/service"
        command = env.get("QWL_SERVICE_QWL")
        return cls(
            workloads=pathlib.Path(env.get("QWL_SERVICE_WORKLOADS", "workloads")).expanduser().resolve(),
            home=pathlib.Path(home).expanduser().resolve(),
            hardware=_flag(env.get("QWL_SERVICE_HARDWARE")),
            collect_interval=float(env.get("QWL_SERVICE_COLLECT_INTERVAL", "25")),
            settle=float(env.get("QWL_SERVICE_SETTLE", "30")),
            simulate_timeout=float(env.get("QWL_SERVICE_SIMULATE_TIMEOUT", "300")),
            ibm_timeout=float(env.get("QWL_SERVICE_IBM_TIMEOUT", "240")),
            qwl=tuple(shlex.split(command)) if command else (sys.executable, "-m", "qwl.cli"),
            planner_keys=parse(env.get("QWL_SERVICE_PLANNER_KEYS"), "QWL_SERVICE_PLANNER_KEYS"),
            approver_keys=parse(env.get("QWL_SERVICE_APPROVER_KEYS"), "QWL_SERVICE_APPROVER_KEYS"),
            approval_hours=float(env.get("QWL_SERVICE_APPROVAL_HOURS", "24")),
            queue_limit=int(env.get("QWL_SERVICE_QUEUE_LIMIT", "20")),
            require_keys=_flag(env.get("QWL_SERVICE_REQUIRE_KEYS")),
        )


def redact(value):
    """``value`` with the IBM credentials of this process replaced, wherever they occur in it. A safeguard for
    text that comes back from a subprocess (an error, a log tail): QWL does not print them, and this makes sure."""
    secrets = [v for v in (os.environ.get(n) for n in SECRET_VARIABLES) if v and len(v.strip()) >= 6]
    if not secrets:
        return value

    def scrub(item):
        if isinstance(item, str):
            for secret in secrets:
                item = item.replace(secret, "[redacted]").replace(secret.strip(), "[redacted]")
            return item
        if isinstance(item, dict):
            return {scrub(k): scrub(v) for k, v in item.items()}
        if isinstance(item, (list, tuple)):
            return [scrub(v) for v in item]
        return item

    return scrub(value)
