"""Deployment artifacts around the generated script: Slurm jobs, managed-workflow bundle, plan."""

from __future__ import annotations

import os
import shutil

import inspect

from . import __version__, hosts
from .codegen import generate
from .validate import QUANTUM, Analysis, seconds


# What IBM's environment for managed workflows is built around. These are there already, in the versions IBM
# chose, so a workflow does not ask for them (unless the workload's own `requires` names one).
MANAGED_BASE = {"qiskit", "numpy", "scipy", "qiskit-ibm-runtime", "qiskit-ibm-catalog", "qiskit-serverless"}


def _installed(package):
    """The version of a pip package installed where the compiler runs, or None."""
    from importlib import metadata

    try:
        return metadata.version(package.split("[")[0].strip())
    except metadata.PackageNotFoundError:
        return None


def dependencies(a: Analysis) -> tuple:
    """What a managed workflow asks IBM to install before it runs; -> (requirement strings, notes).

    The list holds every package under the workload's ``requires``, and every package the generated entrypoint
    uses that the managed environment may lack (``qiskit-aer`` for a simulator target, an addon a ``compute``
    task calls, ``samplomatic``). Each is pinned to the version installed where ``qwl compile`` runs, so that
    the managed run uses what was validated here, unless the document gives a specifier of its own.
    """
    pinned, notes = _pinned(a)
    return list(pinned.values()), notes


def _pinned(a: Analysis) -> tuple:
    """-> ({package: requirement string}, notes), for the packages a managed workflow asks IBM to install."""
    given = (a.doc.get("requires") or {}).get("python") or {}
    out, notes = {}, []
    for name, spec in sorted(a.packages.items()):
        if name.split("[")[0].lower() in MANAGED_BASE and name not in given:
            continue
        if given.get(name):
            out[name] = f"{name}{given[name]}"          # the document says which versions will do
            continue
        version = _installed(name)
        if version is None:
            out[name] = f"{name}{spec}"
            notes.append(f"{name} is not installed here, so the managed workflow asks for it without a version; "
                         "install it and compile again to pin the version that was checked")
        else:
            out[name] = f"{name}=={version}"
    return out, notes


def requirements(a: Analysis) -> str:
    """requirements.txt. For a managed workflow, the packages IBM is asked to install appear with the same
    pins as in ``deploy.py``."""
    packages = dict(sorted(a.packages.items()))
    if a.runtime != "managed_workflow":
        return "".join(f"{k}{v}\n" for k, v in packages.items())
    pinned = _pinned(a)[0]
    return "".join(f"{pinned.get(k, k + v)}\n" for k, v in packages.items())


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
    listed, _ = dependencies(a)
    kw = ["title=TITLE", "entrypoint='entrypoint.py'", "working_dir=str(HERE / 'source')", "dependencies=DEPENDENCIES"]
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
    if rt.get("wheels"):
        build.append(f"    print('wheels:', client.add_wheels(workflow, {rt['wheels']!r}))")
    build.append("    return workflow")
    pins = "[" + "".join(f"\n    {d!r}," for d in listed) + ("\n]" if listed else "]")
    qpu = doc["target"].get("backend") if a.access == "cloud" and not doc["target"].get("dry_run") else None
    text = DEPLOY.replace("@TITLE@", repr(title)).replace("@NAME@", title).replace("@VERSION@", __version__) \
        .replace("@QPU@", repr(qpu)).replace("@APPROVAL@", repr((approval or {}).get("code"))) \
        .replace("@DEPENDENCIES@", pins).replace("@BUILD@", "\n".join(build)) \
        .replace("@NETWORK_HINT@", inspect.getsource(hosts.network_hint).rstrip("\n"))
    return {"deploy.py": text,
            "source/entrypoint.py": generate(a, managed=True, approved=(approval or {}).get("digests"))}


def managed_cover(a: Analysis) -> dict:
    """What the approval code of a managed workflow covers beyond the document, the circuits and the files it
    names: the entrypoint as generated, and the packages IBM is asked to install."""
    import hashlib

    return {"entrypoint": hashlib.sha256(generate(a, managed=True).encode()).hexdigest(),
            "dependencies": dependencies(a)[0]}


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
    return {"title": rt.get("title", a.doc["name"]), "files": files, "dependencies": dependencies(a)[0],
            "wheels": list(rt.get("wheels") or []), "compute_profile": rt.get("compute_profile")}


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

Before anything is uploaded, the packages the workflow asks for are compared with what IBM's
environment for managed workflows already holds. A package that IBM ships in another version
than the one asked for is a conflict: it is reported, and nothing is uploaded.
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

# What IBM installs for the workflow before it runs: the packages the workload requires, and those its
# generated code uses that the managed environment may lack. Each is pinned to the version that was
# installed where 'qwl compile' ran, so the managed run uses what was checked there, unless the workload
# gives a specifier of its own. The same pins are in requirements.txt.
DEPENDENCIES = @DEPENDENCIES@


def conflicts(client):
    """Compare DEPENDENCIES with IBM's environment; print the comparison; -> the requirements that conflict."""
    if not DEPENDENCIES:
        return []
    report = getattr(client, "dependency_report", None)
    if report is None:
        print("dependencies: this qiskit-ibm-catalog cannot compare them with IBM's environment; uploading as listed")
        return []
    try:
        entries = list(report(list(DEPENDENCIES)))
    except Exception as exc:
        print(f"dependencies: could not be compared with IBM's environment ({type(exc).__name__}: {exc}); "
              "uploading as listed")
        return []
    print("dependencies, against IBM's environment for managed workflows:")
    said = {"baked": "there already", "bring": "to be installed", "clash": "CONFLICT"}
    for entry in entries:
        print(f"  {entry.requirement:<34} {said.get(entry.status, entry.status):<16} {entry.note}")
    return [entry.requirement for entry in entries if entry.status == "clash"]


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
    return sorted(str(f.relative_to(source)) for f in source.rglob("*") if f.is_file() and "__pycache__" not in f.parts)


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
    note(record, result=result, error=None)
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
    parser.add_argument("--ignore-conflicts", action="store_true",
                        help="upload although a package conflicts with the version IBM's environment holds")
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
          + (f"{len(DEPENDENCIES)} package(s) for IBM to install" if DEPENDENCIES else "no packages for IBM to install")
          + (f"; its quantum tasks run on {QPU}" if QPU else "; its quantum tasks are simulated in the managed environment"))
    clashing = conflicts(client)
    if clashing and not args.ignore_conflicts:
        said = (f"not uploaded: {len(clashing)} package(s) conflict with what IBM's environment holds: "
                + ", ".join(clashing))
        note(args.record, error=said)
        print(said + ". Give the version IBM ships under the workload's 'requires' and compile again, or pass "
              "--ignore-conflicts to upload all the same.", file=sys.stderr)
        return 2
    runnable = client.upload(build(client))
    print("uploaded:", runnable.title)
    note(args.record, uploaded=runnable.title, files=files, dependencies=list(DEPENDENCIES))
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
              "  files:        " + ", ".join(sent["files"]),
              "  IBM installs: " + (", ".join(sent["dependencies"]) or "nothing more")]
        if sent["wheels"]:
            L.append("  wheels:       " + ", ".join(sent["wheels"]))
    L += ["", "packages:  " + ", ".join(f"{k}{v}" for k, v in sorted(a.packages.items()))]
    arts = ["workload.py", "workload.json", "requirements.txt"]
    if rt["type"] == "slurm":
        arts += sorted(slurm(a))
    elif rt["type"] == "managed_workflow":
        arts = ["deploy.py", "source/entrypoint.py", "workload.json", "requirements.txt"]
    L.append("artifacts: " + ", ".join(arts))
    return "\n".join(L) + "\n"


def _depth(a, name):
    d = 0
    while a.parent.get(name):
        name, d = a.parent[name], d + 1
    return d
