"""Deployment artifacts around the generated script: Slurm jobs, managed-workflow bundle, plan."""

from __future__ import annotations

import os
import shutil

import inspect

from . import __version__, hosts, wheels
from .codegen import generate
from .validate import QUANTUM, Analysis, seconds


def requirements(a: Analysis) -> str:
    """requirements.txt. For a managed workflow: the packages it runs with at IBM, in the versions it gets there
    (from IBM's image, or uploaded as a wheel), and what deploy.py needs here."""
    packages = dict(sorted(a.packages.items()))
    if a.runtime != "managed_workflow":
        return "".join(f"{k}{v}\n" for k, v in packages.items())
    found = wheels.resolve(a)
    lines = ["# What this managed workflow runs with in IBM's managed environment, and what deploy.py needs here.\n"]
    lines += [f"{name}=={version}  # in IBM's image\n" for name, version in found["image"].items()]
    lines += [f"{w['name']}=={w['version']}  # uploaded as a wheel ({w['source']})\n" for w in found["wheels"]]
    if not any(wheels.normalize(w["name"]) == "qiskit-ibm-catalog" for w in found["wheels"]):
        lines.append("qiskit-ibm-catalog>=0.22  # deploy.py uploads and runs the workflow with it\n")
    return "".join(lines)


PREFLIGHT = "qwl-preflight.sbatch"      # no task can have this name: task names have no '-'


def _hms(sec):
    d, rem = divmod(int(sec), 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    return (f"{d}-" if d else "") + f"{h:02d}:{m:02d}:{s:02d}"


def _members(a, name):
    return [a.tasks[m] for m in a.tasks if a.top(m) == name]


def _is_quantum(a, name):
    return any(t["type"] in QUANTUM for t in _members(a, name))


def _directives(job_name, rt, res, qpu):
    L = [f"#SBATCH --job-name={job_name}", f"#SBATCH --output={job_name}-%j.out"]
    for key in ("partition", "account", "qos"):
        if rt.get(key):
            L.append(f"#SBATCH --{key}={rt[key]}")
    if res.get("nodes"):
        L.append(f"#SBATCH --nodes={res['nodes']}")
    L.append(f"#SBATCH --ntasks={res.get('mpi_tasks', 1)}")
    L.append(f"#SBATCH --cpus-per-task={res.get('cpus', 1)}")
    if res.get("memory"):
        L.append(f"#SBATCH --mem={res['memory'].replace(' ', '')}")
    if res.get("gpus"):
        L.append(f"#SBATCH --gres=gpu:{res['gpus']}")
    if res.get("walltime"):
        L.append(f"#SBATCH --time={_hms(seconds(res['walltime']))}")
    if qpu:
        L.append(f"#SBATCH --qpu={','.join(qpu)}")
    for raw in rt.get("sbatch") or []:
        L.append(f"#SBATCH {raw}")
    return L


def _prelude(rt, a):
    L = ["", "set -euo pipefail"]
    for m in rt.get("modules") or []:
        L.append(f"module load {m}")
    if rt.get("venv"):
        L.append(f"source {rt['venv']}/bin/activate")
    L += list(rt.get("setup") or [])
    L.append('cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")}"')
    return L


def _mem_gb(text):
    n = int(text.strip()[:-1])
    return n if text.strip().endswith("G") else n / 1024


def _combined(a, rt):
    """Tight coupling: one allocation big enough for every task (max of each, summed walltime)."""
    res = dict(rt.get("resources") or {})
    wall, any_wall = 0, False
    for t in a.tasks.values():
        r = t.get("resources") or {}
        for key in ("cpus", "gpus", "nodes", "mpi_tasks"):
            if key in r and key not in (rt.get("resources") or {}):
                res[key] = max(res.get(key, 0), r[key])
        if "memory" in r and "memory" not in (rt.get("resources") or {}):
            if "memory" not in res or _mem_gb(r["memory"]) > _mem_gb(res["memory"]):
                res["memory"] = r["memory"]
        if "walltime" in r:
            wall, any_wall = wall + seconds(r["walltime"]), True
    if any_wall and "walltime" not in (rt.get("resources") or {}):
        res["walltime"] = wall
    return res


def slurm(a: Analysis) -> dict:
    """-> {filename: text} for the Slurm runtime."""
    doc, rt = a.doc, a.doc["runtime"]
    name = doc["name"]
    qpu = list(rt.get("qpu") or ([doc["target"].get("backend")] if a.access == "qrmi" else []))
    files = {}
    if rt.get("coupling", "tight") == "tight":
        has_q = any(_is_quantum(a, n) for n in a.order)
        L = ["#!/bin/bash"] + _directives(name, rt, _combined(a, rt), qpu if (has_q and a.access == "qrmi") else [])
        L += _prelude(rt, a) + ["", "python workload.py \"$@\"", ""]
        files["job.sbatch"] = "\n".join(L)
        return files
    root = rt.get("state_dir", os.path.join(".qwl", name))
    submit = ["#!/bin/bash",
              f"# Submit '{name}' as one Slurm job per task, chained by dependencies.",
              "set -euo pipefail", 'cd "$(dirname "$0")"', "",
              "# Every submission is a run of its own. Its jobs read and write one directory, and the runs before it",
              "# are kept. To choose the directory yourself, set QWL_STATE_DIR before calling this script.",
              'if [ -z "${QWL_STATE_DIR:-}" ]; then',
              f'  export QWL_STATE_DIR="{root}/runs/{name}-$(date +%Y%m%d-%H%M%S)-$$"',
              '  mkdir -p "$QWL_STATE_DIR"',
              f'  ln -sfn "runs/$(basename "$QWL_STATE_DIR")" "{root}/latest"',
              "fi",
              'echo "run directory: $QWL_STATE_DIR"', "",
              "# First a small job that checks, in the jobs' own environment, that the classical side can run:",
              "# packages, functions and programs. Every task's job waits for it, so a typo stops the run here",
              "# and not after the quantum job.",
              f"jid__preflight=$(sbatch --parsable {PREFLIGHT})",
              'echo "preflight: job ${jid__preflight}"']
    L = ["#!/bin/bash"] + _directives(f"{name}-preflight", rt, {"walltime": 600}, [])
    L += _prelude(rt, a) + ["", "python workload.py --preflight", ""]
    files[PREFLIGHT] = "\n".join(L)
    for n in a.order:
        t = a.tasks[n]
        res = {**(rt.get("resources") or {}), **(t.get("resources") or {})}
        is_q = _is_quantum(a, n)
        L = ["#!/bin/bash"] + _directives(f"{name}-{n}", rt, res, qpu if (is_q and a.access == "qrmi") else [])
        L += _prelude(rt, a) + ["", f"python workload.py --task {n}", ""]
        files[f"{n}.sbatch"] = "\n".join(L)
        dep = " --dependency=afterok:" + ":".join(["${jid__preflight}"] + ["${jid_%s}" % d for d in sorted(a.deps[n])])
        submit.append(f"jid_{n}=$(sbatch --parsable{dep} {n}.sbatch)")
        submit.append(f'echo "{n}: job ${{jid_{n}}}"')
    files["submit.sh"] = "\n".join(submit) + "\n"
    return files


def managed(a: Analysis, approval=None) -> dict:
    """-> {filename: text}; ``source/`` is the working directory uploaded with the workflow.

    ``approval`` ({"code", "digests"}) is what an approved plan of a workflow that uses QPU time gives: its code
    goes into deploy.py, which otherwise uploads such a workflow but does not run it, and the hashes of the
    planned circuits go into the entrypoint, which checks the circuits it builds against them before any task.
    """
    doc, rt = a.doc, a.doc["runtime"]
    title = rt.get("title", doc["name"])
    cp = rt.get("compute_profile")
    planned = wheels.planned(a)
    kw = ["title=TITLE", "entrypoint='entrypoint.py'", "working_dir=str(HERE / 'source')"]
    if rt.get("description") or doc.get("description"):
        kw.append(f"description={(rt.get('description') or doc['description']).strip()!r}")
    if rt.get("env_vars"):
        kw.append(f"env_vars={rt['env_vars']!r}")
    if rt.get("tags"):
        kw.append(f"tags={rt['tags']!r}")
    build = []
    if cp is not None:
        if isinstance(cp, str):
            build.append(f"    profile = client.compute_profile({cp!r})")
        else:
            build.append(f"    profile = client.compute_profile({', '.join(f'{k}={v!r}' for k, v in cp.items())})")
        build.append("    print('compute profile:', repr(profile))")
        kw += ["sizes_map={'default': profile}", "default_size='default'"]
    build.append("    workflow = ManagedWorkflow(")
    build += [f"        {k}," for k in kw] + ["    )"]
    build.append("    return workflow")
    pins = _literal(planned)
    qpu = _qpu(a)
    text = DEPLOY.replace("@TITLE@", repr(title)).replace("@NAME@", title).replace("@VERSION@", __version__) \
        .replace("@QPU@", repr(qpu)).replace("@APPROVAL@", repr((approval or {}).get("code"))) \
        .replace("@WHEELS@", pins).replace("@SOURCES@", _literal(sources(a))).replace("@BUILD@", "\n".join(build)) \
        .replace("@NETWORK_HINT@", inspect.getsource(hosts.network_hint).rstrip("\n"))
    return {"deploy.py": text,
            "source/entrypoint.py": generate(a, managed=True, approved=(approval or {}).get("digests"), wheels=planned,
                                             sources=sources(a), qpu=qpu, approval=(approval or {}).get("code"))}


def _qpu(a: Analysis):
    """The IBM backend a managed workflow uses QPU time on, or None (a simulator, or a dry run)."""
    target = a.doc["target"]
    return target.get("backend") if a.access == "cloud" and not target.get("dry_run") else None


def _literal(mapping):
    return "{" + "".join(f"\n    {k!r}: {v!r}," for k, v in mapping.items()) + ("\n}" if mapping else "}")


def managed_cover(a: Analysis) -> dict:
    """What the approval code of a managed workflow covers beyond the document, the circuits and the files it
    names: the entrypoint as generated, and the wheels uploaded with it (file name and SHA-256 of each)."""
    import hashlib

    planned = wheels.planned(a)
    entrypoint = generate(a, managed=True, wheels=planned, sources=sources(a), qpu=_qpu(a))     # as compiled without the code
    return {"entrypoint": hashlib.sha256(entrypoint.encode()).hexdigest(),
            "wheels": planned}


def upload_of(a: Analysis) -> dict:
    """What deploying the workflow uploads, for a plan: said before anything is sent."""
    rt = a.doc["runtime"]
    src_dir = os.path.dirname(os.path.abspath(a.doc.get("x-source", ".")))
    files = ["entrypoint.py"]
    for rel in included(a):
        full = os.path.join(src_dir, rel)
        if os.path.isdir(full):
            for folder, _, names in sorted(os.walk(full)):
                files += [os.path.relpath(os.path.join(folder, n), src_dir) for n in sorted(names)
                          if "__pycache__" not in folder and not n.endswith(".pyc")]
        else:
            files.append(rel + ("" if os.path.exists(full) else "  (not found)"))
    found = wheels.resolve(a)
    return {"title": rt.get("title", a.doc["name"]), "files": files,
            "wheels": [{k: w[k] for k in ("file", "name", "version", "source", "size", "sha256")} for w in found["wheels"]],
            "from_image": found["image"], "wheel_notes": found["notes"], "compute_profile": rt.get("compute_profile")}


def sources(a: Analysis) -> dict:
    """The files uploaded beside the entrypoint, as copied into ``source/``: {path: SHA-256}. The entrypoint
    checks them before it starts."""
    import hashlib

    src_dir = os.path.dirname(os.path.abspath(a.doc.get("x-source", ".")))
    found = {}
    for rel in included(a):
        full = os.path.join(src_dir, rel)
        paths = [os.path.join(folder, n) for folder, _, names in sorted(os.walk(full)) if "__pycache__" not in folder
                 for n in sorted(names) if not n.endswith(".pyc")] if os.path.isdir(full) else [full]
        for path in paths:
            if os.path.isfile(path):
                with open(path, "rb") as fh:
                    found[os.path.relpath(path, src_dir).replace(os.sep, "/")] = hashlib.sha256(fh.read()).hexdigest()
    return dict(sorted(found.items()))


def included(a: Analysis) -> list:
    """The files and folders a managed workflow uploads beside its entrypoint, relative to the workload."""
    doc = a.doc
    wanted = list((doc.get("runtime") or {}).get("include") or [])
    for spec in list((doc.get("circuits") or {}).values()) + list((doc.get("observables") or {}).values()):
        for key in ("qasm_file", "qpy_file", "file"):
            if key in spec and not os.path.isabs(spec[key]):
                wanted.append(spec[key])
    return wanted


DEPLOY = '''#!/usr/bin/env python3
"""Deploy and run the managed workflow '@NAME@' (generated by qwl @VERSION@).

    python deploy.py                    upload the workflow, run it, wait, and print its result
    python deploy.py --set shots=500    the same, with an input for this run
    python deploy.py --no-run           upload only
    python deploy.py --no-wait          upload and run, print the job's ID and stop
    python deploy.py --job JOB_ID       fetch the result of a job started earlier (nothing is uploaded or run)

A job's ID is printed as soon as the job exists. If the result cannot be downloaded when the job
ends, it is kept at IBM, and --job fetches it later.

Packages IBM's environment lacks travel as wheels, in wheels/ beside this script. Before
anything is uploaded, each is checked against the plan (its SHA-256); after the upload, every
other wheel is removed from the workflow's file area at IBM, and the planned ones are put there.
The entrypoint checks them once more, and installs them, before its first task.

IBM adds an upload's files to what earlier uploads under the same title left. After the upload,
every file that is not part of this one is removed, and the entrypoint will not start if a
module the plan does not name is still beside it, or if an uploaded file is not the planned one.
"""
import argparse
import json
import pathlib
import sys

from qiskit_ibm_catalog import ManagedWorkflow, ManagedWorkflowClient

HERE = pathlib.Path(__file__).resolve().parent
TITLE = @TITLE@
QPU = @QPU@            # the IBM backend its quantum tasks run on; None: they are simulated in the managed environment
APPROVAL = @APPROVAL@       # the approval code of the plan this bundle was compiled for ('qwl compile --approve'), if any

# The wheels uploaded with the workflow, for the packages IBM's environment lacks: file name -> SHA-256.
# They are what the plan listed, and what the approval code covers.
WHEELS = @WHEELS@
# The files uploaded beside the entrypoint, in source/: path -> SHA-256. The entrypoint checks them at IBM as well.
SOURCES = @SOURCES@


def unplanned_wheels():
    """What differs between wheels/ and WHEELS; -> a list of problems, empty when they agree byte for byte."""
    import hashlib

    folder = HERE / "wheels"
    present = sorted(p.name for p in folder.glob("*.whl")) if folder.is_dir() else []
    problems = [f"{n} is missing" for n in sorted(set(WHEELS) - set(present))]
    problems += [f"{n} is there and was not planned" for n in present if n not in WHEELS]
    for name in present:
        if name in WHEELS and hashlib.sha256((folder / name).read_bytes()).hexdigest() != WHEELS[name]:
            problems.append(f"{name} is not the planned file (its SHA-256 differs)")
    return problems


def unplanned_sources():
    """What differs between source/ and SOURCES (and the entrypoint); -> a list of problems."""
    import hashlib

    source = HERE / "source"
    present = [name for name in uploaded_files() if name != "entrypoint.py"]
    problems = ["entrypoint.py is missing"] if not (source / "entrypoint.py").is_file() else []
    problems += [f"{n} is missing" for n in sorted(set(SOURCES) - set(present))]
    problems += [f"{n} is there and was not planned" for n in present if n not in SOURCES]
    for name in present:
        if name in SOURCES and hashlib.sha256((source / name).read_bytes()).hexdigest() != SOURCES[name]:
            problems.append(f"{name} is not the planned file (its SHA-256 differs)")
    return problems


def put_wheels(client, workflow):
    """Leave exactly the planned wheels in the workflow's file area at IBM; -> how many were removed."""
    listing, removing, adding = (getattr(client, n, None) for n in ("list_wheels", "remove_wheels", "add_wheels"))
    if not (listing and removing and adding):
        if WHEELS:
            raise SystemExit("error: this qiskit-ibm-catalog cannot upload wheels; install qiskit-ibm-catalog 0.22 or newer")
        return 0
    there = list(listing(workflow) or [])
    if there:                    # all of them: a file at IBM with a planned name may not hold the planned bytes
        removing(workflow, there)
    if WHEELS:
        adding(workflow, [str(HERE / "wheels" / name) for name in sorted(WHEELS)])
    return len(there)


def build(client):
    """The workflow as it is uploaded."""
@BUILD@


@NETWORK_HINT@


def unreachable(exc, doing):
    """Say which host could not be reached, where IBM's client would blame the credentials; -> True if that was it."""
    hint = network_hint(exc)
    if hint:
        print(f"error: {doing}: {hint}", file=sys.stderr)
        print(f"  (the client reported: {type(exc).__name__}: {str(exc)[:300]})", file=sys.stderr)
    return bool(hint)


def note(path, **fields):
    """Add to the record of what this script did (--record FILE), as it happens. An interruption keeps what is there."""
    if not path:
        return
    path = pathlib.Path(path)
    try:
        record = json.loads(path.read_text())
    except (OSError, ValueError):
        record = {}
    record.update(fields)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(record, indent=2, default=str))
    tmp.replace(path)


def uploaded_files():
    source = HERE / "source"
    return sorted(f.relative_to(source).as_posix() for f in source.rglob("*") if f.is_file() and "__pycache__" not in f.parts)


def remove_stale_files(client, workflow):
    """Remove the files an earlier upload under this title left in the workflow's folder at IBM; -> their names,
    or None where this qiskit-ibm-catalog cannot list them. Wheels are put in place by put_wheels."""
    listing, delete = getattr(client, "files", None), getattr(client, "file_delete", None)
    if not callable(listing) or not callable(delete):
        return None
    ours = set(uploaded_files())
    ours |= {name.rsplit("/", 1)[-1] for name in ours} | {"fleet_custom_job_wrapper.py"}     # and IBM's own
    stale = sorted(str(name) for name in listing(workflow)
                   if str(name) not in ours and not str(name).endswith(".whl"))
    for name in stale:
        delete(name, workflow)
    return stale


def ended(job):
    check = getattr(job, "in_terminal_state", None)
    if callable(check):
        return bool(check())
    return str(job.status()).split(":")[0].strip().upper() in ("DONE", "SUCCEEDED", "ERROR", "FAILED", "CANCELED", "CANCELLED")


def collect(job, record, wait):
    """Say where a job stands and, once it has ended, fetch its result. A result that cannot be downloaded
    stays at IBM: the job's ID is all it takes to fetch it later."""
    job_id = job.job_id
    if wait:
        job.wait_for_final_state()
    status = str(job.status())
    print("status:", status)
    note(record, job_status=status)
    if not ended(job):
        print(f"job {job_id} has not ended. Ask again with:  python deploy.py --job {job_id}")
        return 0
    if status.split(":")[0].strip().upper() not in ("DONE", "SUCCEEDED"):
        told = getattr(job, "error_message", None)
        try:
            message = str(told() if callable(told) else "") or "no message"
        except Exception as exc:
            message = f"its error message could not be read ({type(exc).__name__})"
        note(record, error=f"job {job_id} ended as {status}: {message[-1500:]}")
        print(f"error: job {job_id} ended as {status}: {message[-1500:]}", file=sys.stderr)
        return 1
    try:
        result = job.result()
    except Exception as exc:
        kept = (f"job {job_id} ended ({status}) and its result could not be downloaded. The result is kept at IBM: "
                f"fetch it with  python deploy.py --job {job_id}")
        why = network_hint(exc) or f"{type(exc).__name__}: {str(exc)[:300]}"
        note(record, error=f"{kept}. {why}")
        print(f"error: {kept}", file=sys.stderr)
        print(f"  {why}", file=sys.stderr)
        return 3
    facts = result.pop("_qwl", None) if isinstance(result, dict) else None    # what the run said about itself
    note(record, result=result, error=None, **({"run": facts} if facts is not None else {}))
    if isinstance(facts, dict):
        if facts.get("seed") is not None:
            print(f"seed: {facts['seed']}")
        told = facts.get("expectations") or []
        if told:
            failed = [r.get("name") for r in told if r.get("status") == "failed"]
            passed = sum(r.get("status") == "passed" for r in told)
            unknown = len(told) - len(failed) - passed
            print("expectations: " + ", ".join(
                ([f"{len(failed)} failed ({', '.join(map(str, failed))})"] if failed else [])
                + ([f"{passed} passed"] if passed else []) + ([f"{unknown} not evaluated"] if unknown else [])))
    print(json.dumps(result, indent=2))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=f"Deploy and run the managed workflow '{TITLE}'.")
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                        help="workload input passed to this run")
    parser.add_argument("--no-run", action="store_true", help="upload only")
    parser.add_argument("--job", metavar="JOB_ID",
                        help="fetch the result of a job started earlier; nothing is uploaded and nothing is run")
    parser.add_argument("--no-wait", action="store_true",
                        help="do not wait for the job: print its ID (with --job: where it stands) and stop")
    parser.add_argument("--record", metavar="FILE",
                        help="also write what happens (the upload, the job's ID, its status, its result) to this "
                             "JSON file, as it happens")
    args = parser.parse_args(argv)

    if QPU and not APPROVAL and not args.no_run and not args.job:
        print(f"error: not run. Running this workflow uses QPU time on {QPU}, and this bundle was compiled without "
              "the approval code of a plan. Run 'qwl plan' for the workflow, show the person the plan, and after "
              "they approve it compile again with --approve CODE, or use 'qwl deploy --approve CODE'. Uploading "
              "alone needs no code: --no-run.", file=sys.stderr)
        return 4
    unplanned = [] if args.job else unplanned_sources() + unplanned_wheels()
    if unplanned:
        said = "not uploaded: the files beside deploy.py are not the planned ones: " + "; ".join(unplanned)
        note(args.record, error=said)
        print("error: " + said + ". Compile the workflow again.", file=sys.stderr)
        return 5
    try:
        client = ManagedWorkflowClient()
    except Exception as exc:
        if unreachable(exc, "could not connect to IBM"):
            note(args.record, error="could not connect to IBM: " + network_hint(exc))
            return 3
        raise
    if args.job:
        job = client.job(args.job)
        if job is None:
            print(f"error: IBM knows no job '{args.job}' for this account", file=sys.stderr)
            return 1
        note(args.record, job_id=args.job)
        return collect(job, args.record, wait=not args.no_wait)

    files = uploaded_files()
    print(f"uploading '{TITLE}': the entrypoint and {len(files) - 1} other file(s) of source/ ({', '.join(files)}); "
          + (f"{len(WHEELS)} wheel(s) ({', '.join(sorted(WHEELS))})" if WHEELS else "no wheels")
          + (f"; its quantum tasks run on {QPU}" if QPU else "; its quantum tasks are simulated in the managed environment"))
    runnable = client.upload(build(client))
    stale = remove_stale_files(client, runnable)
    removed = put_wheels(client, runnable)
    print("uploaded:", runnable.title)
    if stale is None:
        print("note: this qiskit-ibm-catalog cannot list the workflow's files, so files an earlier upload left at IBM "
              "were not removed; the entrypoint will not start if one of them is a module")
    elif stale:
        print(f"files: {len(stale)} removed from an earlier upload ({', '.join(stale)})")
    if WHEELS or removed:
        print(f"wheels: {len(WHEELS)} uploaded, {removed} removed from an earlier upload")
    note(args.record, uploaded=runnable.title, files=files, wheels=sorted(WHEELS), removed=stale)
    if args.no_run:
        return 0
    arguments = {}
    for pair in args.set:
        key, _, text = pair.partition("=")
        try:
            arguments[key] = json.loads(text)
        except json.JSONDecodeError:
            arguments[key] = text
    job = runnable.run(**arguments)
    note(args.record, job_id=job.job_id, arguments=arguments)       # on record before anything else can go wrong
    print("job:", job.job_id)
    print(f"to fetch its result later, or if this is interrupted:  python deploy.py --job {job.job_id}")
    if args.no_wait:
        return 0
    return collect(job, args.record, wait=True)


if __name__ == "__main__":
    sys.exit(main())
'''


def copy_includes(a: Analysis, outdir):
    """Copy user files a managed workflow needs next to its entrypoint."""
    doc = a.doc
    src_dir = os.path.dirname(os.path.abspath(doc.get("x-source", ".")))
    wanted = included(a)
    missing = []
    for rel in wanted:
        src, dst = os.path.join(src_dir, rel), os.path.join(outdir, "source", rel)
        if os.path.isdir(src):
            shutil.copytree(src, dst, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        elif os.path.exists(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        else:
            missing.append(rel)
    return missing


def _size(found) -> str:
    two = found["two_qubit_gates"]
    qubits = found.get("qubits_used", found["qubits"])
    return (f"{qubits} qubit{'' if qubits == 1 else 's'}, {two} two-qubit gate{'' if two == 1 else 's'}, "
            f"depth {found['depth']}")


def plan(a: Analysis, notes=None) -> str:
    """Human-readable account of what the compiler will do. When the circuits have been built (``a.built``),
    it lists each one's size, as written and as compiled for the target."""
    doc, rt = a.doc, a.doc.get("runtime") or {"type": "client"}
    target = doc["target"]
    sim = target.get("sim") or {}
    where = {
        "ideal": "ideal simulator - exact, no account (name a backend or a device simulator to go further)",
        "device": f"device simulator ({sim.get('fake') or 'Aer'}) through the IBM primitives",
        "cloud": f"{target.get('backend')} via IBM Quantum Compute Service",
        "qrmi": f"{target.get('backend') or ', '.join(rt.get('qpu') or [])} via QRMI",
    }[a.access]
    L = [f"workload   {doc['name']}  (qwl {doc['qwl']})",
         f"target     {where}",
         f"mode       {target.get('mode', 'job')}" + ("  (dry run: quantum tasks are priced, not run)" if target.get("dry_run") else ""),
         f"runtime    {rt['type']}" + (f", {rt.get('coupling', 'tight')} coupling" if rt["type"] == "slurm" else ""),
         "", "tasks, in execution order:"]
    width = max(len(n) + 2 * _depth(a, n) for n in a.tasks) + 2

    def row(name):
        t = a.tasks[name]
        indent = "  " * _depth(a, name)
        deps = ", ".join(sorted(a.deps.get(name, a.uses.get(name, ())))) or "-"
        res = t.get("resources")
        extra = ("  [" + ", ".join(f"{k}={v}" for k, v in res.items()) + "]") if res else ""
        kind = "QPU" if t["type"] in QUANTUM else {"invoke": "cloud", "repeat": "-"}.get(t["type"], "CPU")
        if kind == "QPU" and a.local:
            kind = "sim"
        L.append(f"  {indent}{name:<{width - len(indent)}} {t['type']:<12} {kind:<6} needs: {deps}{extra}")
        if t["type"] == "repeat":
            for inner in t["tasks"]:
                row(inner["name"])

    for n in a.order:
        row(n)
    built = (a.built or {}).get("circuits") or {}
    if any("error" not in found for found in built.values()):
        L += ["", "circuits, as built:"]
        wide = max(len(n) for n in built) + 2
        for name, found in built.items():
            if "error" in found:
                continue
            L.append(f"  {name:<{wide}} {_size({**found, 'qubits_used': found['qubits']})}")
            if found.get("compiled"):
                on = found.get("compiled_for") or (sim.get("fake") or "the simulator")
                L.append(f"  {'':<{wide}} compiled for {on}: {_size(found['compiled'])}")
    expect = doc.get("expect") or []
    if expect:
        L += ["", "expectations, checked after every run:"]
        for n, entry in enumerate(expect):
            word = next(k for k in entry if k not in ("name", "note", "value", "tolerance"))
            L.append(f"  {entry.get('name') or f'expect[{n}]'}: {entry['value']} {word} {entry[word]}"
                     + (f"  (tolerance {entry['tolerance']})" if "tolerance" in entry else ""))
    notes = a.warnings if notes is None else notes
    if notes:
        L += ["", "notes:"] + [f"  - {w}" for w in notes]
    if rt["type"] == "managed_workflow":
        sent = upload_of(a)
        L += ["", f"managed workflow '{sent['title']}', as it would be uploaded to IBM:",
              "  files:        " + ", ".join(sent["files"])]
        if sent["wheels"]:
            L.append("  wheels:       for what IBM's environment lacks; the entrypoint installs exactly these")
            L += [f"    {w['file']}  ({_kb(w['size'])}, {w['source']}, sha256 {w['sha256'][:12]})" for w in sent["wheels"]]
        else:
            L.append("  wheels:       none: IBM's environment has every package it needs")
        L += [f"  note: {n}" for n in sent["wheel_notes"]]
    L += ["", "packages:  " + ", ".join(f"{k}{v}" for k, v in sorted(a.packages.items()))]
    arts = ["workload.py", "workload.json", "requirements.txt"]
    if rt["type"] == "slurm":
        arts += sorted(slurm(a))
    elif rt["type"] == "managed_workflow":
        arts = ["deploy.py", "source/entrypoint.py", "workload.json", "requirements.txt"]
    L.append("artifacts: " + ", ".join(arts))
    return "\n".join(L) + "\n"


def _kb(size):
    return f"{size / 1e6:.1f} MB" if size >= 1e6 else f"{max(1, round(size / 1e3))} kB"


def _depth(a, name):
    d = 0
    while a.parent.get(name):
        name, d = a.parent[name], d + 1
    return d
