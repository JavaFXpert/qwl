"""Run directories: every run has its own, and nothing a run wrote is replaced by a later run.

A workload's runs live side by side under ``<root>/runs/<run id>/``, and ``<root>/latest`` points at
the newest. (An earlier QWL kept one run directly in ``<root>``; ``run_before`` reads it, so it can
still be continued.) ``<root>`` is ``.qwl/<name>`` unless the workload sets ``runtime.state_dir``. Each run
directory holds the run's record (``run.json``), its event log, task results and outputs.

The functions listed in ``EMBEDDED`` are copied into every generated script (as ``refs.number_expr``
is), so that ``python workload.py`` chooses its run directory exactly as ``qwl run`` does. Keep
them self-contained: they use ``datetime``, ``json``, ``os`` and ``pathlib`` and each other, nothing else.
"""

from __future__ import annotations

import datetime
import json
import os
import pathlib


class RunChoice(Exception):
    """No run directory could be chosen. The text says why, and what to do instead."""


def run_alive(pid):
    """Whether the process that was working on a run is still there."""
    try:
        os.kill(int(pid), 0)
    except (OSError, TypeError, ValueError):
        return False
    try:  # a finished child that nobody has collected yet is not running
        with open(f"/proc/{int(pid)}/stat") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


def run_before(root):
    """The run that an earlier QWL kept directly in ``root``, when runs had no directories of their own; None if
    there is none. It is read as a run like any other, so that it can still be continued: above all, a job that
    is waiting at IBM is collected and not paid for again."""
    root = pathlib.Path(root)
    try:
        fingerprint = (root / "fingerprint").read_text().strip()
        events = [json.loads(line) for line in (root / "events.jsonl").read_text().splitlines() if line.strip()]
    except (OSError, ValueError):
        return None
    if not fingerprint or not events:
        return None
    try:
        record = json.loads((root / "run.json").read_text())   # written once it has been continued by this QWL
    except (OSError, ValueError):
        record = {}
    if not isinstance(record, dict) or "status" not in record:
        last = events[-1]
        status = {"run_completed": "completed", "run_waiting": "waiting"}.get(last.get("event"), "interrupted")
        if status == "completed" and not ((root / "outputs.json").exists() or (root / "dry-run.json").exists()):
            status = "partial"                                  # it ran one task of several
        record = {"status": status, "started": events[0].get("time"),
                  "waiting": last if status == "waiting" else None}
    record.update(run_id=root.name, path=str(root), fingerprint=fingerprint, before=True)
    return record


def run_records(root):
    """What the runs under ``root`` recorded about themselves, newest first."""
    found = [record for record in [run_before(root)] if record]
    for path in pathlib.Path(root).glob("runs/*/run.json"):
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict):
            continue
        record["path"] = str(path.parent)
        record.setdefault("run_id", path.parent.name)
        found.append(record)
    for record in found:
        if record.get("status") == "running" and not run_alive(record.get("pid")):
            record["status"] = "interrupted"  # its process went away without saying how it ended
    return sorted(found, key=lambda r: (str(r.get("started") or ""), r["run_id"]), reverse=True)


def run_new(root, name):
    """Make the directory of a new run and point ``<root>/latest`` at it; -> its path."""
    runs = pathlib.Path(root) / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    while True:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        path = runs / f"{name}-{stamp}-{os.urandom(2).hex()}"
        try:
            path.mkdir()
            break
        except FileExistsError:
            continue
    link = pathlib.Path(root) / "latest"
    try:
        if link.is_symlink() or link.exists():
            link.unlink()
        os.symlink(os.path.join("runs", path.name), link)
    except OSError:  # no links here: a file that holds the run's ID
        try:
            link.write_text(path.name + "\n")
        except OSError:
            pass
    return path


def run_open(root, name, fingerprint, resume=False, only=None, force=False):
    """The directory this run works in; -> (path, a note for the log or None). Raises RunChoice.

    A plain run always gets a new directory. ``resume`` is True for the latest run of this very
    document and inputs that did not finish, or a run ID. ``only`` (one task of a run) continues
    the latest run of this document and inputs, or starts one. ``fingerprint`` identifies the
    document and its inputs: a run of another document or of other inputs is never picked up.
    """
    records = run_records(root)
    same = [r for r in records if r.get("fingerprint") == fingerprint]
    kept = f"Earlier runs are kept as they are under {pathlib.Path(root) / 'runs'}"
    if isinstance(resume, str):
        named = [r for r in records if r["run_id"] == resume]
        if not named:
            have = ", ".join(r["run_id"] for r in records[:5]) or "none"
            raise RunChoice(f"no run '{resume}' under {pathlib.Path(root) / 'runs'} (most recent: {have})")
        if named[0].get("fingerprint") != fingerprint and not force:
            raise RunChoice(f"run {resume} was made from a different version of this workload, or with different "
                            "inputs, so it is not continued. It is kept as it is. Run without --resume to start "
                            "a new run beside it.")
        chosen, note = named[0], f"continuing run {resume}"
    elif resume:
        idle = [r for r in same if r.get("status") != "running"]
        open_ = [r for r in idle if r.get("status") != "completed"]
        if open_:
            chosen, note = open_[0], f"continuing run {open_[0]['run_id']}"
        elif idle:
            chosen, note = idle[0], f"run {idle[0]['run_id']} had already finished: nothing is run again"
        elif same:
            raise RunChoice(f"run {same[0]['run_id']} of this workload is still running (process "
                            f"{same[0].get('pid')}); there is no other run of it to continue")
        else:
            raise RunChoice("there is no run of this workload with these inputs to continue"
                            + (f". {kept}; a run of an edited workload or of other inputs is a new run: "
                               "run without --resume." if records else ": run without --resume."))
    elif only is not None:
        chosen, note = (same[0], f"task {only} in run {same[0]['run_id']}") if same else (None, None)
    else:
        if same and same[0].get("status") == "waiting" and not force:
            job = (same[0].get("waiting") or {}).get("job_id")
            raise RunChoice(f"run {same[0]['run_id']} of this workload is waiting for job {job}. Collect it with "
                            "--resume --detach. To start another run beside it, pass --force: that run is kept, "
                            "and its job is not cancelled.")
        chosen, note = None, None
    if chosen is None:
        return run_new(root, name), note
    if chosen.get("before") and note:
        note += f" (kept in {chosen['path']} by an earlier QWL, from before every run had a directory of its own)"
    return pathlib.Path(chosen["path"]), note


EMBEDDED = (RunChoice, run_alive, run_before, run_records, run_new, run_open)


# ---------------------------------------------------------------------------
# For the command line and the agent tools (not copied into scripts).
# ---------------------------------------------------------------------------
def local_roots(base=".") -> list:
    """The run roots of the workloads that were run from ``base``: ``.qwl/<name>``."""
    return sorted(p.parent for p in pathlib.Path(base).glob(".qwl/*/runs") if p.is_dir())


def find_local(run_id, base="."):
    """The directory of a run made by ``qwl run`` from ``base``, or None."""
    if not run_id or "/" in str(run_id) or os.sep in str(run_id) or str(run_id).startswith("."):
        return None
    for root in local_roots(base):
        path = root / "runs" / str(run_id)
        if (path / "run.json").is_file():
            return path
    return None


def prune(root, keep=None, older_than=None, dry_run=False) -> list:
    """Remove finished runs under ``root``: all but the newest ``keep``, or those that ended more than
    ``older_than`` seconds ago. Runs that are running or waiting for a job are never removed. -> the run IDs."""
    import shutil
    import time

    removed = []
    if keep is None and older_than is None:
        return removed
    for n, record in enumerate(run_records(root)):
        if record.get("status") in ("running", "waiting") or record.get("before"):
            continue                            # nor the run an earlier QWL kept in the folder itself
        path = pathlib.Path(record["path"])
        old = older_than is not None and time.time() - path.stat().st_mtime > older_than
        extra = keep is not None and n >= keep
        if (keep is not None and not extra) or (older_than is not None and not old):
            continue
        removed.append(record["run_id"])
        if not dry_run:
            shutil.rmtree(path)
    return removed
