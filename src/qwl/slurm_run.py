"""Run a workload whose runtime is Slurm: compile it, hand the job files to the scheduler, wait, read the result.

The scheduler is whatever ``sbatch`` is on PATH. Where there is none, QWL's stand-in is used
(see standin.py), so the same request works on a laptop or an agent's machine as on a cluster.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

from . import standin, targets


class SlurmRunError(Exception):
    pass


LOOSE_OPTIONS = ("with one job per task (coupling: loose), run options such as --resume are given to the jobs "
                 "themselves: use 'qwl compile' and submit the files")


def scheduler(env) -> tuple:
    """-> ("slurm" | "stand-in", env). Puts the stand-in on PATH when this machine has no sbatch."""
    env = dict(env)
    if shutil.which("sbatch", path=env.get("PATH")) is None:
        root = pathlib.Path(env.get("QWL_SLURM_STANDIN") or "~/.qwl/slurm-standin").expanduser()
        made = standin.install(root)
        env["PATH"] = made["bin"] + os.pathsep + env.get("PATH", "")
    try:
        said = subprocess.run(["sbatch", "--version"], env=env, capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        said = ""
    return ("stand-in" if "stand-in" in said else "slurm"), env


def state_root(a, outdir) -> pathlib.Path:
    """Where the runs of a Slurm workload are kept: ``runtime.state_dir`` (beside the job files unless it is
    absolute), or ``.qwl/<name>`` in the directory ``qwl run`` was called from."""
    given = (a.doc.get("runtime") or {}).get("state_dir")
    if not given:
        return pathlib.Path(".qwl", a.doc["name"]).resolve()
    path = pathlib.Path(os.path.expandvars(given))
    return path if path.is_absolute() else pathlib.Path(outdir).resolve() / path


def run(a, outdir, state_dir, env, extra=(), timeout=None, write=None) -> dict:
    """Compile ``a`` into ``outdir``, submit its jobs with ``state_dir`` as the directory of this run, and wait.

    -> {"scheduler", "jobs": [{"job", "task", "name", "state", "usage"}], "job_files": {name: text}, "outputs",
        "state_dir", "not_tested"}. With the stand-in, each job has ``usage`` (what it used beside what it
    requested) and ``not_tested`` lists what a job that completes there has not shown.
    """
    import time

    outdir = pathlib.Path(outdir).resolve()
    write(a, outdir)
    rt = a.doc["runtime"]
    kind, env = scheduler(env)
    if not (rt.get("venv") or rt.get("modules")):       # the job files say "python": make it the one running this
        env["PATH"] = os.path.dirname(sys.executable) + os.pathsep + env.get("PATH", "")
    state = pathlib.Path(state_dir).resolve()            # the directory of this run: every job reads and writes it
    state.mkdir(parents=True, exist_ok=True)
    env["QWL_STATE_DIR"] = str(state)
    env.setdefault("QWL_RUN_ID", state.name)
    tight = rt.get("coupling", "tight") == "tight"
    if not tight and "seed" not in a.doc["target"] and "QWL_SEED" not in env:
        env["QWL_SEED"] = str(int.from_bytes(os.urandom(4), "big"))      # one seed for all the jobs of this run
    if tight:
        command = ["sbatch", "--wait", "--parsable", "job.sbatch", *extra]
    else:
        if extra:
            raise SlurmRunError(LOOSE_OPTIONS)
        command = ["bash", "submit.sh"]
        if kind != "stand-in":
            env["SBATCH_WAIT"] = "1"                     # Slurm: each sbatch returns when its job has ended
    began = time.monotonic()
    try:
        proc = subprocess.run(command, cwd=outdir, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise SlurmRunError(f"the jobs were still running after {timeout} seconds") from None
    if tight:
        found = re.search(r"\d+", proc.stdout)
        ids = [(a.order[0] if len(a.order) == 1 else "(all tasks)", found.group(0))] if found else []
    else:
        ids = re.findall(r"^(\S+): job (\d+)", proc.stdout, re.M)
    ok = proc.returncode == 0
    if kind == "stand-in" and not tight and ok:
        # The stand-in was handed every job at once and runs those whose dependencies are met side by side,
        # as a cluster does. Wait here until each has ended, or can never start.
        left = None if timeout is None else timeout - (time.monotonic() - began)
        ok = _wait(ids, env, left)
    jobs = []
    for task, job in ids:
        name = a.doc["name"] if tight else f"{a.doc['name']}-{task}"
        row = {"job": job, "task": task, "name": name, "state": "COMPLETED" if ok else "UNKNOWN",
               "output_file": f"{name}-{job}.out"}
        if kind == "stand-in":
            try:
                record = standin_job(job, env)
                row.update(state=record["state"], usage=record.get("usage"))
                if record["state"] == "PENDING" and record.get("reason") == "DependencyNeverSatisfied":
                    row["state"] = "NEVER STARTED"       # a job it depends on did not succeed
            except (OSError, ValueError):
                pass
        jobs.append(row)
    job_files = targets.slurm(a)                         # the files of this compile, not leftovers of an earlier one
    result = {"scheduler": kind, "jobs": jobs, "job_files": job_files, "state_dir": str(state)}
    if kind == "stand-in":
        result["not_tested"] = list(standin.NOT_TESTED)
        result["memory_requests"] = "reported only" if env.get("QWL_STANDIN_MEMORY") == "warn" else "enforced"
    if not ok:
        tail = ""
        stopped = [j for j in jobs if j["state"] not in ("COMPLETED", "NEVER STARTED", "UNKNOWN")]
        written = [outdir / j["output_file"] for j in stopped if (outdir / j["output_file"]).exists()] or \
            sorted(outdir.glob("*.out"), key=lambda path: path.stat().st_mtime, reverse=True)
        for path in written:                             # the job that stopped says what went wrong
            if path.read_text().strip():
                tail = path.read_text().strip()[-1500:]
                break
        hint = ""
        if a.access == "qrmi" and kind == "stand-in" and "QRMI has no resource" in tail:
            hint = ("\nThe stand-in was given no quantum computer. The person names one to it with "
                    "'qwl slurm-standin DIR --qpu NAME' and puts DIR/bin first on PATH.")
        for j in stopped:
            if (j.get("usage") or {}).get("over_memory"):
                hint += f"\njob {j['job']} ({j['task']}) {j['state']}: {j['usage']['over_memory']}"
        error = SlurmRunError((tail or proc.stderr.strip() or proc.stdout.strip() or "the jobs failed") + hint)
        error.result = result
        raise error
    outputs = state / "outputs.json"
    result["outputs"] = json.loads(outputs.read_text()) if outputs.exists() else None
    return result


def _wait(ids, env, timeout) -> bool:
    """Wait for the stand-in's jobs; -> whether every one completed. On a timeout the jobs are cancelled."""
    import time

    deadline = None if timeout is None else time.monotonic() + max(timeout, 0)
    while True:
        records = []
        for _, job in ids:
            try:
                records.append(standin_job(job, env))
            except (OSError, ValueError):
                records.append({"state": "PENDING"})     # being written this moment
        active = [r for r in records if r["state"] in standin.ACTIVE and r.get("reason") != "DependencyNeverSatisfied"]
        if not active:
            return all(r["state"] == "COMPLETED" for r in records)
        if deadline is not None and time.monotonic() > deadline:
            subprocess.run(["scancel", *[job for _, job in ids]], env=env, capture_output=True)
            raise SlurmRunError(f"the jobs were still running after {timeout:.0f} seconds; they were cancelled")
        time.sleep(0.1)


def standin_job(job, env) -> dict:
    """The stand-in's record of a job: its state, and what it used beside what it requested."""
    root = env.get("QWL_SLURM_STANDIN") or str(pathlib.Path(shutil.which("sbatch", path=env.get("PATH"))).parent.parent)
    with open(os.path.join(root, "jobs", str(job), "job.json"), encoding="utf-8") as fh:
        return json.load(fh)


def standin_state(job, env) -> str:
    return standin_job(job, env)["state"]


def _amount(seconds) -> str:
    return f"{seconds:.1f}s" if seconds < 120 else f"{seconds / 60:.0f}m"


def usage_line(usage) -> str:
    """What a job used beside what it requested, in a line."""
    asked = usage.get("requested") or {}
    wall = f"wall {_amount(usage['wall_seconds'])}" + (f" of {_amount(asked['seconds'])}" if asked.get("seconds") else "")
    cpus = asked.get("cpus") or 1
    cpu = f"cpu {_amount(usage['cpu_seconds'])} on {cpus} CPU{'' if cpus == 1 else 's'} requested"
    memory = f"memory {standin._size(usage['peak_memory_bytes'])}" + (
        f" of {standin._size(asked['memory_bytes'])} requested" if asked.get("memory_bytes") else " (none requested)")
    return f"{wall}, {cpu}, {memory}"


def report(result) -> str:
    """A few lines for a person: which scheduler ran the jobs, how each ended and, with the stand-in, what each
    used beside what it requested and what the stand-in did not test."""
    what = "QWL's Slurm stand-in (this machine has no Slurm)" if result["scheduler"] == "stand-in" else "Slurm"
    lines = [f"scheduler  {what}"]
    for job in result["jobs"]:
        usage = job.get("usage")
        lines.append(f"job {job['job']:<6} {job['task']:<16} {job['state']:<14}" + (usage_line(usage) if usage else ""))
        for key in ("over_memory", "over_cpus"):
            if usage and usage.get(key):
                lines.append(f"{'':<11}{key}: {usage[key]}")
    if result.get("not_tested"):
        memory = ("Memory requests and time limits are enforced." if result.get("memory_requests") != "reported only"
                  else "Time limits are enforced; memory requests are only reported (QWL_STANDIN_MEMORY=warn).")
        lines.append("not tested by the stand-in: " + "; ".join(result["not_tested"]) + f". {memory} Jobs that "
                     "complete here show that the job files work, not that a cluster will run them.")
    return "\n".join(lines)
