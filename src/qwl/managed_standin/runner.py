"""Runs one job of the QWL managed-workflow stand-in, as IBM's service runs a managed workflow's job.

Copied into the stand-in's directory as ``lib/qwl_managed_standin/runner.py``; the stand-in's
``qiskit_ibm_catalog`` starts it, in a session of its own, with the job's folder as its argument. Standard
library only. In order:

1. INITIALIZING: the workflow's files are copied into the job's working folder, and the Python it runs with
   is made ready (a virtual environment with IBM's versions of the packages it uses from IBM's image, made
   once and kept, or this Python);
2. RUNNING: its entrypoint runs there, with the variables IBM's environment sets and those of the workflow,
   and without IBM credentials unless the stand-in was set up with a QPU;
3. DONE, ERROR or CANCELED, with its log, its result, and what it used beside what its compute profile asks for.
"""

import hashlib
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import qwl_managed_standin as store  # noqa: E402

CREDENTIALS = ("QISKIT_IBM_TOKEN", "QISKIT_IBM_INSTANCE", "QISKIT_IBM_CHANNEL", "QISKIT_IBM_URL", "QISKIT_IBM_KEY")
PROXIES = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")
_STOP = []


def _stopped(folder):
    return bool(_STOP) or (folder / "cancel").exists()


def _log(folder, text):
    with open(folder / "log.txt", "a", encoding="utf-8") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")


def _python(folder, pins):
    """The interpreter the job runs with; -> (path, None) or (None, why not)."""
    settings = store.config()
    if settings.get("python") == "current":
        return sys.executable, None
    base = settings.get("image_python") or sys.executable
    key = hashlib.sha256(json.dumps([base, sorted(pins)]).encode()).hexdigest()[:16]
    env_dir = store.root() / "envs" / key
    python = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    env_dir.parent.mkdir(parents=True, exist_ok=True)
    with open(env_dir.parent / f"{key}.lock", "w") as lock:
        try:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        except ImportError:
            pass
        if (env_dir / "ready").exists():
            return str(python), None
        shutil.rmtree(env_dir, ignore_errors=True)
        _log(folder, f"[stand-in] making the job's Python: {base} with {', '.join(pins) or 'no packages'} "
                     f"(kept in {env_dir} for later jobs)")
        steps = [[base, "-m", "venv", str(env_dir)]]
        if pins:
            steps.append([str(python), "-m", "pip", "install", "--disable-pip-version-check", "--quiet", *pins])
        for step in steps:
            with open(folder / "log.txt", "a") as out:
                done = subprocess.run(step, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
            if done.returncode != 0:
                shutil.rmtree(env_dir, ignore_errors=True)
                return None, (f"the job's Python could not be made ({' '.join(step[:4])} ... ended with "
                              f"{done.returncode}); see the job's log")
        (env_dir / "ready").write_text(json.dumps({"python": base, "packages": pins}))
    return str(python), None


def _environment(folder, workflow, title):
    settings = store.config()
    qpus = [n for n in settings.get("qpu") or [] if n]
    env = dict(os.environ)
    env.update({k: str(v) for k, v in (workflow.get("env_vars") or {}).items()})
    env.update({
        "PYTHONPATH": str(store.root() / "job-lib"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "QWL_STANDIN_JOB": str(folder),
        "QISKIT_FUNCTIONS_WHEELHOUSE": str(store.workflow_dir(title) / "wheels"),
        "QWL_WHEEL_TARGET": str(folder / "site"),
        "QWL_STATE_DIR": str(folder / "state"),
        "QWL_RUN_ID": folder.name,
    })
    env.pop("QWL_MANAGED_STANDIN", None)
    if qpus:
        env["QWL_STANDIN_QPU"] = ",".join(qpus)
    else:
        # No credentials, no proxy, and a home of its own, so a saved account is not found either.
        env.pop("QWL_STANDIN_QPU", None)
        for name in CREDENTIALS + PROXIES:
            env.pop(name, None)
        home = folder / "home"
        home.mkdir(exist_ok=True)
        env["HOME"] = str(home)
    return env


def _size(n):
    return f"{n / (1 << 30):.2f} GB" if n >= 1 << 28 else f"{n / (1 << 20):.0f} MB"


def _usage(profile, cpu, wall, peak):
    """What the job used, beside what its compute profile asks for. Reported, not enforced."""
    report = {"cpu_seconds": round(cpu, 2), "wall_seconds": round(wall, 2), "peak_memory_bytes": peak,
              "average_cpus": round(cpu / wall, 2) if wall > 0 else None, "requested": profile, "notes": [],
              "enforced": False}
    sized = isinstance(profile, dict) and any(isinstance(profile.get(k), (int, float)) for k in ("cpu", "memory"))
    if not sized:           # nothing to set the figures beside: say them as they are
        report["notes"].append(f"used {cpu:.2f} CPU seconds in {wall:.2f} s"
                               + (f" ({report['average_cpus']} CPUs on average)" if report["average_cpus"] else "")
                               + f" and {_size(peak)} of memory at most")
    if not isinstance(profile, dict) or not profile:
        report["notes"].append("the workflow names no compute profile; IBM gives it its default")
    else:
        if isinstance(profile.get("cpu"), (int, float)) and report["average_cpus"] is not None:
            over = report["average_cpus"] > profile["cpu"]
            report["notes"].append(f"used {report['average_cpus']} CPUs on average, of the {profile['cpu']} asked for"
                                   + (": more than asked for" if over else ""))
        if isinstance(profile.get("memory"), (int, float)):
            over = peak > profile["memory"] * (1 << 30)
            report["notes"].append(f"used at most {_size(peak)} of memory, of the {profile['memory']} GB asked for"
                                   + (": more than asked for, which IBM's environment may not allow" if over else ""))
        if profile.get("gpu"):
            report["notes"].append(f"asks for GPU {profile['gpu']}: no GPU is given here")
        if profile.get("name"):
            report["notes"].append(f"names the profile {profile['name']!r}, whose size is known only at IBM")
    return report


def _wait(child, folder):
    """Wait for the job's process; -> (exit code, CPU seconds, peak memory in bytes)."""
    while True:
        try:
            pid, code, used = os.wait4(child.pid, os.WNOHANG)
        except ChildProcessError:
            return child.returncode or 0, 0.0, 0
        if pid:
            child.returncode = os.waitstatus_to_exitcode(code)
            peak = used.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
            return child.returncode, used.ru_utime + used.ru_stime, peak
        if _stopped(folder):
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except (OSError, ProcessLookupError):
                pass
        time.sleep(0.2)


def main(folder):
    folder = pathlib.Path(folder).resolve()
    job_id = folder.name
    signal.signal(signal.SIGTERM, lambda *_: _STOP.append(True))
    record = store.update_job(job_id, status="INITIALIZING", pid=os.getpid(), started=time.time())
    title = record.get("title")
    workflow = store.workflow(title) or {}

    def end(status, **fields):
        if status != "CANCELED" and _stopped(folder):
            status = "CANCELED"
        store.update_job(job_id, status=status, ended=time.time(), pid=None, **fields)
        return 0

    if _stopped(folder):
        return end("CANCELED")
    work = folder / "work"
    shutil.copytree(store.workflow_dir(title) / "files", work, ignore=shutil.ignore_patterns("__pycache__"))
    python, why = _python(folder, workflow.get("image_pins") or [])
    if python is None:
        _log(folder, f"[stand-in] {why}")
        return end("ERROR", error=why)
    if _stopped(folder):
        return end("CANCELED")
    entrypoint = work / workflow.get("entrypoint", "entrypoint.py")
    env = _environment(folder, workflow, title)
    store.update_job(job_id, status="RUNNING", python=python)
    start = time.time()
    with open(folder / "log.txt", "a") as out:
        child = subprocess.Popen([python, str(entrypoint)], cwd=work, env=env, stdout=out, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, start_new_session=True)
        code, cpu, peak = _wait(child, folder)
    report = _usage(workflow.get("profile"), cpu, time.time() - start, peak)
    report["not_tested"] = store.config().get("not_tested") or []
    store.atomic(folder / "usage.json", json.dumps(report, indent=2))
    _log(folder, "[stand-in] " + "; ".join(report["notes"]) + " (reported, not enforced)")
    if report["not_tested"]:
        _log(folder, "[stand-in] a job that ends here has not shown: " + "; ".join(report["not_tested"]))
    if code != 0:
        tail = (folder / "log.txt").read_text(errors="replace")[-1500:]
        return end("ERROR", exit_code=code, error=f"the entrypoint ended with exit code {code}:\n{tail}")
    if not (folder / "result.json").exists():
        return end("DONE", exit_code=0, note="the entrypoint saved no result")
    return end("DONE", exit_code=0)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
