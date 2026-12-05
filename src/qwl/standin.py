"""A stand-in for Slurm with the QRMI plugin, on one machine.

``qwl slurm-standin DIR`` writes ``sbatch``, ``srun``, ``squeue``, ``sacct`` and ``scancel`` into
``DIR/bin``. With that directory first on ``PATH``, the files ``qwl compile`` writes for a Slurm
cluster (``job.sbatch``, ``submit.sh``) run here unchanged; on a real cluster the same files meet
the real commands. Nothing in a workload, a profile or a generated file says which one it is.

What it does, as Slurm and the SPANK plugin for QRMI do:

* reads ``#SBATCH`` lines and command-line options, gives the job a number, runs the script in the
  submit directory with the ``SLURM_*`` variables set, and writes its output file;
* holds a job until the jobs named by ``--dependency=afterok:...`` have succeeded;
* enforces ``--time``;
* for ``--qpu=NAMES``, sets the variables QRMI reads, from a ``qrmi_config.json`` in the format the
  plugin uses. QRMI itself is not replaced: the job talks to the real library.

* measures what each job used (the peak memory of its processes, CPU time and wall time), records it
  beside what the job requested, and ends a job that goes over its memory request as Slurm would
  (``OUT_OF_MEMORY``; set ``QWL_STANDIN_MEMORY=warn`` to only report it);
* runs jobs whose dependencies are met at the same time, as long as the CPUs they request fit this
  machine (``QWL_STANDIN_CPUS`` sets how many that is; 1 runs one job at a time).

What it does not do is listed in ``NOT_TESTED``, and every run summary says so: a job that
completes here has shown that the generated files work, not that a cluster will run it.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time

from . import __version__

NAME = "qwl slurm stand-in"
ACTIVE = ("PENDING", "RUNNING")
SHORT = {"PENDING": "PD", "RUNNING": "R", "COMPLETED": "CD", "FAILED": "F", "TIMEOUT": "TO", "CANCELLED": "CA",
         "OUT_OF_MEMORY": "OOM"}
# What a job that completes here has not shown. Said in every run summary.
NOT_TESTED = ("queueing and scheduling (partitions, accounts, QOS)", "CPU and GPU limits", "nodes and MPI across them",
              "the cluster's own software and file systems",
              "acquiring the QPU through the scheduler (each quantum job is submitted on its own)")
PROGRAMS = ("sbatch", "srun", "squeue", "sacct", "scancel")

# Options that take a value, so that "--name value" and "-x value" are read correctly. Anything else
# written as "--name=value" is accepted and recorded; a bare unknown "--name" is taken as a flag.
SBATCH_VALUES = {"job-name", "output", "error", "chdir", "dependency", "qpu", "time", "partition", "account",
                 "qos", "nodes", "ntasks", "cpus-per-task", "mem", "mem-per-cpu", "gres", "gpus", "export",
                 "constraint", "mail-type", "mail-user", "nodelist", "exclude", "reservation", "comment",
                 "ntasks-per-node", "input", "kill-on-bad-exit", "mpi", "cpu-bind", "distribution"}
SBATCH_SHORT = {"J": "job-name", "o": "output", "e": "error", "D": "chdir", "d": "dependency", "t": "time",
                "p": "partition", "A": "account", "q": "qos", "N": "nodes", "n": "ntasks", "c": "cpus-per-task",
                "C": "constraint", "w": "nodelist", "x": "exclude", "i": "input", "W": "wait", "Q": "quiet",
                "H": "hold", "K": "kill-on-bad-exit", "h": "noheader", "j": "jobs", "u": "user", "P": "parsable2",
                "X": "allocations"}
SHORT_FLAGS = {"W", "Q", "H", "K", "h", "P", "X"}
NOT_OFFERED = {"array": "job arrays", "wrap": "--wrap", "hold": "held jobs", "begin": "deferred start",
               "het-group": "heterogeneous jobs"}

HELP = f"""Usage: sbatch [OPTIONS...] script [args...]

This is the {NAME} ({__version__}), not Slurm. It runs batch scripts on this machine.

Read and acted on:
  -J, --job-name=name         name of job
  -o, --output=file           file for the job's output (%j job id, %x job name)
  -e, --error=file            file for the job's error output
  -D, --chdir=directory       working directory of the job
  -d, --dependency=type:jobid[:jobid...]   afterok or afterany
  -t, --time=time             time limit; the job is ended when it is reached
  -W, --wait                  wait for the job and exit with its exit code (also SBATCH_WAIT=1)
      --parsable              print the job id only
      --qpu=names             Comma separated list of QPU resources to use.

      --mem=size              memory for the job (M by default; K, M, G, T); a job that uses more is ended
                              with state OUT_OF_MEMORY (QWL_STANDIN_MEMORY=warn: only reported)
  -c, --cpus-per-task, -n, --ntasks   how many CPUs the job occupies: jobs run side by side while the
                              CPUs they ask for fit this machine (QWL_STANDIN_CPUS)

Read, recorded and not enforced: partition, account, qos, nodes, gres and any other option written
as --name=value. What each job used (memory, CPU time, wall time) is recorded beside its requests.
"""


class StandinError(Exception):
    pass


# ------------------------------------------------------------------ the place
def root() -> str:
    path = os.environ.get("QWL_SLURM_STANDIN")
    if not path:
        raise StandinError("QWL_SLURM_STANDIN is not set; run the commands 'qwl slurm-standin DIR' wrote")
    return path


def _job_dir(jid) -> str:
    return os.path.join(root(), "jobs", str(jid))


def _atomic(path, text):
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def read(jid) -> dict:
    with open(os.path.join(_job_dir(jid), "job.json"), encoding="utf-8") as fh:
        return json.load(fh)


def update(jid, **fields) -> dict:
    """Change a job's record. The runner and scancel may both write, so the change is made under a lock."""
    import fcntl

    with open(os.path.join(_job_dir(jid), "lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        job = read(jid)
        if job["state"] == "CANCELLED" and fields.get("state") not in (None, "CANCELLED"):
            fields.pop("state")                    # a cancelled job stays cancelled
            fields.pop("reason", None)
        job.update(fields)
        _atomic(os.path.join(_job_dir(jid), "job.json"), json.dumps(job, indent=2) + "\n")
    return job


def jobs() -> list:
    base = os.path.join(root(), "jobs")
    ids = sorted(int(n) for n in os.listdir(base) if n.isdigit()) if os.path.isdir(base) else []
    out = []
    for jid in ids:
        try:
            out.append(read(jid))
        except (OSError, ValueError):               # being created right now
            pass
    return out


def _new_job() -> int:
    base = os.path.join(root(), "jobs")
    os.makedirs(base, exist_ok=True)
    jid = max([int(n) for n in os.listdir(base) if n.isdigit()] + [0]) + 1
    while True:
        try:
            os.mkdir(os.path.join(base, str(jid)))  # atomic: two submissions never share a number
            return jid
        except FileExistsError:
            jid += 1


# -------------------------------------------------------------------- options
def parse(tokens, positional=True, flags=()):
    """Slurm-style options -> (options, the rest). Options end at the first word that is not one.

    ``flags`` are short options that take no value in the program being stood in for (``-n`` is a
    count for sbatch and "no header" for sacct).
    """
    opts, i = {}, 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            i += 1
            break
        if tok.startswith("--"):
            name, eq, value = tok[2:].partition("=")
            if eq:
                opts[name] = value
            elif name in SBATCH_VALUES and i + 1 < len(tokens):
                i += 1
                opts[name] = tokens[i]
            else:
                opts[name] = True
        elif tok.startswith("-") and len(tok) > 1:
            letter, attached = tok[1], tok[2:]
            name = "noheader" if letter in flags else SBATCH_SHORT.get(letter)
            if name is None:
                raise StandinError(f"invalid option -- '{letter}'")
            if letter in SHORT_FLAGS or letter in flags:
                opts[name] = True
            elif attached:
                opts[name] = attached
            elif i + 1 < len(tokens):
                i += 1
                opts[name] = tokens[i]
            else:
                raise StandinError(f"option requires an argument -- '{letter}'")
        else:
            if not positional:
                raise StandinError(f"unexpected word '{tok}' among the options")
            break
        i += 1
    return opts, tokens[i:]


def directives(script_text) -> dict:
    """The ``#SBATCH`` lines at the top of a script; they end at the first command."""
    opts = {}
    for line in script_text.splitlines()[1:]:
        stripped = line.strip()
        if stripped.startswith("#SBATCH"):
            found, _ = parse(shlex.split(stripped[len("#SBATCH"):], comments=True), positional=False)
            opts.update(found)
        elif stripped and not stripped.startswith("#"):
            break
    return opts


def seconds(text) -> int:
    """A Slurm time limit: minutes, minutes:seconds, hours:minutes:seconds, or days-hours[:minutes[:seconds]]."""
    days, _, clock = text.rpartition("-")
    try:
        parts = [int(p) for p in clock.split(":")]
        if days:
            h, m, s = (parts + [0, 0])[:3]
            return int(days) * 86400 + h * 3600 + m * 60 + s
        if len(parts) == 1:
            return parts[0] * 60
        if len(parts) == 2:
            return parts[0] * 60 + parts[1]
        if len(parts) == 3:
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
    except ValueError:
        pass
    raise StandinError(f"Invalid --time specification: '{text}'")


def _dependency(text) -> list:
    out = []
    for term in re.split(r"[,?]", text):
        kind, _, ids = term.partition(":")
        if kind not in ("afterok", "afterany"):
            raise StandinError(f"the {NAME} holds jobs with afterok and afterany; '{kind}' is not offered")
        try:
            wanted = [int(x) for x in ids.split(":") if x]
        except ValueError:
            raise StandinError("Batch job submission failed: Job dependency problem") from None
        for jid in wanted:
            if not os.path.exists(os.path.join(_job_dir(jid), "job.json")):
                raise StandinError("Batch job submission failed: Job dependency problem")
        out.append({"type": kind, "jobs": wanted})
    return out


def memory_bytes(text) -> int:
    """A Slurm memory size: megabytes unless it ends in K, M, G or T."""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([KMGT]?)B?\s*", str(text), re.I)
    if not m:
        raise StandinError(f"Invalid --mem specification: '{text}'")
    return int(float(m.group(1)) * {"K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}[(m.group(2) or "M").upper()])


def requested(opts) -> dict:
    """What a job asks for that the stand-in acts on or compares with what it used."""
    cpus = int(opts.get("cpus-per-task") or 1) * int(opts.get("ntasks") or 1)
    memory = None
    if opts.get("mem"):
        memory = memory_bytes(opts["mem"])
    elif opts.get("mem-per-cpu"):
        memory = memory_bytes(opts["mem-per-cpu"]) * cpus
    return {"cpus": cpus, "memory_bytes": memory}


def _tree_memory(leader) -> int:
    """Resident memory, in bytes, of every process of the job (the processes of its session). 0 where the
    system does not say (no /proc); the largest process is then read once the job has ended."""
    total, page = 0, os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
    try:
        pids = [n for n in os.listdir("/proc") if n.isdigit()]
    except OSError:
        return 0
    for pid in pids:
        try:
            with open(f"/proc/{pid}/stat") as fh:
                fields = fh.read().rsplit(")", 1)[1].split()
            if int(fields[3]) != leader:            # the session: every process the job started is in it
                continue
            with open(f"/proc/{pid}/statm") as fh:
                total += int(fh.read().split()[1]) * page
        except (OSError, ValueError, IndexError):
            continue                                # it ended while we were looking
    return total


def _children_usage() -> tuple:
    """(CPU seconds, largest resident memory in bytes) of the processes this one has started and seen end."""
    try:
        import resource

        used = resource.getrusage(resource.RUSAGE_CHILDREN)
        return used.ru_utime + used.ru_stime, used.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    except Exception:
        return 0.0, 0


def _size(n) -> str:
    return f"{n / (1 << 30):.1f} GB" if n >= 1 << 30 else f"{n / (1 << 20):.0f} MB"


def _slot(jid, cpus):
    """Wait until the CPUs this job asks for are free on this machine, then mark it running. Jobs whose
    dependencies are met run side by side, as on a cluster, and not more of them than the machine has CPUs for."""
    import fcntl

    limit = int(os.environ.get("QWL_STANDIN_CPUS") or os.cpu_count() or 1)
    waiting = False
    while True:
        with open(os.path.join(root(), "slots.lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if read(jid)["state"] == "CANCELLED":
                return False
            busy = sum(job.get("cpus", 1) for job in jobs() if job["state"] == "RUNNING" and job["id"] != jid)
            if busy == 0 or busy + cpus <= limit:
                update(jid, state="RUNNING", reason="None", started=time.time(), cpus=cpus)
                return True
        if not waiting:
            waiting = True
            update(jid, reason="Resources")
        time.sleep(0.1)


def _pattern(text, job) -> str:
    table = {"j": str(job["id"]), "x": job["name"], "u": job["user"], "N": job["host"], "%": "%"}
    return re.sub(r"%([jxuN%])", lambda m: table[m.group(1)], text)


# ------------------------------------------------------- what the plugin does
def qpu_environment(names, environ) -> tuple:
    """The variables QRMI reads for a job that asked for ``--qpu=names``; -> (variables, granted, ignored).

    This is the part of the SPANK plugin for QRMI a job can see. The file has the plugin's format:
    ``{"resources": [{"name": ..., "type": ..., "environment": {...}}]}``. One addition: ``${NAME}``
    in a value is filled from the submitting environment, so a key can stay out of the file.
    """
    path = os.environ.get("QWL_STANDIN_QRMI_CONFIG") or os.path.join(root(), "qrmi_config.json")
    defined = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            try:
                defined = {r["name"]: r for r in json.load(fh).get("resources", [])}
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                raise StandinError(f"{path} is not a QRMI configuration: {e}") from None
    env, granted, ignored = {}, [], []
    for name in names:
        res = defined.get(name)
        if res is None:                              # as the plugin does: a resource it was not told about is dropped
            ignored.append(name)
            continue
        for key, value in (res.get("environment") or {}).items():
            def fill(m):
                if not environ.get(m.group(1)):
                    raise StandinError(f"{path}: resource {name} needs the variable {m.group(1)}, which is not set")
                return environ[m.group(1)]

            env[f"{name}_{key}"] = re.sub(r"\$\{(\w+)\}", fill, str(value))
        granted.append((name, res.get("type", "")))
    if granted:
        resources, types = ",".join(n for n, _ in granted), ",".join(t for _, t in granted)
        env.update({"QRMI_JOB_QPU_RESOURCES": resources, "QRMI_JOB_QPU_TYPES": types,
                    "SLURM_JOB_QPU_RESOURCES": resources, "SLURM_JOB_QPU_TYPES": types})
    return env, [n for n, _ in granted], ignored


# --------------------------------------------------------------------- sbatch
def sbatch(argv) -> int:
    opts, rest = parse(argv)
    if opts.get("help"):
        print(HELP, end="")
        return 0
    if opts.get("version"):
        print(f"{NAME} {__version__}")
        return 0
    if not rest:
        raise StandinError(f"the {NAME} needs a script file (a script on standard input is not offered)")
    script, args = rest[0], rest[1:]
    try:
        with open(script, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as e:
        raise StandinError(f"Unable to open file {script}: {e.strerror}") from None
    if not text.startswith("#!"):
        raise StandinError("This does not look like a batch script.  The first\n"
                           "line must start with #! followed by the path to an interpreter.\n"
                           "For instance: #!/bin/sh")
    opts = {**directives(text), **opts}
    for name, what in NOT_OFFERED.items():
        if name in opts:
            raise StandinError(f"the {NAME} does not offer {what}")
    limit = seconds(str(opts["time"])) if "time" in opts else None
    asks = requested(opts)                           # read now, so that a size that cannot be read stops the submission
    dependency = _dependency(str(opts["dependency"])) if opts.get("dependency") else []
    wait = bool(opts.pop("wait", False)) or os.environ.get("SBATCH_WAIT", "") not in ("", "0")
    parsable = bool(opts.pop("parsable", False))

    jid = _new_job()
    submit_dir = os.getcwd()
    copy = os.path.join(_job_dir(jid), "script")
    shutil.copyfile(script, copy)                    # as Slurm does: later edits to the file do not change this job
    os.chmod(copy, 0o700)
    job = {"id": jid, "name": str(opts.get("job-name") or os.path.basename(script)), "state": "PENDING",
           "reason": "Dependency" if dependency else "None", "user": os.environ.get("USER") or str(os.getuid()),
           "host": socket.gethostname(), "script": os.path.abspath(script), "args": args,
           "submit_dir": submit_dir, "workdir": os.path.abspath(str(opts.get("chdir") or submit_dir)),
           "options": {k: v for k, v in opts.items()}, "dependency": dependency, "time_limit": limit,
           "cpus": asks["cpus"], "memory_limit": asks["memory_bytes"],
           "qpu": [n.strip() for n in str(opts["qpu"]).split(",") if n.strip()] if opts.get("qpu") else [],
           "submitted": time.time(), "started": None, "ended": None, "exit_code": None, "pid": None}
    job["output"] = os.path.join(job["workdir"], _pattern(str(opts.get("output") or "slurm-%j.out"), job))
    job["error"] = os.path.join(job["workdir"], _pattern(str(opts["error"]), job)) if opts.get("error") else None
    _atomic(os.path.join(_job_dir(jid), "job.json"), json.dumps(job, indent=2) + "\n")
    print(jid if parsable else f"Submitted batch job {jid}", flush=True)

    if wait:
        return run_job(jid)
    with open(os.path.join(_job_dir(jid), "runner.log"), "ab") as log:
        subprocess.Popen([sys.executable, "-m", "qwl.standin", "_run", str(jid)], stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, start_new_session=True, cwd=submit_dir)
    return 0


def run_job(jid) -> int:
    """Hold the job for its dependencies, run it, record how it ended; -> its exit code."""
    job = read(jid)
    for dep in job["dependency"]:
        while True:
            if read(jid)["state"] == "CANCELLED":
                return 1
            before = [read(d) for d in dep["jobs"]]
            states = [d["state"] for d in before]
            # A job that will never start (one it depends on failed) is not worth waiting for.
            never = [d["state"] == "PENDING" and d.get("reason") == "DependencyNeverSatisfied" for d in before]
            if not any(s in ACTIVE and not n for s, n in zip(states, never)):
                break
            time.sleep(0.2)
        if any(never) or (dep["type"] == "afterok" and any(s != "COMPLETED" for s in states)):
            update(jid, reason="DependencyNeverSatisfied")     # Slurm leaves such a job pending; it never runs
            print(f"job {jid}: not started, a job it depends on did not succeed", file=sys.stderr)
            return 1

    env = dict(os.environ)
    env.update({"SLURM_JOB_ID": str(jid), "SLURM_JOBID": str(jid), "SLURM_JOB_NAME": job["name"],
                "SLURM_SUBMIT_DIR": job["submit_dir"], "SLURM_SUBMIT_HOST": job["host"],
                "SLURM_JOB_NODELIST": job["host"], "SLURM_NODELIST": job["host"],
                "SLURM_JOB_NUM_NODES": str(job["options"].get("nodes", 1)), "SLURM_CLUSTER_NAME": "qwl-standin",
                "SLURM_JOB_USER": job["user"]})
    for option, variable in (("ntasks", "SLURM_NTASKS"), ("cpus-per-task", "SLURM_CPUS_PER_TASK"),
                             ("partition", "SLURM_JOB_PARTITION"), ("account", "SLURM_JOB_ACCOUNT"),
                             ("qos", "SLURM_JOB_QOS")):
        if option in job["options"]:
            env[variable] = str(job["options"][option])
    os.makedirs(os.path.dirname(job["output"]), exist_ok=True)
    with open(job["output"], "wb") as out:
        err = open(job["error"], "wb") if job["error"] else out
        try:
            granted, ignored = [], []
            if job["qpu"]:
                try:
                    qpu_env, granted, ignored = qpu_environment(job["qpu"], os.environ)
                except StandinError as e:
                    err.write(f"error: {e}\n".encode())
                    update(jid, state="FAILED", reason="QpuConfiguration", exit_code=1, ended=time.time())
                    return 1
                env.update(qpu_env)
            if not _slot(jid, job.get("cpus", 1)):
                return 1
            cpu_before, _ = _children_usage()
            began = time.monotonic()
            try:
                proc = subprocess.Popen([os.path.join(_job_dir(jid), "script")] + job["args"], cwd=job["workdir"],
                                        env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                        start_new_session=True)
            except OSError as e:
                err.write(f"slurmstepd: error: execve(): {job['script']}: {e.strerror}\n".encode())
                update(jid, state="FAILED", reason="None", exit_code=127, ended=time.time())
                return 127
            if update(jid, pid=proc.pid, qpu_resources=granted, qpu_ignored=ignored)["state"] == "CANCELLED":
                _kill(proc.pid)                     # cancelled in the moment it was being started
            memory_limit, enforce = job.get("memory_limit"), os.environ.get("QWL_STANDIN_MEMORY", "enforce") != "warn"
            deadline = began + job["time_limit"] if job["time_limit"] else None
            peak, state = 0, None
            while proc.poll() is None:              # watch the job: its memory, and its time limit
                peak = max(peak, _tree_memory(proc.pid))
                if memory_limit and enforce and peak > memory_limit:
                    _kill(proc.pid, lambda: proc.poll() is not None)
                    state = "OUT_OF_MEMORY"
                    err.write((f"slurmstepd: error: Detected 1 oom_kill event in StepId={jid}.batch. Some of the step "
                               f"tasks have been OOM Killed.\n{NAME}: job {jid} used {_size(peak)} and asked for "
                               f"{_size(memory_limit)}\n").encode())
                    break
                if deadline and time.monotonic() > deadline:
                    _kill(proc.pid, lambda: proc.poll() is not None)
                    state = "TIMEOUT"
                    err.write(f"slurmstepd: error: *** JOB {jid} ON {job['host']} CANCELLED DUE TO TIME LIMIT ***\n"
                              .encode())
                    break
                time.sleep(0.05)
            code = proc.wait()
            wall = time.monotonic() - began
            cpu_after, largest = _children_usage()
            peak = max(peak, largest if peak == 0 else 0)   # a job too short to be watched: its largest process
            over = bool(memory_limit) and peak > memory_limit
            if state is None:
                state = "COMPLETED" if code == 0 else "FAILED"
                if over and enforce and state == "COMPLETED":       # it was over before we could look
                    state = "OUT_OF_MEMORY"
                    err.write(f"{NAME}: job {jid} used {_size(peak)} and asked for {_size(memory_limit)}\n".encode())
            usage = {"wall_seconds": round(wall, 2), "cpu_seconds": round(max(0.0, cpu_after - cpu_before), 2),
                     "peak_memory_bytes": peak,
                     "requested": {"memory_bytes": memory_limit, "cpus": job.get("cpus", 1), "seconds": job["time_limit"]}}
            if over:
                usage["over_memory"] = (f"peak {_size(peak)} of {_size(memory_limit)} requested: a real cluster would "
                                        "kill this job")
            if wall > 1 and usage["cpu_seconds"] / wall > job.get("cpus", 1) * 1.25:
                usage["over_cpus"] = (f"used {usage['cpu_seconds'] / wall:.1f} CPUs of {job.get('cpus', 1)} requested: "
                                      "a real cluster would hold it to what it requested")
        finally:
            if err is not out:
                err.close()
    reason = {"TIMEOUT": "TimeLimit", "OUT_OF_MEMORY": "OutOfMemory"}.get(state, "None")
    final = update(jid, state=state, reason=reason, exit_code=code, ended=time.time(), pid=None, usage=usage)
    return 0 if final["state"] == "COMPLETED" else (code if code > 0 else 1)


def _kill(pid, ended=None):
    """End a job's processes: ask, then insist. ``ended`` says whether the job's own process is gone already."""
    try:
        os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    for _ in range(20):
        time.sleep(0.1)
        if ended is not None and ended():
            break
        try:
            os.killpg(pid, 0)
        except (ProcessLookupError, PermissionError):
            return
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


# ----------------------------------------------------------------------- srun
def srun(argv) -> int:
    opts, command = parse(argv)
    if opts.get("help") or opts.get("version"):
        print(f"{NAME} {__version__}: srun starts the program here, once, or through the launcher named by "
              "QWL_STANDIN_MPIRUN")
        return 0
    if not command:
        raise StandinError("No command given to run")
    tasks = int(opts.get("ntasks") or os.environ.get("SLURM_NTASKS") or 1)
    launcher = shlex.split(os.environ.get("QWL_STANDIN_MPIRUN", ""))
    if launcher:
        command = launcher + ["-n", str(tasks)] + command
    elif tasks > 1:
        print(f"srun ({NAME}): starting 1 process in place of {tasks} tasks; set QWL_STANDIN_MPIRUN to an MPI "
              "launcher to start them all", file=sys.stderr)
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        os.execvp(command[0], command)
    except OSError as e:
        raise StandinError(f"execve(): {command[0]}: {e.strerror}") from None


# ------------------------------------------------------- looking and stopping
def _elapsed(job) -> str:
    if not job["started"]:
        return "0:00"
    sec = int((job["ended"] or time.time()) - job["started"])
    h, rem = divmod(sec, 3600)
    return (f"{h}:" if h else "") + (f"{rem // 60:02d}" if h else f"{rem // 60}") + f":{rem % 60:02d}"


def _selected(opts) -> list:
    wanted = {int(x) for x in str(opts["jobs"]).split(",")} if opts.get("jobs") else None
    return [j for j in jobs() if wanted is None or j["id"] in wanted]


def squeue(argv) -> int:
    opts, _ = parse(argv)
    if not opts.get("noheader"):
        print(f"{'JOBID':>7} {'PARTITION':<9} {'NAME':<24} {'USER':<8} {'ST':<2} {'TIME':>8}  NODELIST(REASON)")
    for job in _selected(opts):
        if job["state"] in ACTIVE:
            where = job["host"] if job["state"] == "RUNNING" else f"({job['reason']})"
            print(f"{job['id']:>7} {str(job['options'].get('partition', '')):<9} {job['name'][:24]:<24} "
                  f"{job['user'][:8]:<8} {SHORT[job['state']]:<2} {_elapsed(job):>8}  {where}")
    return 0


def sacct(argv) -> int:
    opts, _ = parse(argv, flags=("n",))
    rows = [("JobID", "JobName", "State", "ExitCode")] if not opts.get("noheader") else []
    for job in _selected(opts):
        code = job["exit_code"]
        exit_code = "0:0" if code in (None, 0) else (f"0:{-code}" if code < 0 else f"{code}:0")
        if job["state"] == "OUT_OF_MEMORY":
            exit_code = "0:125"                      # as Slurm reports a job its memory limit ended
        rows.append((str(job["id"]), job["name"], job["state"], exit_code))
    for row in rows:
        print("|".join(row) if opts.get("parsable2") else f"{row[0]:<8} {row[1][:24]:<24} {row[2]:<13} {row[3]}")
    return 0


def scancel(argv) -> int:
    _, ids = parse(argv)
    status = 0
    for text in ids:
        try:
            job = read(int(text))
        except (OSError, ValueError):
            print(f"scancel: error: Kill job error on job id {text}: Invalid job id specified", file=sys.stderr)
            status = 1
            continue
        if job["state"] in ACTIVE:
            job = update(job["id"], state="CANCELLED", reason="None", ended=time.time())
            if job.get("pid"):
                _kill(job["pid"])
    return status


# --------------------------------------------------------------------- set-up
def install(directory, qpus=()) -> dict:
    """Write the commands, and a QRMI configuration for the named IBM backends; -> what was written."""
    directory = os.path.abspath(directory)
    bindir = os.path.join(directory, "bin")
    os.makedirs(bindir, exist_ok=True)
    os.makedirs(os.path.join(directory, "jobs"), exist_ok=True)
    for program in PROGRAMS:
        path = os.path.join(bindir, program)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n"
                     f"# {program}: the {NAME}, written by 'qwl slurm-standin'. This is not Slurm.\n"
                     f"QWL_SLURM_STANDIN={shlex.quote(directory)} exec {shlex.quote(sys.executable)} "
                     f"-m qwl.standin {program} \"$@\"\n")
        os.chmod(path, 0o755)
    config = os.path.join(directory, "qrmi_config.json")
    added = []
    if qpus:
        doc = {"resources": []}
        if os.path.exists(config):
            with open(config, encoding="utf-8") as fh:
                doc = json.load(fh)
        have = {r.get("name") for r in doc.setdefault("resources", [])}
        for name in qpus:
            if name not in have:
                doc["resources"].append({
                    "name": name, "type": "ibm-quantum-compute-service",
                    "environment": {"QRMI_IBM_QCS_ENDPOINT": "https://quantum.cloud.ibm.com/api/v1",
                                    "QRMI_IBM_QCS_IAM_ENDPOINT": "https://iam.cloud.ibm.com",
                                    "QRMI_IBM_QCS_IAM_APIKEY": "${QISKIT_IBM_TOKEN}",
                                    "QRMI_IBM_QCS_SERVICE_CRN": "${QISKIT_IBM_INSTANCE}"}})
                added.append(name)
        _atomic(config, json.dumps(doc, indent=2) + "\n")
        os.chmod(config, 0o600)
    return {"directory": directory, "bin": bindir, "config": config if os.path.exists(config) else None,
            "qpus_added": added}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    program = argv.pop(0) if argv else ""
    try:
        if program == "_run":
            return run_job(int(argv[0]))
        if program in PROGRAMS:
            return globals()[program](argv)
        raise StandinError(f"unknown program '{program}'; this module stands in for {', '.join(PROGRAMS)}")
    except StandinError as e:
        print(f"{program or 'qwl.standin'}: error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
