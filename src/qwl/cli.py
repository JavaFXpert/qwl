"""Command line: new, validate, plan, draw, show, run, submit, deploy, collect, runs, compile, schema, card, status, backends, slurm-standin, managed-standin, mcp."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import warnings

from . import __version__, build, report, runs, targets
from .codegen import DRIVER_MARK, generate, run_fingerprint
from .loader import QwlError, load, parse_sets
from .pretty import render
from .schema import export
from .validate import analyze

STARTER = '''# A first workload. Run it with:  qwl run {file}
qwl: "0.3"
name: {name}

target:
  seed: 7                    # every run gives the same counts; delete it and each run chooses and records its own

circuits:
  bell:
    qubits: 2
    ops:
      - h: 0                 # put qubit 0 in superposition
      - cx: [0, 1]           # entangle qubit 1 with it
      - measure_all

tasks:
  readout:
    sample: bell
    shots: 1024

outputs:
  histogram: ${{tasks.readout.counts}}
'''


def _analyze(args, quiet=False, built=False):
    """The workload, checked. With ``built`` its circuits are built as well, and what that finds counts."""
    doc = load(args.workload, profiles=args.profile, sets=parse_sets(args.set),
               backend=args.backend, simulator=args.simulator)
    a = analyze(doc)
    if a.ok and built:
        build.check(a)
    if not a.ok:
        raise QwlError(a.errors)
    if not quiet:
        for w in a.warnings:
            print(f"note: {w}", file=sys.stderr)
    return a


def write(a, outdir, approval=None):
    """Write every artifact for the workload's runtime; -> list of relative paths. ``approval`` is for a managed
    workflow that uses QPU time: what the approved plan gave (see ``targets.managed``)."""
    os.makedirs(outdir, exist_ok=True)
    rt = a.runtime
    effective = {k: v for k, v in a.surface.items() if k != "x-source"}
    files = {"requirements.txt": targets.requirements(a), "plan.txt": targets.plan(a),
             "workload.json": json.dumps(effective, indent=2, default=str) + "\n"}
    if rt == "managed_workflow":
        files.update(targets.managed(a, approval))
        shutil.rmtree(os.path.join(outdir, "source"), ignore_errors=True)   # what is uploaded: this compile's files only
    else:
        files["workload.py"] = generate(a)
        if rt == "slurm":
            files.update(targets.slurm(a))
    for rel, text in files.items():
        path = os.path.join(outdir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        if rel.endswith((".sh", ".sbatch")) or rel in ("workload.py", "deploy.py"):
            os.chmod(path, 0o755)
    if rt == "managed_workflow":
        missing = targets.copy_includes(a, outdir)
        if missing:              # what is not uploaded could be found at IBM under that name, from an earlier upload
            raise QwlError([f"'{rel}' was not found beside the workload, so it cannot be uploaded" for rel in missing])
        from . import wheels

        wheels.copy_to(a, outdir)
        for note in wheels.resolve(a)["notes"]:
            print(f"note: {note}", file=sys.stderr)
    return sorted(files)


def _course(args) -> int:
    from . import course

    if args.action == "schema":
        print(json.dumps(course.export(), indent=2))
        return 0
    found = course.check(args.folder, allow_code=args.allow_code)
    if args.json:
        print(json.dumps(found, indent=2, default=str))
        return 0 if found["valid"] else 1
    if "lessons" in found:
        print(f"{found['course']}: {found['title']}  (format {found['format']})")
        width = max(len(lesson["id"]) for lesson in found["lessons"])
        for lesson in found["lessons"]:
            parts = [f"{lesson[k + 's']} {k}{'s' if lesson[k + 's'] != 1 else ''}"
                     for k in course.KINDS if lesson[k + "s"]]
            print(f"  {lesson['id']:<{width}}  {lesson['title']}: {', '.join(parts)}")
        print(f"workloads: {len(found['workloads'])}, "
              + (f"run on the ideal simulator with seed {found['seed']}" if found.get("ran") else "none of them run"))
    for note in found["notes"]:
        print(f"note: {note}", file=sys.stderr)
    if not found["valid"]:
        raise QwlError([f"{e['where']}: {e['message']}" for e in found["errors"]])
    print(f"{args.folder}: the course is sound")
    return 0


def _template(args) -> int:
    from . import templates

    if args.action == "list":
        found = templates.listed()
        if args.json:
            print(json.dumps({"templates": found}, indent=2))
        for t in [] if args.json else found:
            print(f"{t['code']}  {t['state']:<9} {t['name']}  expires {t['expires']}  "
                  f"on {templates.machines(t['backends'])}  "
                  f"{t['budget']['per_run_seconds']} s a run, {t['budget']['per_day_seconds']} s a day")
        if not found and not args.json:
            print("no templates are approved here")
        return 0
    if args.action == "show":
        print(json.dumps(templates.show(args.code), indent=2, default=str))
        return 0
    if args.action == "resume":
        if not templates.at_terminal():
            raise QwlError("resuming a template takes a person at a terminal: run 'qwl template resume' in a "
                           "terminal. Scripts and agents cannot resume one.")
        shown = templates.show(args.code)
        if shown["state"] != "suspended":
            raise QwlError(f"template {args.code} is {shown['state']}, not suspended")
        print(f"template {args.code} ({shown['name']}) is suspended: its last {templates.BREAKER} runs failed what "
              "the workload says to expect:")
        for line in [x for x in shown["ledger"] if x["event"] == "judged"][-templates.BREAKER:]:
            print(f"  run {line['run_id']}: failed {', '.join(line.get('failed') or []) or 'its expectations'}")
        typed = input("\nTo let runs start under it again, type its code (anything else changes nothing): ")
        templates.resume(args.code, typed)
        print(f"template {args.code} is active again")
        return 0
    if args.action == "revoke":
        from . import agent

        if not (args.cancel and templates.state(templates.find(args.code)[1]) == "revoked"):
            record = templates.revoke(args.code)
            print(f"template {record['code']} ({record['name']}) is revoked: nothing more is submitted under it")
        if args.cancel:
            stopped = agent.cancel_template_runs(args.code)
            for run in stopped:
                if "error" in run:
                    print(f"  run {run['run_id']}: not cancelled at IBM: {run['error']}", file=sys.stderr)
                    continue
                said = [f"{len(run['cancelled'])} job(s) cancelled", f"{len(run['finished'])} already finished"]
                said += [f"{len(run['sessions'])} session(s) or batch(es) closed"] if run["sessions"] else []
                said += [f"not cancelled: {what} ({why})" for what, why in run["failed"].items()]
                print(f"  run {run['run_id']}: " + "; ".join(said))
            if not stopped:
                print("  no run under it was still going")
            return 1 if any("error" in r or r.get("failed") for r in stopped) else 0
        return 0
    if args.action == "approve":
        if not templates.at_terminal():
            raise QwlError("approving a template takes a person at a terminal: run 'qwl template approve' in a "
                           "terminal, read the plan it shows, and type the code. Scripts and agents cannot approve one.")
        if _show_template(templates.plan(args.template)) != 0:
            return 1
        typed = input("\nTo approve this template, type its code (anything else approves nothing): ")
        record = templates.approve(args.template, typed)
        print(f"approved: template {record['code']} ({record['name']}), active until the end of {record['expires']} (UTC)")
        return 0
    found = templates.plan(args.template)
    if args.json:
        print(json.dumps({k: v for k, v in found.items() if k not in ("circuits", "saved")}, indent=2, default=str))
        return 0 if found["valid"] else 1
    code = _show_template(found)
    if code == 0:
        print("Nothing is approved by planning. Show this plan to the person who approves the template.")
    return code


def _show_template(found) -> int:
    from . import templates

    if not found["valid"]:
        for e in found["errors"]:
            print(f"error: {e}", file=sys.stderr)
        print("the template is not valid: no code", file=sys.stderr)
        return 1
    budget = found["budget"]
    print(f"template   {found['name']}  (workload {found['workload']})")
    print(f"machines   {templates.machines(found['backends'])}")
    print(f"budget     {budget['per_run_seconds']} QPU seconds a run, {budget['per_day_seconds']} a UTC day"
          + (f", at most {budget['per_day_runs']} runs a day" if budget.get("per_day_runs") else ""))
    if found.get("jobs"):
        print(f"jobs       at most {found['jobs']} a run, each held to {found['per_job']} QPU seconds (its share of "
              "the run's budget; IBM stops a job past it)"
              + (f"; the {found['mode']} is held to {budget['per_run_seconds']} seconds" if found["mode"] != "job"
                 else ""))
    print(f"expires    {found['expires']} (UTC), unless revoked before")
    print("\ninputs a run may set:")
    for item in found["inputs"]:
        rule = item["rule"]
        said = ("any value the workload accepts" if rule == "any"
                else f"one of {', '.join(map(repr, rule['one_of']))}" if "one_of" in rule
                else f"{rule['type']} from {rule['min']} to {rule['max']}")
        kind = ("changes the circuits: each value is built and approved" if item["kind"] == "structural"
                else "travels beside the circuits")
        print(f"  {item['name']:<12} {said}  ({kind}; the workload's own value: {item['default']!r})")
    if not found["inputs"]:
        print("  none")
    if found["fixed"]:
        print(f"fixed at the workload's values: {', '.join(found['fixed'])}")
    big = found["largest"]
    print(f"\ncircuits   {found['combinations']} combination(s) of the inputs that change them, every circuit built")
    if big:
        print(f"largest    {big['circuit']}: {big['qubits']} qubits, {big['two_qubit_gates']} two-qubit gates, depth "
              f"{big['depth']}" + (f" (with {', '.join(f'{k}={v!r}' for k, v in big['with'].items())})" if big["with"] else ""))
    for note in found["notes"]:
        print(f"note: {note}")
    print(f"\ntemplate code: {found['code']}")
    return 0


def _module(a):
    """The generated script as an imported module (importing it runs nothing)."""
    tmp = tempfile.mkdtemp(prefix="qwl-")
    path = os.path.join(tmp, "workload.py")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(generate(a))
    spec = importlib.util.spec_from_file_location("qwl_generated", path)
    mod = importlib.util.module_from_spec(spec)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        spec.loader.exec_module(mod)
    return mod


def _missing(a):
    """Packages the workload needs that this environment lacks (only those whose module name is certain)."""
    out = []
    for package in sorted(a.packages):
        name = package.split("[")[0]
        if name.startswith("qiskit") or name in ("numpy", "scipy", "samplomatic", "qrmi"):
            try:
                found = importlib.util.find_spec(name.replace("-", "_"))
            except (ImportError, ValueError):
                found = None
            if found is None:
                out.append(package)
    return out


def _uses_qpu_time(a, args) -> bool:
    return a.access in ("cloud", "qrmi") and not (args.dry_run or a.doc["target"].get("dry_run"))


def _approved(a, args):
    """A run that uses QPU time is tied to a plan somebody saw: the same check as the agent tools make.
    -> the circuits of that plan, which are the ones the run is given (None where they cannot be built here)."""
    from . import agent

    if args.approve is not None:
        try:
            return agent.approved_circuits(a, args.approve, problem=(
                "--approve " + agent.MISMATCH + ". Run 'qwl plan' with exactly what you intend to run, and pass "
                "the approval code it shows."))
        except agent.ToolError as e:
            raise QwlError(str(e)) from None
    if sys.stdin.isatty() and sys.stdout.isatty():          # a person at a terminal: show the plan and ask
        planned = agent.plan_of(a, allow_failed_expect=getattr(args, "allow_failed_expect", False))
        if not planned["valid"]:
            raise QwlError([f"{e['where']}: {e['message']}" if e["where"] else e["message"] for e in planned["errors"]])
        print(planned["plan"], end="")
        if "refused" in planned:
            raise QwlError(planned["refused"])
        answer = input(f"\nThis uses QPU time on {a.doc['target'].get('backend')}. Submit? [y/N] ")
        if answer.strip().lower() in ("y", "yes"):
            return agent.approved_circuits(a, planned["approval_code"])
        raise QwlError("not submitted")
    raise QwlError("this run uses QPU time, so it needs the approval code of its plan. Run 'qwl plan' with the same "
                   "workload, inputs and backend, show the person the plan, and only after they approve it run again "
                   "with --approve CODE. A dry run (--dry-run) needs no code.")


def _hand_over(circuits, outdir, env):
    """Put the approved circuits beside the generated script and tell the script to use them, not build new ones."""
    if not circuits or not circuits.get("file"):
        return
    os.makedirs(outdir, exist_ok=True)
    kept = os.path.abspath(os.path.join(outdir, "circuits.pkl"))
    if os.path.abspath(circuits["file"]) != kept:
        shutil.copyfile(circuits["file"], kept)
    env.update(QWL_CIRCUITS=kept, QWL_CIRCUITS_SHA256=circuits["sha256"])


def _show_run(state, as_json) -> int:
    """Print where a run stands: as data for programs, in a few lines for a person."""
    if as_json or not sys.stdout.isatty():
        print(json.dumps(state, indent=2, default=str))
    elif "runs" in state:
        for run in state["runs"] or [{"run_id": "(no runs recorded here)", "status": ""}]:
            seed = f"  seed {run['seed']}" if run.get("seed") is not None else ""
            print(f"{run['run_id']:<44} {run['status']:<12} {(run.get('started') or '')[:19]:<20}"
                  f"{run.get('target') or run.get('backend') or ''}{seed}")
    else:
        print(f"run {state['run_id']} on {state.get('target') or state.get('backend')}: {state['status']}"
              + (f"  (seed {state['seed']})" if state.get("seed") is not None else ""))
        for job in state.get("jobs", []):
            print(f"  job {job['job_id']}  (task {job['task']})")
        for task, loop in (state.get("minimize") or {}).items():
            print(f"  minimize {task}: {loop['evaluations']} evaluation(s) on record"
                  + (f", best value so far {loop['best_value']:.8g}" if loop["best_value"] is not None else ""))
        standin = state.get("standin")
        if standin:
            print(f"  stand-in  run on this machine by the managed-workflow stand-in in {standin.get('directory')}, "
                  "not at IBM")
            for line in (standin.get("usage") or {}).get("notes") or []:
                print(f"  usage     {line}" + (" (reported, not enforced)" if line.startswith("used ") else ""))
            for job in standin.get("qpu_jobs") or []:
                print(f"  QPU job   {job['job_id']}  (task {job['task']}, on {job['backend']})")
            print(f"  not shown {'; '.join(standin['not_tested'])}")
        if state.get("kind") == "managed workflow" and state.get("tasks_completed"):
            print(f"  tasks completed  {', '.join(state['tasks_completed'])}")
        usage = state.get("usage")
        if usage:
            held_for = (f" for the session (its jobs alone: {usage['jobs_seconds']:g} s)"
                        if usage.get("basis") == "session" else "")
            print(f"  QPU usage {usage['qpu_seconds']:g} s{held_for}, as IBM reports it"
                  + (f"; not reported yet for {', '.join(usage['not_reported'])}" if usage["not_reported"] else ""))
        elif state.get("usage_not_reported"):
            print(f"  QPU usage  not reported: {state['usage_not_reported']}")
        held = state.get("template")
        if held:
            print(f"  template {held['code']}: " + (f"settled at {held['settled_seconds']:g} s" if
                  held["settled_seconds"] is not None else f"counts at the {held['reserved_seconds']} s it reserved")
                  + ("" if held.get("state", "active") == "active" else f"; the template is {held['state']}"))
        for line in report.expectation_summary(state.get("expectations")):     # as 'qwl run' prints them
            print("  " + line)
        if state["status"] == "completed":
            print(render(state["outputs"]))
        elif state["status"] == "waiting":
            print(f"  {'the stand-in' if standin else 'IBM'} reports the job as {state['waiting_for'].get('job_status')}; "
                  f"collect later with:  qwl collect {state['run_id']}")
        elif state.get("error"):
            print(state["error"])
    return 1 if state.get("status") == "failed" else 0


def _open_run(a, args, root, env):
    """Choose the directory of this run, as the generated script would, and tell the script: a new one, or with
    --resume the run being continued. -> the directory. One named from outside (QWL_STATE_DIR) is left alone."""
    if os.environ.get("QWL_STATE_DIR"):
        return os.path.expandvars(os.environ["QWL_STATE_DIR"])
    try:
        run_dir, note = runs.run_open(root, a.doc["name"], run_fingerprint(a), resume=args.resume, only=args.task,
                                      force=args.force)
    except runs.RunChoice as e:
        raise QwlError(str(e)) from None
    if note and not args.quiet:
        print(note, file=sys.stderr)
    env.update(QWL_STATE_DIR=str(run_dir), QWL_RUN_ID=run_dir.name)
    return str(run_dir)


def _record(state_dir) -> dict:
    """What a run recorded about itself (run.json in its state directory); {} when there is none."""
    try:
        with open(os.path.join(state_dir, "run.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _summary(record, quiet, state_dir=None):
    """A few lines after a run about the run itself: its ID and where its record is, and the seed that repeats it."""
    if quiet:
        return
    if record.get("run_id") and state_dir:
        how = {"completed": "", "partial": "", "waiting": "  waiting for a job",
               "failed": "  failed: its record is kept, and --resume continues it",
               "interrupted": "  interrupted: --resume continues it"}.get(record.get("status"), "")
        print(f"run        {record['run_id']}  ({os.path.relpath(state_dir)}){how}", file=sys.stderr)
    if record.get("seed") is not None:
        said = {"document": "set by target.seed in the document",
                "--seed": "given with --seed"}.get(record.get("seed_from"))
        print(f"seed       {record['seed']}  ("
              + (said or f"chosen for this run; --seed {record['seed']} repeats it") + ")", file=sys.stderr)
    for line in report.expectation_summary(record.get("expectations")):     # what the workload said to expect
        print(line, file=sys.stderr)


def _run_slurm(a, args, outdir, circuits=None):
    """A workload for Slurm: submit its job files to this machine's scheduler, or to the stand-in, and wait."""
    from . import slurm_run

    extra = ["--" + flag.replace("_", "-") for flag in ("resume", "dry_run", "force", "detach") if getattr(args, flag)]
    if args.task:
        raise QwlError("--task runs one task in this process; a Slurm workload runs its tasks as jobs")
    env = dict(os.environ)
    env.setdefault("PYTHONWARNINGS", "ignore")
    if not args.verbose:
        env["QWL_BRIEF_ERRORS"] = "1"
    if args.seed is not None:                   # the jobs of one run share it through the environment
        env.update(QWL_SEED=str(args.seed), QWL_SEED_FROM="--seed")
    if extra and a.doc["runtime"].get("coupling", "tight") != "tight":
        raise QwlError(slurm_run.LOOSE_OPTIONS)
    state_dir = _open_run(a, args, slurm_run.state_root(a, outdir), env)
    _hand_over(circuits, outdir, env)
    try:
        result = slurm_run.run(a, outdir, state_dir, env, extra, write=write)
    except slurm_run.SlurmRunError as e:
        if getattr(e, "result", None):              # how each job ended, and what it used, also when one failed
            print(slurm_run.report(e.result), file=sys.stderr)
        _summary(_record(state_dir), args.quiet, state_dir)
        raise QwlError(str(e)) from None
    print(slurm_run.report(result), file=sys.stderr)
    _summary(_record(result["state_dir"]), args.quiet, result["state_dir"])
    if result["outputs"] is None:
        return 0
    if args.json or not sys.stdout.isatty():
        print(json.dumps(result["outputs"], indent=2))
    else:
        print(render(result["outputs"]))
    return 0


def _run(a, args):
    if args.seed is not None and not 0 <= args.seed < 2 ** 32:
        raise QwlError("--seed takes a whole number from 0 to 4294967295")
    if a.runtime not in ("client", "slurm"):
        raise QwlError(f"'qwl run' executes on this machine; this workload's runtime is '{a.runtime}'. "
                       "Use 'qwl compile' and submit the generated files.")
    circuits = _approved(a, args) if _uses_qpu_time(a, args) else None
    missing = _missing(a)
    if missing:
        raise QwlError("this workload needs packages that are not installed: " + ", ".join(missing)
                       + "\n  install them with:  pip install " + " ".join(f'"{m}{a.packages[m]}"' for m in missing))
    outdir = args.output or os.path.join(".qwl", "build", a.doc["name"])
    if a.runtime == "slurm":
        return _run_slurm(a, args, outdir, circuits)
    write(a, outdir)
    cmd = [sys.executable, os.path.join(outdir, "workload.py")]
    if args.task:
        cmd += ["--task", args.task]
    for flag in ("resume", "dry_run", "force", "detach"):
        if getattr(args, flag):
            cmd.append("--" + flag.replace("_", "-"))
    if args.seed is not None:
        cmd += ["--seed", str(args.seed)]
    env = dict(os.environ)
    env.setdefault("PYTHONWARNINGS", "ignore")
    if args.quiet:
        env["QWL_QUIET"] = "1"
    elif a.local and not args.verbose:      # a local run: no step-by-step log, but how a long loop is getting on
        env["QWL_QUIET"] = "progress"
    if not args.verbose:
        env["QWL_BRIEF_ERRORS"] = "1"
    rt = a.doc.get("runtime") or {}
    state_dir = _open_run(a, args, os.path.expandvars(rt.get("state_dir") or os.path.join(".qwl", a.doc["name"])), env)
    _hand_over(circuits, outdir, env)
    try:
        proc = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, text=True)
    except KeyboardInterrupt:                   # stopped by the person: what the run had done is on record
        record = _record(state_dir)
        _summary(dict(record, status="interrupted") if record.get("status") == "running" else record,
                 args.quiet, state_dir)
        return 130
    _summary(_record(state_dir), args.quiet, state_dir)
    if proc.returncode != 0:
        sys.stdout.write(proc.stdout)
        return proc.returncode
    text = proc.stdout.strip()
    if not text:
        return 0
    if args.json or not sys.stdout.isatty():
        print(text)
    else:
        try:
            print(render(json.loads(text)))
        except ValueError:
            print(text)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="qwl", description="Declarative workloads for Qiskit on IBM Quantum.")
    p.add_argument("--version", action="version", version=f"qwl {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="command")

    def common(sp):
        sp.add_argument("workload", help="workload document (.qwl.yaml)")
        sp.add_argument("-f", "--profile", action="append", default=[], metavar="FILE",
                        help="profile merged on top of the workload (repeatable)")
        sp.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="set a workload input")
        sp.add_argument("--backend", metavar="NAME", help="run on this IBM backend (or least_busy)")
        sp.add_argument("--simulator", metavar="KIND", help="ideal, aer, or a fake backend such as FakeManilaV2")
        return sp

    n = sub.add_parser("new", help="write a starter workload")
    n.add_argument("name", help="workload name; writes NAME.qwl.yaml")
    v = common(sub.add_parser("validate", help="check a workload without running anything"))
    pl = common(sub.add_parser("plan", help="show what would run, where, and in what order"))
    for sp in (v, pl):
        sp.add_argument("--json", action="store_true", help="machine-readable result, for programs and AI agents")
    v.add_argument("--static", action="store_true",
                   help="check what the document says and stop: circuits are not built and the classical side is "
                        "not checked (for an editor, or a machine that does not have the workload's own code); "
                        "the result has no approval code")
    refused = ("give the approval code although the latest simulator run of this workload failed what it says to "
               "expect ('expect'); without this a hardware plan has no approval code then")
    pl.add_argument("--allow-failed-expect", action="store_true", help=refused)
    d = common(sub.add_parser("draw", help="draw the workload's circuits"))
    d.add_argument("circuit", nargs="?", help="one circuit (default: all)")
    d.add_argument("--compiled", action="store_true", help="draw the circuit as compiled for the target")
    d.add_argument("--image", choices=["svg", "png"],
                   help="also save a picture of each circuit in this format, in the current directory")
    d.add_argument("--style", choices=["bw", "color"], default="bw",
                   help="the picture's style: black and white (default) or color")
    s = common(sub.add_parser("show", help="print the Qiskit code this workload becomes"))
    s.add_argument("--all", action="store_true", help="include the driver (ordering, state, recovery)")
    r = common(sub.add_parser("run", help="run on this machine"))
    r.add_argument("-o", "--output", help="where to write the generated files (default: .qwl/build/NAME)")
    r.add_argument("--task", help="run a single task")
    r.add_argument("--resume", nargs="?", const=True, default=False, metavar="RUN_ID",
                   help="continue an interrupted run: RUN_ID, or without one the latest run of this workload "
                        "and these inputs that did not finish")
    r.add_argument("--dry-run", action="store_true", help="price the quantum tasks instead of running them")
    r.add_argument("--detach", action="store_true",
                   help="on an IBM backend: submit, record the job ID and stop; collect later with --resume --detach")
    r.add_argument("--approve", metavar="CODE",
                   help="the approval code 'qwl plan' shows; needed to run on an IBM backend without a prompt")
    r.add_argument("--force", action="store_true",
                   help="with --resume: continue a run made from another version of the workload or other inputs; "
                        "without: start a new run although one is waiting for a job")
    r.add_argument("--seed", type=int, metavar="N",
                   help="the seed of this run; a run without one chooses a seed and records it, and --seed N "
                        "repeats that run exactly (a seed written in the document wins)")
    r.add_argument("--json", action="store_true", help="print outputs as JSON even on a terminal")
    r.add_argument("-q", "--quiet", action="store_true", help="no progress messages")
    r.add_argument("-v", "--verbose", action="store_true", help="progress messages for local runs too, and full tracebacks")
    sm = common(sub.add_parser("submit", help="submit to an IBM backend without waiting; 'qwl collect' fetches the result"))
    sm.add_argument("--approve", metavar="CODE", help="the approval code 'qwl plan' shows for this run")
    sm.add_argument("--template", metavar="CODE", help="run under an approved template instead of an approval code "
                                                       "(the inputs, the machine and the budget are checked against it)")
    sm.add_argument("--requester", metavar="NAME", help="with --template: who asked for the run, recorded in the "
                                                        "template's ledger and the run's record (not verified)")
    for sp in (r, sm):
        sp.add_argument("--allow-failed-expect", action="store_true",
                        help="at a terminal, where the plan is shown and a yes is asked for: " + refused)
    sm.add_argument("--json", action="store_true", help="machine-readable result")
    co = sub.add_parser("collect", help="where a run stands and its result; without a run, the recent runs: "
                                        "submitted ones and those 'qwl run' made in this directory")
    co.add_argument("run", nargs="?", help="a run ID from 'qwl submit' or 'qwl run' (default: list recent runs)")
    co.add_argument("--resume", action="store_true", help="continue a run that failed or was interrupted")
    co.add_argument("--steps", action="store_true",
                    help="add to the JSON each step a minimize task recorded: its parameters, value and job ID")
    co.add_argument("--json", action="store_true", help="machine-readable result")
    co.add_argument("--home", metavar="DIR", help="where runs are kept (default ~/.qwl/agent, or QWL_HOME)")
    sm.add_argument("--home", metavar="DIR", help="where runs are kept (default ~/.qwl/agent, or QWL_HOME)")
    ru = sub.add_parser("runs", help="look after the runs 'qwl run' keeps in this directory (.qwl/NAME/runs)")
    ru.add_argument("action", choices=["prune"], help="prune: remove finished runs; nothing is ever removed unasked")
    ru.add_argument("name", nargs="?", help="only the runs of this workload (default: every workload run from here)")
    ru.add_argument("--keep", type=int, metavar="N", help="keep the newest N runs of each workload, remove the rest")
    ru.add_argument("--older-than", metavar="AGE", help="remove runs that ended longer ago than this, e.g. 12h or 30d")
    ru.add_argument("--dry-run", action="store_true", help="only say what would be removed")
    c = common(sub.add_parser("compile", help="write the Qiskit script and deployment files"))
    c.add_argument("-o", "--output", default="build", help="output directory (default: build)")
    c.add_argument("--approve", metavar="CODE",
                   help="for a managed workflow that uses QPU time: the approval code 'qwl plan' shows. Without it "
                        "the generated deploy.py uploads the workflow but does not run it")
    dp = common(sub.add_parser("deploy", help="upload a workload as an IBM managed workflow and start it, without "
                                              "waiting; 'qwl collect' follows the run and fetches the result"))
    dp.add_argument("--approve", metavar="CODE",
                    help="the approval code 'qwl plan' shows; needed to run a workflow that uses QPU time")
    dp.add_argument("--no-run", action="store_true", help="upload only; needs no approval code")
    dp.add_argument("--standin", metavar="DIR",
                    help="deploy to the managed-workflow stand-in in DIR ('qwl managed-standin'), on this machine, "
                         "instead of IBM; 'qwl collect' then follows the run there")
    dp.add_argument("--allow-failed-expect", action="store_true",
                    help="at a terminal, where the plan is shown and a yes is asked for: " + refused)
    dp.add_argument("--json", action="store_true", help="machine-readable result")
    dp.add_argument("--home", metavar="DIR", help="where runs are kept (default ~/.qwl/agent, or QWL_HOME)")
    tp = sub.add_parser("template", help="approval templates: approve a workload once, for a range of inputs, a list "
                                         "of machines and a QPU budget")
    tsub = tp.add_subparsers(dest="action", required=True)
    tpl = tsub.add_parser("plan", help="show what approving a template would cover, and its code (nothing is approved)")
    tpl.add_argument("template", help="the template file (qwl_template: \"1\")")
    tpl.add_argument("--json", action="store_true", help="the plan as JSON")
    tap = tsub.add_parser("approve", help="approve a template: shows its plan, and a person types its code at a "
                                          "terminal (scripts and agents cannot approve one)")
    tap.add_argument("template", help="the template file")
    tls = tsub.add_parser("list", help="every approved template: state, expiry, machines and budget")
    tls.add_argument("--json", action="store_true")
    tsh = tsub.add_parser("show", help="one approved template, with its ledger")
    tsh.add_argument("code")
    tsh.add_argument("--json", action="store_true")
    trs = tsub.add_parser("resume", help="let runs start again under a template that suspended itself after runs "
                                         "failed their expectations; a person types its code at a terminal")
    trs.add_argument("code")
    trv = tsub.add_parser("revoke", help="stop an approved template now (not undone)")
    trv.add_argument("code")
    trv.add_argument("--cancel", action="store_true",
                     help="also stop the runs under it that are still going: their jobs queued or running at IBM "
                          "are cancelled (this asks IBM), and they submit nothing more")
    cs = sub.add_parser("course", help="courses for the companion: check a course's folder against the simulator")
    csub = cs.add_subparsers(dest="action", required=True)
    cck = csub.add_parser("check", help="check a course: its script is well formed, its workloads validate, and what "
                                        "it says a run shows is what the ideal simulator gives (contacts nobody)")
    cck.add_argument("folder", help="the course's folder: course.yaml and workloads/")
    cck.add_argument("--json", action="store_true", help="machine-readable result")
    cck.add_argument("--allow-code", action="store_true",
                     help="also check a course whose workloads name code or a program to run (compute, launch, "
                          "python): the check runs that code on this machine, so read it first")
    csub.add_parser("schema", help="print the JSON Schema of a course's script")
    sub.add_parser("schema", help="print the JSON Schema of the language")
    sub.add_parser("card", help="print the short language card (for people and for AI agents)")
    st = sub.add_parser("status", help="what is installed here and whether IBM credentials are set up (no secrets shown)")
    st.add_argument("--online", action="store_true",
                    help="also ask IBM, with questions that only read, for the plan of the instance and which services "
                         "the account can use (job service, dry runs, managed workflows, Functions catalog)")
    b = sub.add_parser("backends", help="list the IBM backends your account can use, least busy first")
    b.add_argument("--min-qubits", type=int, metavar="N", help="only machines with at least N qubits")
    b.add_argument("--json", action="store_true", help="machine-readable result")
    ss = sub.add_parser("slurm-standin", help="write sbatch, srun and friends that run Slurm job files on this machine")
    ss.add_argument("directory", help="where to put the commands and the job records")
    ss.add_argument("--qpu", metavar="NAMES", default="",
                    help="IBM backends, comma separated, that jobs may request with --qpu (they use QPU time)")
    ms = sub.add_parser("managed-standin",
                        help="write a qiskit_ibm_catalog that runs managed workflows (deploy.py) on this machine")
    ms.add_argument("directory", help="where to put the stand-in's libraries, workflows and jobs")
    ms.add_argument("--qpu", metavar="NAMES", default="",
                    help="IBM backends, comma separated, a job may use (QPU time; deploy.py still needs the approval "
                         "code of the plan). Without it, a job has no IBM credentials and reaches this machine only")
    ms.add_argument("--python", choices=("image", "current"), default="image",
                    help="image (default): jobs run with IBM's versions of the packages they use from IBM's image, "
                         "in a Python environment made once and kept; current: with this Python and its packages")
    m = sub.add_parser("mcp", help="serve QWL to AI agents over the Model Context Protocol (stdio)")
    m.add_argument("--allow-submit", action="store_true",
                   help="let agents submit to IBM QPUs (uses QPU time); off unless you turn it on")
    m.add_argument("--allow-templates", action="store_true",
                   help="let agents submit runs under approval templates a person approved here (uses QPU time "
                        "within each template's budget); off unless you turn it on, and not turned on by --allow-submit")
    m.add_argument("--allow-course-code", action="store_true",
                   help="let the course tools teach a course whose workloads name code or a program to run, which "
                        "teaching it runs on this machine; off unless you turn it on, having read that code")
    m.add_argument("--home", metavar="DIR", help="where agent workloads and runs are kept (default ~/.qwl/agent)")
    m.add_argument("--managed-standin", metavar="DIR",
                   help="let qwl_simulate run managed workflows on the managed-workflow stand-in in DIR ('qwl "
                        "managed-standin DIR', without --qpu), on this machine")
    for sp in (pl, c, dp):
        sp.add_argument("--wheelhouse", metavar="DIR",
                        help="managed workflows: take the wheels for what IBM's environment lacks from this folder "
                             "only, instead of PyPI (or set QWL_WHEELHOUSE)")
        sp.add_argument("--ignore-conflicts", action="store_true",
                        help="managed workflows: upload a package the workload's requires asks for although IBM's "
                             "environment has another version of it; the uploaded one is used in its place")
    args = p.parse_args(argv)
    if getattr(args, "wheelhouse", None):           # read where the wheels are worked out, here and in deploy
        os.environ["QWL_WHEELHOUSE"] = os.path.abspath(args.wheelhouse)
    if getattr(args, "ignore_conflicts", False):
        os.environ["QWL_IGNORE_CONFLICTS"] = "1"

    try:
        if args.cmd == "template":
            return _template(args)
        if args.cmd == "course":
            return _course(args)
        if args.cmd == "schema":
            print(json.dumps(export(), indent=2))
            return 0
        if args.cmd == "card":
            from . import agent

            print(agent.card(), end="")
            return 0
        if args.cmd == "status":
            from . import agent

            print(json.dumps(agent.status(server=False, online=args.online), indent=2))
            return 0
        if args.cmd == "backends":
            from . import agent

            try:
                found = agent.backends(min_qubits=args.min_qubits)["backends"]
            except agent.ToolError as e:
                raise QwlError(str(e)) from None
            if args.json:
                print(json.dumps({"backends": found}, indent=2))
            else:
                width = max([len(r["name"]) for r in found] + [7])
                print(f"{'backend':<{width}}  qubits  waiting  status")
                for r in found:
                    waiting = "?" if r["pending_jobs"] is None else r["pending_jobs"]
                    mark = "" if r.get("ready") else ("  (accepts jobs, may hold them)" if r["operational"]
                                                      else "  (not operational)")
                    print(f"{r['name']:<{width}}  {r['qubits'] or '?':>6}  {waiting:>7}  {r['status']}{mark}")
            return 0
        if args.cmd == "managed-standin":
            from . import managed_standin

            made = managed_standin.install(args.directory, [n.strip() for n in args.qpu.split(",") if n.strip()],
                                           python=args.python)
            print(f"wrote the {managed_standin.NAME} to {made['directory']}")
            if made["python"] == "image":
                print(f"jobs run with {made['image_python']} and IBM's versions of the packages they use from IBM's "
                      "image (made at a workflow's first job, and kept)")
            else:
                print("jobs run with this Python and its packages")
            if made["note"]:
                print("note: " + made["note"])
            if made["qpus"]:
                print(f"jobs may use {', '.join(made['qpus'])} with the key in QISKIT_IBM_TOKEN, and use QPU time; "
                      "deploy.py runs a workflow that does only with the approval code of its plan")
            else:
                print("jobs have no IBM credentials and reach this machine only: compile workflows for a simulator")
            print(f"this is a stand-in, not IBM's service. To use it:\n  export PYTHONPATH={made['lib']}:$PYTHONPATH"
                  "\n  python deploy.py")
            return 0
        if args.cmd == "slurm-standin":
            from . import standin

            made = standin.install(args.directory, [n.strip() for n in args.qpu.split(",") if n.strip()])
            print(f"wrote {', '.join(standin.PROGRAMS)} to {made['bin']}")
            if made["qpus_added"]:
                print(f"wrote {made['config']}: jobs that ask for --qpu={','.join(made['qpus_added'])} reach IBM "
                      "through QRMI with the key in QISKIT_IBM_TOKEN, and use QPU time. Nothing asks first.")
            print(f"this is a stand-in, not Slurm. To use it:\n  export PATH={made['bin']}:$PATH")
            return 0
        if args.cmd == "runs":
            import re

            if args.keep is None and args.older_than is None:
                raise QwlError("say what to remove: --keep N (all but the newest N runs of each workload) or "
                               "--older-than AGE (such as 30d). Nothing is removed without one of them.")
            if args.keep is not None and args.keep < 0:
                raise QwlError("--keep takes a number of runs, 0 or more")
            age = None
            if args.older_than is not None:
                m = re.fullmatch(r"(\d+)\s*([smhd])", args.older_than)
                if not m:
                    raise QwlError(f"--older-than takes an age such as 90s, 30m, 12h or 30d, not '{args.older_than}'")
                age = int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]
            roots = [r for r in runs.local_roots() if args.name in (None, r.name)]
            if not roots:
                raise QwlError("no runs are kept here" + (f" for a workload named '{args.name}'" if args.name else ""))
            for root in roots:
                for run_id in runs.prune(root, keep=args.keep, older_than=age, dry_run=args.dry_run):
                    print(("would remove " if args.dry_run else "removed ") + str(root / "runs" / run_id))
            return 0
        if args.cmd in ("submit", "collect", "deploy"):
            from . import agent

            if args.home:
                os.environ["QWL_HOME"] = args.home
            try:
                if args.cmd == "deploy":
                    a = _analyze(args)
                    if a.runtime != "managed_workflow":
                        raise QwlError("'qwl deploy' uploads and runs an IBM managed workflow: the workload needs "
                                       "runtime: {type: managed_workflow}. For a run on a backend from here, use "
                                       "'qwl submit' or 'qwl run'.")
                    args.dry_run, approval = False, None
                    if not args.no_run and _uses_qpu_time(a, args):     # the same check as 'qwl submit' makes
                        approval = _approved(a, args) or {"code": args.approve, "digests": {}}
                    return _show_run(agent.deploy(a, approval, run=not args.no_run, standin=args.standin), args.json)
                if args.cmd == "submit":
                    a = _analyze(args)
                    if a.access != "cloud":
                        raise QwlError("'qwl submit' is for IBM backends: name one with --backend. "
                                       "Simulators run at once with 'qwl run'.")
                    args.dry_run = False
                    if args.requester is not None and (not args.template or not args.requester.strip()
                                                       or len(args.requester) > 200):
                        raise QwlError("--requester is a short text (at most 200 characters), given with --template")
                    if args.template:
                        from . import templates

                        if args.approve:
                            raise QwlError("give an approval code or a template, not both")
                        return _show_run(templates.submit(args.template, a, dict(parse_sets(args.set)), agent.start,
                                                          requester=args.requester), args.json)
                    circuits = _approved(a, args)   # the same check as 'qwl run' and the qwl_submit tool
                    code = args.approve or report.approval_code(a)
                    return _show_run(agent.start(a, circuits, code), args.json)
                agent.ALLOW_SUBMIT = True           # the approval code was the gate when the run was submitted
                found = agent.collect(args.run, resume=args.resume)
                if args.steps and args.run and found.get("minimize"):
                    for task, listed in agent.steps(args.run).items():
                        if task in found["minimize"]:
                            found["minimize"][task]["steps"] = listed
                return _show_run(found, args.json)
            except agent.ToolError as e:
                raise QwlError(str(e)) from None
        if args.cmd == "mcp":
            from . import agent, mcp_server

            if args.home:
                os.environ["QWL_HOME"] = args.home
            if args.managed_standin:
                args.managed_standin = os.path.abspath(os.path.expanduser(args.managed_standin))
            try:
                mcp_server.serve(allow_submit=args.allow_submit, allow_templates=args.allow_templates,
                                 managed_standin=args.managed_standin, allow_course_code=args.allow_course_code)
            except agent.ToolError as e:
                raise QwlError(str(e)) from None
            return 0
        if args.cmd in ("validate", "plan") and args.json:
            from . import agent

            try:
                a = analyze(load(args.workload, profiles=args.profile, sets=parse_sets(args.set),
                                 backend=args.backend, simulator=args.simulator))
                if args.cmd == "plan" and a.ok:
                    out = agent.plan_of(a, allow_failed_expect=args.allow_failed_expect)
                elif args.cmd == "validate" and args.static:        # the document alone: nothing is built
                    out = report.invalid(a.errors) if not a.ok else {"valid": True, "errors": [],
                                                                     "notes": list(a.warnings), "name": a.doc["name"]}
                else:
                    out = agent.described(a)
            except QwlError as e:
                out = report.from_error(e)
            print(json.dumps(out, indent=2, default=str))
            return 0 if out["valid"] and "refused" not in out else 1
        if args.cmd == "new":
            path = args.name if args.name.endswith((".yaml", ".yml")) else f"{args.name}.qwl.yaml"
            name = os.path.basename(path).split(".")[0].lower().replace("_", "-")
            if os.path.exists(path):
                raise QwlError(f"{path} already exists")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(STARTER.format(file=path, name=name))
            print(f"wrote {path}\nnext:  qwl run {path}")
            return 0
        not_valid = None
        if args.cmd == "draw":      # a document that cannot be run yet is drawn where its circuits are sound
            from .agent import drawable

            a, not_valid = drawable(load(args.workload, profiles=args.profile, sets=parse_sets(args.set),
                                         backend=args.backend, simulator=args.simulator))
        else:
            a = _analyze(args, quiet=args.cmd in ("plan", "show"),
                         built=args.cmd == "validate" and not args.static)
        if args.cmd == "validate":
            print(f"{args.workload}: valid ({len(a.tasks)} task(s), {len(a.circuits)} circuit(s))")
        elif args.cmd == "plan":
            from . import agent

            planned = agent.plan_of(a, allow_failed_expect=args.allow_failed_expect)   # as the qwl_plan tool answers
            if not planned["valid"]:
                raise QwlError([f"{e['where']}: {e['message']}" if e["where"] else e["message"]
                                for e in planned["errors"]])
            print(planned["plan"], end="")
            if "refused" in planned:
                raise QwlError(planned["refused"])
            queue = planned.get("queue") or {}
            if queue.get("checked"):
                print(f"queue:     {queue['backend']}: {queue['pending_jobs']} job(s) waiting, status {queue['status']}"
                      + (f"\n           {queue['warning']}" if queue.get("warning") else ""))
            if a.access == "cloud":
                machine = planned.get("machine") or {}
                print("machine:   " + (f"every circuit was checked against {machine['backend']} and compiles for it"
                                       if machine.get("checked") else
                                       f"the circuits were not checked against the machine ({machine.get('reason')})"))
            if a.access == "cloud" and a.runtime == "managed_workflow":
                print(f"approval:  {planned['approval_code']}  (pass it to qwl deploy as --approve CODE)")
            elif a.access == "cloud" and a.runtime == "client":
                print(f"approval:  {planned['approval_code']}  (pass it to qwl submit or qwl run as --approve CODE)")
            elif a.access == "qrmi":
                print(f"approval:  {planned['approval_code']}  (pass it to qwl run as --approve CODE)")
        elif args.cmd == "show":
            code = generate(a)
            print(code if args.all else code[:code.index(DRIVER_MARK)].rstrip()
                  + "\n\n# (driver omitted; 'qwl show --all' prints it)")
        elif args.cmd == "draw":
            names = [args.circuit] if args.circuit else list(a.circuits)
            for name in names:
                if name not in a.circuits:
                    raise QwlError(f"no circuit named '{name}'; circuits are {sorted(a.circuits)}")
            mod = _module(a)
            for name in names:
                qc = mod._isa(name) if args.compiled else mod._circuit(name)
                print(f"{name}" + (" (compiled)" if args.compiled else ""))
                print(qc.draw(output="text", fold=100, idle_wires=not args.compiled))
                if args.image:
                    from .agent import save_picture
                    try:
                        saved = save_picture(qc, f"{name}{'-compiled' if args.compiled else ''}.{args.image}",
                                             args.style)
                        print(f"picture: {saved}")
                    except ImportError as e:
                        print(f"no picture: matplotlib and pylatexenc are needed ({e}); install qwl[ibm]")
                print()
            if not_valid:
                print("The circuits are drawn as written, but this document is not valid and cannot be run yet:",
                      file=sys.stderr)
                raise QwlError(not_valid)
        elif args.cmd == "compile":
            approval = None
            if a.runtime == "managed_workflow" and _uses_qpu_time(a, argparse.Namespace(dry_run=False)):
                if args.approve:                    # a bundle that may run: tied to the plan somebody approved
                    approval = _approved(a, args) or {"code": args.approve, "digests": {}}
                else:
                    print(f"note: this workflow uses QPU time on {a.doc['target'].get('backend')}. Compiled without "
                          "the approval code of its plan, deploy.py uploads it (--no-run) but does not run it, and "
                          "the uploaded workflow refuses to start if a program calls it. To run it: 'qwl deploy "
                          "--approve CODE', or compile again with --approve CODE.", file=sys.stderr)
            elif args.approve:
                raise QwlError("--approve is for a managed workflow that uses QPU time; this workload needs no code "
                               "to be compiled")
            for rel in write(a, args.output, approval=approval):
                print(os.path.join(args.output, rel))
        elif args.cmd == "run":
            return _run(a, args)
    except QwlError as e:
        for line in e.problems:
            print(f"error: {line}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
