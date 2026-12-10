"""The classical side of a workload is checked before any quantum task runs.

Both problems below used to pass ``validate`` and ``plan`` and surface only after the quantum task
had run: on hardware, after a queue wait and QPU time.
"""

import importlib.util
import json
import os
import pathlib
import subprocess
import sys

import pytest

from qwl import agent, cli, mcp_server, preflight
from qwl.cli import write
from qwl.loader import load
from qwl.validate import analyze

ROOT = pathlib.Path(__file__).resolve().parents[1]


def have(*mods):
    return all(importlib.util.find_spec(m) is not None for m in mods)


pytestmark = pytest.mark.skipif(not have("qiskit", "qiskit_aer"), reason="needs qiskit")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("QWL_SLURM_STANDIN", str(tmp_path / "standin"))
    monkeypatch.chdir(tmp_path)


WORKLOAD = """
qwl: "0.3"
name: pre
circuits:
  c:
    qubits: 1
    ops:
      - h: 0
      - measure_all
tasks:
  s: {sample: c, shots: 10}
  p: {compute: {python: "steps:post"}, args: {counts: "${tasks.s.counts}"}}
outputs: {n: "${tasks.p.result}"}
"""
STEPS = "def post(counts, scale=1):\n    return sum(counts.values()) * scale\n"


def made(tmp_path, text, steps=STEPS):
    (tmp_path / "steps.py").write_text(steps)
    path = tmp_path / "w.qwl.yaml"
    path.write_text(text)
    return path


def errors(path, **more):
    out = agent.validate(path=str(path), **more)
    return [f"{e['where']}: {e['message']}" for e in out.get("errors", [])]


def nothing_was_sampled(tmp_path):
    """The records of the runs that could not start: each failed before any task began."""
    runs = list((tmp_path / ".qwl" / "pre" / "runs").iterdir())
    events = [[json.loads(line)["event"] for line in (run_dir / "events.jsonl").read_text().splitlines()]
              for run_dir in runs]
    return bool(runs) and all(e == ["run_started", "run_failed"] for e in events) \
        and not [p for run_dir in runs for p in run_dir.glob("*.pkl")]


def test_a_package_the_workload_requires_is_missing(tmp_path, capsys):
    """Validate and plan passed; run sampled, then failed with ModuleNotFoundError."""
    path = made(tmp_path, WORKLOAD + 'requires: {python: {not-a-real-package-xyz: ""}}\n',
                "import not_a_real_package_xyz\n" + STEPS)
    found = errors(path)
    assert found[0] == "requires.python.not-a-real-package-xyz: not-a-real-package-xyz is not installed here"
    assert found[1].startswith("tasks.p: compute 'steps:post': module 'steps' cannot be imported "
                               "(ModuleNotFoundError: No module named 'not_a_real_package_xyz')")
    planned = agent.plan(path=str(path), backend="ibm_kingston")              # no plan to approve either
    assert planned["valid"] is False and "approval_code" not in planned
    assert cli.main(["run", str(path)]) == 1 and nothing_was_sampled(tmp_path)
    assert "failed: its record is kept" in capsys.readouterr().err
    script = tmp_path / "build" / "workload.py"
    write(analyze(load(path)), tmp_path / "build")                           # the script itself, as on a cluster
    proc = subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                          env=dict(os.environ, QWL_BRIEF_ERRORS="1", PYTHONWARNINGS="ignore"))
    assert proc.returncode != 0 and nothing_was_sampled(tmp_path)
    assert "cannot start: requires.python.not-a-real-package-xyz: not-a-real-package-xyz is not installed here" in proc.stderr
    assert "tasks.p: compute 'steps:post': module 'steps' cannot be imported" in proc.stderr
    assert "hint: install what this workload needs with  pip install -r requirements.txt" in proc.stderr
    assert "Traceback" not in proc.stderr


def test_a_misspelled_function_is_found_before_anything_runs(tmp_path, capsys):
    """Validate passed; run sampled, then failed with AttributeError."""
    path = made(tmp_path, WORKLOAD.replace("steps:post", "steps:psot"))
    assert errors(path) == ["tasks.p: compute 'steps:psot': module 'steps' has no 'psot'; did you mean 'post'?"]
    assert cli.main(["validate", str(path)]) == 1
    assert "error: tasks.p: compute 'steps:psot': module 'steps' has no 'psot'; did you mean 'post'?" in capsys.readouterr().err
    assert cli.main(["plan", str(path), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["errors"][0]["where"] == "tasks.p"
    for tool in ("qwl_validate", "qwl_plan"):                                # the tools say the same
        called = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": tool, "arguments": {"path": str(path)}}})["result"]["structuredContent"]
        assert called["valid"] is False and "has no 'psot'" in called["errors"][0]["message"], tool
    with pytest.raises(agent.ToolError, match="cannot start: tasks.p: compute 'steps:psot'.*has no 'psot'"):
        agent.simulate(path=str(path))                                       # a run stops before its first task
    script = tmp_path / "build" / "workload.py"
    write(analyze(load(path)), tmp_path / "build")
    proc = subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                          env=dict(os.environ, PYTHONWARNINGS="ignore"))
    assert proc.returncode != 0 and nothing_was_sampled(tmp_path)
    ready = subprocess.run([sys.executable, str(script), "--preflight"], capture_output=True, text=True)
    assert ready.returncode != 0 and "has no 'psot'" in ready.stderr


def test_arguments_have_to_fit_the_function(tmp_path):
    path = made(tmp_path, WORKLOAD.replace('args: {counts: "${tasks.s.counts}"}',
                                           'args: {count: "${tasks.s.counts}", scale: 2}'))
    (found,) = errors(path)
    assert found.startswith("tasks.p: compute 'steps:post': the arguments do not fit (")
    assert "It is given count, scale, and it is post(counts, scale=1)" in found
    path = made(tmp_path, WORKLOAD.replace('args: {counts: "${tasks.s.counts}"}', "args: {scale: 2}"))
    assert "missing a required argument: 'counts'" in errors(path)[0]
    assert errors(made(tmp_path, WORKLOAD)) == []                             # as written: nothing to report
    # A function that takes 'seed' is given one by the run (see the seed tests); that is not a misfit.
    assert errors(made(tmp_path, WORKLOAD, STEPS.replace("scale=1", "scale=1, seed=None"))) == []
    # Something that is not a function at all.
    assert "'TABLE' is not something that can be called" in errors(
        made(tmp_path, WORKLOAD.replace("steps:post", "steps:TABLE"), STEPS + "TABLE = {1: 2, 3: 4}\n"))[0]


def test_version_specifiers_are_checked(tmp_path, monkeypatch):
    from importlib import metadata

    have_ = metadata.version("pyyaml")
    path = made(tmp_path, WORKLOAD + 'requires: {python: {pyyaml: ">=99", numpy: ">=1.0", "jsonschema[format]": ""}}\n')
    assert errors(path) == [f"requires.python.pyyaml: pyyaml {have_} is installed, and the workload asks for >=99"]
    cases = [("2.3.1", ">=2.3", True), ("2.3.1", ">=2.4", False), ("2.3.1", ">=2,<3", True), ("2.3.1", "<2.3.1", False),
             ("2.3.1", "==2.3.*", True), ("2.4.0", "==2.3.*", False), ("2.3.1", "~=2.2", True), ("3.0", "~=2.2", False),
             ("2.3.1", "!=2.3.1", False), ("1.0", "", True)]
    for found, spec, fits in cases:
        assert preflight.version_fits(found, spec) is fits or (spec == "" and preflight.version_fits(found, spec) in (True, None))
    monkeypatch.setitem(sys.modules, "packaging.specifiers", None)           # a machine without 'packaging'
    for found, spec, fits in cases[:-1]:
        assert preflight.version_fits(found, spec) is fits, (found, spec)
    assert preflight.version_fits("2.3.1", "roughly two") is None            # cannot be told: not reported


def test_circuit_and_observable_code_and_programs_are_checked_too(tmp_path):
    text = """
qwl: "0.3"
name: pre
circuits:
  c: {python: "steps:circuit", args: {qubits: 1}}
observables:
  z: {python: "steps:observable"}
tasks:
  e: {estimate: c, observables: [z]}
  go: {launch: [no-such-solver-binary, "${tasks.e.values.z}"]}
"""
    steps = ("import qiskit\nfrom qiskit.quantum_info import SparsePauliOp\n\n\n"
             "def circuit(qubits):\n    return qiskit.QuantumCircuit(qubits)\n\n\n"
             "def observables():\n    return SparsePauliOp('Z')\n")
    path = made(tmp_path, text, steps)
    assert errors(path) == ["observables.z: python 'steps:observable': module 'steps' has no 'observable'; "
                            "did you mean 'observables'?"]
    # A program that is not there yet is a note: the run looks for it at its start, before any task, as it did.
    noted = agent.validate(path=str(made(tmp_path, text.replace("steps:observable", "steps:observables"), steps)))
    assert noted["valid"] and any("tasks.go: program 'no-such-solver-binary' was not found here" in n for n in noted["notes"])
    path = made(tmp_path, text.replace("steps:circuit", "steps:circiut").replace("steps:observable", "steps:observables")
                .replace("no-such-solver-binary", "python"), steps)
    assert errors(path) == ["circuits.c: could not be built: AttributeError: module 'steps' has no attribute 'circiut'"]
    write(analyze(load(path)), tmp_path / "build")                            # and the script checks it at its start
    proc = subprocess.run([sys.executable, str(tmp_path / "build" / "workload.py"), "--preflight"],
                          capture_output=True, text=True)
    assert "cannot start: circuits.c: python 'steps:circiut': module 'steps' has no 'circiut'; did you mean 'circuit'?" \
        in proc.stderr
    good = made(tmp_path, text.replace("steps:observable", "steps:observables").replace("no-such-solver-binary", "python"), steps)
    write(analyze(load(good)), tmp_path / "build")
    ready = subprocess.run([sys.executable, str(tmp_path / "build" / "workload.py"), "--preflight"],
                           capture_output=True, text=True)
    assert ready.returncode == 0 and "preflight: ready (3 package(s), 2 function(s), 1 program(s) checked)" in ready.stderr
    assert not (tmp_path / ".qwl").exists()                                   # a check, not a run


SLURM = WORKLOAD.replace("steps:post", "steps:psot") + "runtime: {type: slurm, coupling: loose}\n"


def test_slurm_jobs_wait_for_a_preflight_job_in_their_own_environment(tmp_path, capsys):
    """Where the classical side runs elsewhere, this machine's findings are notes; the jobs' own check is what stops them."""
    import shutil

    if shutil.which("sbatch"):
        pytest.skip("this checks the stand-in, for a machine without Slurm")
    path = made(tmp_path, SLURM)
    checked = agent.validate(path=str(path))
    assert checked["valid"] is True                                           # the cluster may have what this machine lacks
    (note,) = [n for n in checked["notes"] if "psot" in n]
    assert "tasks.p: compute 'steps:psot': module 'steps' has no 'psot'" in note
    assert "on this machine; the jobs check again where they run, before any task" in note
    a = analyze(load(path))
    files = write(a, tmp_path / "build")
    assert "qwl-preflight.sbatch" in files
    job = (tmp_path / "build" / "qwl-preflight.sbatch").read_text()
    assert "#SBATCH --job-name=pre-preflight" in job and "python workload.py --preflight" in job
    submit = (tmp_path / "build" / "submit.sh").read_text()
    assert "jid_s=$(sbatch --parsable --dependency=afterok:${jid__preflight} s.sbatch)" in submit
    assert "jid_p=$(sbatch --parsable --dependency=afterok:${jid__preflight}:${jid_s} p.sbatch)" in submit

    with pytest.raises(agent.ToolError, match="cannot start: tasks.p: compute 'steps:psot'.*has no 'psot'"):
        agent.simulate(path=str(path))                                        # the stand-in runs the preflight job too
    jobs = sorted((tmp_path / "standin" / "jobs").iterdir(), key=lambda p: int(p.name))
    states = [json.loads((j / "job.json").read_text()) for j in jobs]
    assert [(j["name"], j["state"], j["started"] is not None) for j in states] == [
        ("pre-preflight", "FAILED", True), ("pre-s", "PENDING", False), ("pre-p", "PENDING", False)]
    assert {j["reason"] for j in states[1:]} == {"DependencyNeverSatisfied"}              # no task's job was started
    (run_dir,) = (agent.home() / "runs").iterdir()
    assert not list((run_dir / "state").glob("*.pkl"))                        # so nothing was sampled

    fixed = made(tmp_path, SLURM.replace("psot", "post"))
    out = agent.simulate(path=str(fixed))
    assert [(j["task"], j["state"]) for j in out["slurm"]["jobs"]] == [
        ("preflight", "COMPLETED"), ("s", "COMPLETED"), ("p", "COMPLETED")]
    assert out["outputs"] == {"n": 10}
    # One job for the whole workload: the script checks everything at its start, before the first task.
    tight = made(tmp_path, SLURM.replace("coupling: loose", "coupling: tight"))
    with pytest.raises(agent.ToolError, match="cannot start: tasks.p"):
        agent.simulate(path=str(tight))
