"""Where the managed-workflow stand-in keeps its workflows and jobs: plain folders under its directory.

This file is copied into the stand-in's directory as ``lib/qwl_managed_standin/__init__.py`` and runs there with
the standard library only: by ``deploy.py`` (through the stand-in ``qiskit_ibm_catalog``) and by the runner that
starts each job. The stand-in's directory is three levels up, or ``QWL_MANAGED_STANDIN``.
"""

import json
import os
import pathlib
import re
import time
import uuid

NAME = "QWL managed-workflow stand-in"
FINAL = ("DONE", "ERROR", "CANCELED")


def root() -> pathlib.Path:
    given = os.environ.get("QWL_MANAGED_STANDIN")
    return pathlib.Path(given).resolve() if given else pathlib.Path(__file__).resolve().parents[2]


def config() -> dict:
    try:
        return json.loads((root() / "standin.json").read_text())
    except (OSError, ValueError):
        return {}


def atomic(path, text):
    path = pathlib.Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text)
    tmp.replace(path)


def workflow_dir(title) -> pathlib.Path:
    """A workflow's folder: its files (what every upload under the title added), its wheel area, its record."""
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(title)).strip("._") or "workflow"
    return root() / "workflows" / slug


def workflow(title):
    try:
        return json.loads((workflow_dir(title) / "workflow.json").read_text())
    except (OSError, ValueError):
        return None


def titles() -> list:
    folder = root() / "workflows"
    found = []
    for path in sorted(folder.glob("*/workflow.json")) if folder.is_dir() else []:
        try:
            found.append(json.loads(path.read_text())["title"])
        except (OSError, ValueError, KeyError):
            continue
    return found


def new_job_id() -> str:
    return "standin-" + str(uuid.uuid4())


def job_dir(job_id) -> pathlib.Path:
    return root() / "jobs" / str(job_id)


def job(job_id):
    try:
        return json.loads((job_dir(job_id) / "job.json").read_text())
    except (OSError, ValueError):
        return None


def update_job(job_id, **fields) -> dict:
    """Change a job's record; one writer at a time is the runner, and a cancel only adds its request."""
    record = job(job_id) or {}
    record.update(fields, updated=time.time())
    atomic(job_dir(job_id) / "job.json", json.dumps(record, indent=2))
    return record


def status(job_id) -> str:
    """As IBM's client says it: QUEUED, INITIALIZING, RUNNING, 'RUNNING: <stage>', DONE, ERROR or CANCELED."""
    record = job(job_id) or {}
    state = record.get("status", "QUEUED")
    if state == "RUNNING":
        try:
            stage = (job_dir(job_id) / "stage.txt").read_text().strip()
        except OSError:
            stage = ""
        return f"RUNNING: {stage}" if stage else "RUNNING"
    return state
