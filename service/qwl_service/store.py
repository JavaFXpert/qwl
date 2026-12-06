"""The workloads the service may run, and the record it keeps of the hardware runs it submitted."""

from __future__ import annotations

import datetime
import json
import os
import pathlib
import re
import tempfile

import yaml

NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
SUFFIX = ".qwl.yaml"
FINISHED = ("completed", "failed", "interrupted")
SIMULATION = "simulation"            # the kind of a run record for a simulation the service queued


def now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


class Workloads:
    """The registered workloads: the ``NAME.qwl.yaml`` files directly in one directory on the server.

    A workload is only ever found by looking through that directory; a name from a request is never turned
    into a path. A file that is a link to somewhere outside the directory is not served. The Python modules
    their ``compute`` steps name are the ones beside them, which QWL finds from the workload's own folder.
    """

    def __init__(self, directory: pathlib.Path):
        self.directory = directory.resolve()

    def _files(self) -> dict:
        found = {}
        if not self.directory.is_dir():
            return found
        for path in sorted(self.directory.glob("*" + SUFFIX)):
            name = path.name[:-len(SUFFIX)]
            if NAME.fullmatch(name) and path.is_file() and path.resolve().parent == self.directory:
                found[name] = path.resolve()
        return found

    def path(self, name: str) -> pathlib.Path | None:
        return self._files().get(name)

    def describe(self) -> list:
        out = []
        for name, path in self._files().items():
            entry = {"name": name, "file": path.name}
            try:
                doc = yaml.safe_load(path.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError) as e:
                entry["problem"] = f"cannot be read: {type(e).__name__}"
                out.append(entry)
                continue
            if isinstance(doc, dict):
                entry.update(document_name=doc.get("name"), description=doc.get("description"),
                             inputs=doc.get("inputs") or {}, expectations=len(doc.get("expect") or []),
                             runtime=(doc.get("runtime") or {}).get("type", "client")
                             if isinstance(doc.get("runtime"), dict) else "client")
            out.append(entry)
        return out


def _write(path: pathlib.Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w") as fh:
        json.dump(record, fh, indent=2, default=str)
    os.replace(tmp, path)


class Approvals:
    """What became of each plan, under ``<QWL home>/service/approvals/<approval code>.json``.

    A plan's record goes ``planned`` -> ``approved`` (by a named approver) -> ``submitting`` -> ``used`` (by one
    run). ``submitting`` is written before QWL is asked to submit, so that a submission whose outcome is not
    known (a crash, a timeout) can never be repeated with the same approval. A plan made again after its
    approval was used, or had expired, starts a new record; the old one is kept under ``history``.
    """

    def __init__(self, home: pathlib.Path):
        self.folder = home / "service" / "approvals"

    def _file(self, code: str) -> pathlib.Path | None:
        return self.folder / f"{code}.json" if re.fullmatch(r"[0-9a-f]{12}", code or "") else None

    def load(self, code: str) -> dict | None:
        path = self._file(code)
        if path is None or not path.is_file():
            return None
        return json.loads(path.read_text())

    def save(self, record: dict) -> None:
        _write(self._file(record["approval_code"]), record)

    def all(self) -> list:
        found = []
        for path in sorted(self.folder.glob("*.json")) if self.folder.is_dir() else []:
            try:
                found.append(json.loads(path.read_text()))
            except (OSError, ValueError):
                continue
        return sorted(found, key=lambda r: r.get("planned_at") or "", reverse=True)


class Runs:
    """One JSON file per run, under ``<QWL home>/service/runs``: each hardware run this service submitted, and
    each simulation it queued (``"kind": "simulation"``). QWL keeps its own record of a run under
    ``<QWL home>/runs`` (or ``.qwl`` for a simulation); this one adds which registered workload it came from and
    the last state the service saw, so that runs and their results survive a restart."""

    def __init__(self, home: pathlib.Path):
        self.folder = home / "service" / "runs"

    def _file(self, run_id: str) -> pathlib.Path | None:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,127}", run_id or ""):
            return None
        return self.folder / f"{run_id}.json"

    def load(self, run_id: str) -> dict | None:
        path = self._file(run_id)
        if path is None or not path.is_file():
            return None
        return json.loads(path.read_text())

    def save(self, record: dict) -> None:
        path = self._file(record["run_id"])
        if path is None:
            raise ValueError(f"not a run ID: {record['run_id']!r}")
        _write(path, record)

    def all(self) -> list:
        if not self.folder.is_dir():
            return []
        found = []
        for path in self.folder.glob("*.json"):
            try:
                found.append(json.loads(path.read_text()))
            except (OSError, ValueError):
                continue
        return sorted(found, key=lambda r: r.get("submitted_at") or "", reverse=True)

    def unfinished(self) -> list:
        return [r for r in self.all() if (r.get("state") or {}).get("status") not in FINISHED]

    def pending(self) -> list:
        """The hardware runs still to be followed at IBM: simulations are the service's own work, not IBM's."""
        return [r for r in self.unfinished() if r.get("kind") != SIMULATION]

    def simulations(self) -> list:
        """The simulations that have not finished, oldest first."""
        return sorted((r for r in self.unfinished() if r.get("kind") == SIMULATION),
                      key=lambda r: r.get("queued") or 0)
