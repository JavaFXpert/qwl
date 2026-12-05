"""The approval code covers what actually runs, and a plan checks the circuits against the machine.

Nothing here contacts IBM Quantum: the machine is a Qiskit ``Target`` made here, behind a stand-in service.
"""

import hashlib
import importlib.util
import json
import os
import pathlib
import pickle
import subprocess
import sys

import pytest

from qwl import agent, build, cli, ibm, mcp_server, report
from qwl.loader import load
from qwl.validate import analyze

ROOT = pathlib.Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
BELL = (EX / "01-bell.qwl.yaml").read_text()


def have(*mods):
    return all(importlib.util.find_spec(m) is not None for m in mods)


pytestmark = pytest.mark.skipif(not have("qiskit", "qiskit_aer"), reason="building circuits needs qiskit")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", False)


FROM_PYTHON = """
qwl: "0.3"
name: fitted
circuits:
  lucj: {python: "ansatz:build", args: {qubits: 2}}
  fixed: {qasm_file: fixed.qasm}
tasks:
  s: {sample: [lucj, fixed], shots: 100}
  post: {compute: {python: "steps:total"}, args: {counts: "${tasks.s.counts[0]}"}}
outputs: {shots: "${tasks.post.result}"}
"""
ANSATZ = """
import json
import pathlib

import qiskit


def build(qubits):
    angle = json.loads((pathlib.Path(__file__).parent / "fit.json").read_text())["angle"]
    qc = qiskit.QuantumCircuit(qubits)
    qc.ry(angle, 0)
    qc.cx(0, 1)
    qc.measure_all()
    return qc
"""
QASM = 'OPENQASM 3.0; include "stdgates.inc"; qubit[2] q; bit[2] c; h q[0]; cx q[0], q[1]; c = measure q;\n'
STEPS = "def total(counts):\n    return sum(counts.values())\n"


@pytest.fixture
def fitted(tmp_path):
    """A workload whose circuit is built by a Python function from a parameter file."""
    folder = tmp_path / "fitted"
    folder.mkdir()
    (folder / "fitted.qwl.yaml").write_text(FROM_PYTHON)
    (folder / "ansatz.py").write_text(ANSATZ)
    (folder / "fit.json").write_text('{"angle": 0.3}')
    (folder / "fixed.qasm").write_text(QASM)
    (folder / "steps.py").write_text(STEPS)
    return folder / "fitted.qwl.yaml"


def code(path, **more):
    out = agent.validate(path=str(path), **more)
    assert out["valid"], out
    return out["approval_code"]


# ------------------------------------------------------- what the code covers
def test_the_approval_code_changes_when_what_would_run_changes(fitted, capsys):
    """It used to cover the YAML alone: the circuit a function builds, and the files, could change under it."""
    folder = fitted.parent
    first = code(fitted, backend="ibm_kingston")
    assert code(fitted, backend="ibm_kingston") == first                          # stable while nothing changes
    assert cli.main(["validate", str(fitted), "--json", "--backend", "ibm_kingston"]) == 0
    assert json.loads(capsys.readouterr().out)["approval_code"] == first        # the command line and the tool agree

    (folder / "fit.json").write_text('{"angle": 0.4}')                            # a data file the function reads
    data = code(fitted, backend="ibm_kingston")
    (folder / "ansatz.py").write_text(ANSATZ.replace("qc.cx(0, 1)", "qc.cz(0, 1)"))    # the function itself
    module = code(fitted, backend="ibm_kingston")
    (folder / "fixed.qasm").write_text(QASM.replace("h q[0]", "x q[0]"))          # an OpenQASM file
    qasm = code(fitted, backend="ibm_kingston")
    (folder / "steps.py").write_text(STEPS.replace("sum(", "max("))               # the code of a compute step
    compute = code(fitted, backend="ibm_kingston")
    assert len({first, data, module, qasm, compute}) == 5
    (folder / "ansatz.py").write_text(ANSATZ.replace("qc.cx(0, 1)", "qc.cz(0, 1)") + "\n# a comment\n")
    assert code(fitted, backend="ibm_kingston") != compute                        # the source is covered, not only its effect

    a = analyze(load(fitted, backend="ibm_kingston"))
    files = report.files_of(a)
    assert set(files) == {"fixed.qasm", "python:ansatz", "python:steps"}
    assert files["fixed.qasm"] == hashlib.sha256((folder / "fixed.qasm").read_bytes()).hexdigest()
    built = build.ensure(a)
    assert built["built"] and set(built["circuits"]) == {"lucj", "fixed"}
    assert built["circuits"]["lucj"]["form"] == "openqasm3" and len(built["circuits"]["lucj"]["sha256"]) == 64
    assert pickle.loads(pathlib.Path(built["file"]).read_bytes())["lucj"].num_qubits == 2      # the circuits are kept


def test_the_code_tells_apart_circuits_that_differ_by_a_hair(fitted):
    """Qiskit's exporter writes an angle within about 1e-9 of a fraction of pi as that fraction, and leaves the
    global phase out. Two circuits that differed only so had the same code."""
    import math

    import qiskit

    (fitted.parent / "fit.json").write_text(json.dumps({"angle": math.pi / 2}))
    exact = code(fitted, backend="ibm_kingston")
    (fitted.parent / "fit.json").write_text(json.dumps({"angle": math.pi / 2 + 1e-9}))
    assert code(fitted, backend="ibm_kingston") != exact                 # the document and the module are the same

    def rz(angle, phase=0.0):
        qc = qiskit.QuantumCircuit(1, global_phase=phase)
        qc.rz(angle, 0)
        return build.canonical(qc)[0]

    assert rz(math.pi / 2) != rz(math.pi / 2 + 1e-9) != rz(math.pi / 2 + 2e-9)
    assert "rz(1.5707963267948966) q[0];" in rz(math.pi / 2) and "pi" not in rz(math.pi / 2)   # written in full
    assert rz(0.3) != rz(0.3, phase=1.0) and rz(0.3).endswith("// global phase: 0.0\n")
    theta = qiskit.circuit.Parameter("theta")
    assert rz(theta + math.pi / 2) != rz(theta + math.pi / 2 + 1e-9)     # inside an expression too
    assert rz(0.3) == rz(0.3)


def test_what_else_a_workload_names_is_covered_too(tmp_path):
    (tmp_path / "solve.py").write_text("print(1)\n")
    (tmp_path / "h.json").write_text('{"num_qubits": 1, "terms": [["Z", [0], 1.0]]}')
    (tmp_path / "w.yaml").write_text("""
qwl: "0.3"
name: named
circuits:
  c:
    qubits: 1
    ops:
      - h: 0
observables:
  z: {file: h.json}
  lib: {python: "qiskit.quantum_info:SparsePauliOp", args: {data: "Z"}}
tasks:
  e: {estimate: c, observables: [z]}
  go: {launch: [python, solve.py, "${tasks.e.values.z}", --flag]}
""")
    a = analyze(load(tmp_path / "w.yaml"))
    assert a.ok, a.errors
    files = report.files_of(a)
    assert set(files) == {"h.json", "solve.py", "python:qiskit.quantum_info"}
    assert files["python:qiskit.quantum_info"].startswith("installed qiskit ")     # an installed package: its version
    before = report.approval_code(a)
    (tmp_path / "solve.py").write_text("print(2)\n")                               # the script a launch task starts
    assert report.approval_code(analyze(load(tmp_path / "w.yaml"))) != before
    os.remove(tmp_path / "h.json")
    assert report.files_of(analyze(load(tmp_path / "w.yaml")))["h.json"] == "missing"


def test_the_canonical_form_is_the_same_in_every_process_and_tells_circuits_apart(tmp_path):
    """Why OpenQASM 3 and not QPY: Qiskit writes random identifiers into QPY, so its bytes differ from process to process."""
    script = tmp_path / "forms.py"
    script.write_text("""
import io, hashlib, json
import qiskit
from qiskit import qpy
from qiskit.circuit import Parameter, ParameterVector
from qwl.build import canonical
theta, phi = Parameter("theta"), ParameterVector("phi", 2)
qc = qiskit.QuantumCircuit(2, 2)
qc.ry(2 * theta, 0); qc.rz(phi[0] + phi[1], 1); qc.cx(0, 1); qc.measure([0, 1], [0, 1])
with qc.if_test((qc.clbits[0], 1)):
    qc.x(1)
buffer = io.BytesIO(); qpy.dump(qc, buffer)
text, form = canonical(qc)
print(json.dumps({"qpy": hashlib.sha256(buffer.getvalue()).hexdigest(), "canonical": text, "form": form}))
""")
    one, two = (json.loads(subprocess.run([sys.executable, str(script)], capture_output=True, text=True, check=True,
                                          env=dict(os.environ, PYTHONWARNINGS="ignore")).stdout) for _ in range(2))
    assert one["canonical"] == two["canonical"] and one["form"] == "openqasm3" and one["qpy"] != two["qpy"]
    assert "ry(2*theta) q[0];" in one["canonical"] and "if (c[0])" in one["canonical"]

    import qiskit

    a, b = qiskit.QuantumCircuit(2), qiskit.QuantumCircuit(2)
    a.cx(0, 1)
    b.cx(1, 0)
    assert build.canonical(a)[0] != build.canonical(b)[0]
    listing = build._listing(a)                                           # the fallback names every operation too
    assert json.loads(listing)["ops"] == [{"op": "cx", "qubits": [0, 1], "clbits": [], "params": []}]
    assert listing != build._listing(b)
    if have("samplomatic"):                                               # boxes with annotations are covered as well
        import samplomatic

        boxed = [qiskit.QuantumCircuit(2) for _ in range(2)]
        for qc, group in zip(boxed, ("pauli", "local_c1")):
            with qc.box(annotations=[samplomatic.Twirl(group=group)]):
                qc.cx(0, 1)
        texts = [build.canonical(qc) for qc in boxed]
        assert texts[0][1] == "openqasm3" and texts[0][0] != texts[1][0] and "group='pauli'" in texts[0][0]


# -------------------------------------------- a circuit that changes between builds
UNSTABLE = """
import os

import qiskit


def build(qubits):
    qc = qiskit.QuantumCircuit(qubits)
    qc.ry((os.getpid() % 997) / 997, 0)       # the same within one process, another in the next: as a fit that
    qc.cx(0, 1)                               # starts from a random point behaves
    qc.measure_all()
    return qc
"""


def test_a_circuit_that_changes_from_one_build_to_the_next_is_flagged(fitted, capsys):
    (fitted.parent / "ansatz.py").write_text(UNSTABLE)
    on_hardware = agent.validate(path=str(fitted), backend="ibm_kingston")
    assert on_hardware["valid"] is False and "approval_code" not in on_hardware
    (error,) = on_hardware["errors"]
    assert error["where"] == "circuits.lucj" and "circuit 'lucj' changes from one build to the next" in error["message"]
    assert "Freeze its parameters" in error["message"]
    assert agent.plan(path=str(fitted), backend="ibm_kingston")["valid"] is False     # no plan to approve
    simulated = agent.validate(path=str(fitted))                                      # on a simulator: a note
    assert simulated["valid"] is True
    assert any("changes from one build to the next" in note for note in simulated["notes"])
    assert cli.main(["validate", str(fitted), "--backend", "ibm_kingston"]) == 1
    assert "error: circuits.lucj: circuit 'lucj' changes from one build to the next" in capsys.readouterr().err
    with pytest.raises(agent.ToolError, match="does not match"):                      # and nothing to submit with
        agent.ALLOW_SUBMIT = True
        agent.submit(path=str(fitted), backend="ibm_kingston", approval_code="0" * 12)


def test_a_circuit_that_cannot_be_built_is_a_validation_error(fitted):
    (fitted.parent / "fit.json").write_text("{}")
    out = agent.validate(path=str(fitted))
    assert out["valid"] is False
    assert out["errors"] == [{"where": "circuits.lucj", "message": "could not be built: KeyError: 'angle'"}]
    (fitted.parent / "fit.json").write_text('{"angle": 0.3}')
    (fitted.parent / "fixed.qasm").write_text("OPENQASM 3.0; this is not a program;")
    out = agent.validate(path=str(fitted))
    assert [e["where"] for e in out["errors"]] == ["circuits.fixed"] and "could not be built" in out["errors"][0]["message"]


# ----------------------------------------------------- the plan and the machine
class _Status:
    operational, pending_jobs, status_msg = True, 4, "active"


class _Machine:
    """A backend whose Target a test chooses: by default 5 qubits, with 'if' and without loops, like IBM's."""

    def __init__(self, name="ibm_small", qubits=5, control_flow=("if_else",)):
        from qiskit.circuit import IfElseOp
        from qiskit.providers.fake_provider import GenericBackendV2

        self._inner = GenericBackendV2(num_qubits=qubits, seed=1)
        self.name, self.num_qubits, self.target = name, qubits, self._inner.target
        if "if_else" in control_flow:
            self.target.add_instruction(IfElseOp, name="if_else")

    def status(self):
        return _Status()

    def __getattr__(self, name):
        return getattr(self._inner, name)


class _Service:
    def __init__(self, machine):
        self.machine, self.asked = machine, []

    def backend(self, name, **options):
        self.asked.append((name, options))
        return self.machine

    def backends(self, **filters):
        return [self.machine]


@pytest.fixture
def machine(monkeypatch):
    """Stand in for IBM where a plan asks about a backend: the same code as qwl.ibm runs, in this process."""
    service = _Service(_Machine())
    monkeypatch.setattr(agent, "account_configured", lambda: True)
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "stand-in-key-for-this-test")

    def ask(arguments, timeout=90):
        return ibm.answer(service, dict(zip(arguments[0::2], arguments[1::2])))["backends"]

    monkeypatch.setattr(agent, "_ask_ibm", ask)
    return service


LOOP = """
qwl: "0.3"
name: loop
circuits:
  rounds:
    qubits: 2
    ops:
      - h: 0
      - for: 3
        do:
          - sx: 0
      - cx: [0, 1]
      - measure_all
tasks:
  s: {sample: rounds, shots: 100}
outputs: {h: "${tasks.s.counts}"}
"""
LOOP_QASM = LOOP.split("circuits:")[0] + """circuits:
  rounds:
    qasm3: |
      OPENQASM 3.0;
      include "stdgates.inc";
      qubit[2] q;
      bit[2] c;
      h q[0];
      for int i in [0:2] { sx q[0]; }
      cx q[0], q[1];
      c = measure q;
""" + "tasks:" + LOOP.split("tasks:")[1]


@pytest.mark.parametrize("text", [LOOP, LOOP_QASM], ids=["written as ops", "written in OpenQASM 3"])
def test_a_for_loop_is_a_plan_error_on_a_machine_that_has_none(machine, text, tmp_path, capsys):
    """It validated, ran on the ideal simulator, and planned for hardware with no notes; only a dry run caught it."""
    assert agent.validate(document=text)["valid"] and agent.simulate(document=text)["ok"]
    out = agent.plan(document=text, backend="ibm_small")
    assert out["valid"] is False and "approval_code" not in out and "plan" not in out
    assert out["errors"] == [{"where": "circuits.rounds", "message":
                              "circuit 'rounds' uses a 'for' loop (for_loop), which ibm_small does not support"}]
    assert out["queue"]["pending_jobs"] == 4 and out["machine"]["checked"] is True        # one question, both answers
    assert len(machine.asked) == 1
    path = tmp_path / "loop.qwl.yaml"
    path.write_text(text)
    assert cli.main(["plan", str(path), "--backend", "ibm_small"]) == 1                   # the same on the command line
    said = capsys.readouterr()
    assert "error: circuits.rounds: circuit 'rounds' uses a 'for' loop (for_loop)" in said.err
    assert "approval" not in said.out
    assert cli.main(["plan", str(path), "--backend", "ibm_small", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["errors"] == out["errors"]
    called = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "qwl_plan", "arguments": {"document": text, "backend": "ibm_small"}}})["result"]["structuredContent"]
    assert called["errors"] == out["errors"]                                              # and through the MCP tool

    machine.machine = _Machine(control_flow=("if_else", "for_loop"))                      # a machine that has loops
    machine.machine.target.add_instruction(__import__("qiskit").circuit.ForLoopOp, name="for_loop")
    assert agent.plan(document=text, backend="ibm_small")["valid"] is True


def test_a_plan_says_how_large_each_circuit_is_before_and_after_compiling(machine, capsys, tmp_path):
    out = agent.plan(document=BELL, backend="ibm_small")
    assert out["valid"] and out["machine"] == {"checked": True, "backend": "ibm_small", "circuits": {
        "bell": {"errors": [], "compiled": out["machine"]["circuits"]["bell"]["compiled"]}}}
    details = out["circuit_details"]["bell"]
    assert (details["qubits"], details["two_qubit_gates"], details["depth"]) == (2, 1, 3)
    assert details["compiled"]["two_qubit_gates"] == 1 and details["compiled"]["qubits_used"] == 2
    assert details["compiled"]["depth"] >= 3 and len(details["sha256"]) == 64
    assert "circuits, as built:" in out["plan"] and "bell   2 qubits, 1 two-qubit gate, depth 3" in out["plan"]
    assert "compiled for ibm_small: 2 qubits, 1 two-qubit gate, depth" in out["plan"]
    path = tmp_path / "bell.qwl.yaml"
    path.write_text(BELL)
    assert cli.main(["plan", str(path), "--backend", "ibm_small"]) == 0
    said = capsys.readouterr().out
    assert "compiled for ibm_small" in said and "queue:     ibm_small: 4 job(s) waiting" in said
    assert "machine:   every circuit was checked against ibm_small" in said
    assert f"approval:  {out['approval_code']}" in said

    wide = BELL.replace("qubits: 2", "qubits: 7")                         # more qubits than the machine has
    refused = agent.plan(document=wide, backend="ibm_small")
    assert refused["valid"] is False
    assert refused["errors"][0]["message"] == "circuit 'bell' needs 7 qubits, and ibm_small has 5"

    on_a_simulator = agent.plan(document=BELL)                            # no machine: the size as written
    assert on_a_simulator["circuit_details"]["bell"]["depth"] == 3 and "compiled" not in on_a_simulator["circuit_details"]["bell"]
    assert "machine" not in on_a_simulator and "queue" not in on_a_simulator
    if have("qiskit_ibm_runtime"):
        fake = agent.plan(document=BELL, simulator="FakeManilaV2")       # a simulated device: compiled for it here
        assert fake["circuit_details"]["bell"]["compiled"]["two_qubit_gates"] == 1
        assert "compiled for FakeManilaV2: 2 qubits" in fake["plan"]


def test_a_plan_that_cannot_reach_the_machine_says_so_and_still_names_loops(monkeypatch):
    out = agent.plan(document=LOOP, backend="ibm_kingston")              # no account here: nothing is contacted
    assert out["valid"] and out["machine"] == {"checked": False, "reason": "no IBM Quantum account is set up where QWL runs"}
    (note,) = [n for n in out["notes"] if "for_loop" in n]
    assert "circuits.rounds: uses for_loop, which IBM machines generally refuse" in note
    assert "not checked against ibm_kingston" in note and note in out["plan"]
    assert not [n for n in agent.plan(document=BELL, backend="ibm_kingston")["notes"] if "generally refuse" in n]


def test_the_machine_check_itself():
    """qwl.ibm, as its own process runs it: the row of a backend carries what the machine makes of each circuit."""
    import qiskit

    loop, plain, wide = qiskit.QuantumCircuit(2, 2), qiskit.QuantumCircuit(2, 2), qiskit.QuantumCircuit(9)
    with loop.for_loop(range(2)):
        loop.sx(0)
    with loop.while_loop((loop.clbits[0], 0)):
        loop.x(0)
        loop.measure(0, 0)
    plain.h(0)
    plain.cx(0, 1)
    with plain.if_test((plain.clbits[0], 1)):
        plain.x(1)
    backend = _Machine()
    assert build.target_problems(loop, backend.target, "ibm_small") == [
        "uses a 'for' loop (for_loop), which ibm_small does not support",
        "uses a 'while' loop (while_loop), which ibm_small does not support"]
    assert build.target_problems(plain, backend.target) == []
    assert build.target_problems(wide, backend.target, "ibm_small") == ["needs 9 qubits, and ibm_small has 5"]
    assert build.target_problems(plain, _Machine(control_flow=()).target, "old") == [
        "uses an 'if' (if_else), which old does not support"]
    found = build.compile_for(plain, backend, {"optimization_level": 1, "seed_transpiler": 3}, "ibm_small")
    assert found["errors"] == [] and found["compiled"]["two_qubit_gates"] >= 1
    assert set(found["compiled"]["operations"]) <= set(backend.target.operation_names) | {"barrier"}
    assert build.stats(plain) == {"qubits": 2, "qubits_used": 2, "clbits": 2, "two_qubit_gates": 1, "depth": 3,
                                  "operations": {"h": 1, "cx": 1, "if_else": 1, "x": 1}}


# ------------------------------------------------ the approved circuits are the ones sent
def submitted(monkeypatch):
    """Let a submission go as far as starting the script, and record it instead of starting it."""
    started = []
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", True)
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "stand-in-key-for-this-test")

    def launch(run_dir, record, extra):
        record["pid"] = None
        (run_dir / "run.json").write_text(json.dumps(record))
        started.append((run_dir, record, extra))

    def nobody(arguments, timeout=90):
        raise agent.ToolError("IBM is not asked in this test")

    monkeypatch.setattr(agent, "_launch", launch)
    monkeypatch.setattr(agent, "_ask_ibm", nobody)
    return started


@pytest.mark.skipif(not have("qiskit_ibm_runtime"), reason="qiskit-ibm-runtime not installed")
def test_a_submission_sends_the_circuits_of_the_plan_and_refuses_any_others(fitted, monkeypatch):
    started = submitted(monkeypatch)
    folder = fitted.parent
    planned = agent.plan(path=str(fitted), backend="ibm_kingston")
    code_ = planned["approval_code"]
    store = agent.home() / "plans" / code_
    manifest = json.loads((store / "plan.json").read_text())
    assert manifest["circuits"] == {n: d["sha256"] for n, d in planned["circuit_details"].items()}
    assert "token" not in json.dumps(manifest).lower() and "stand-in-key" not in (store / "plan.json").read_text()

    # The data the function reads changes after the plan. The run is given the circuits that were planned.
    (folder / "fit.json").write_text('{"angle": 1.5}')
    out = agent.submit(path=str(fitted), backend="ibm_kingston", approval_code=code_)
    (run_dir, record, extra), = started
    kept = pathlib.Path(record["circuits"]["file"])
    assert kept == run_dir / "build" / "circuits.pkl" and kept.read_bytes() == (store / "circuits.pkl").read_bytes()
    assert record["circuits"]["sha256"] == manifest["file_sha256"] == hashlib.sha256(kept.read_bytes()).hexdigest()
    assert record["approval_code"] == code_ and out["run_id"] == run_dir.name
    sent = pickle.loads(kept.read_bytes())["lucj"]
    assert abs(float(sent.data[0].operation.params[0]) - 0.3) < 1e-12              # the planned angle, not 1.5

    # Without the saved plan the circuits are built again, and they are no longer the approved ones: refused.
    os.rename(store, store.with_name("moved-away"))
    with pytest.raises(agent.ToolError, match="approval_code does not match.*or the circuits it builds"):
        agent.submit(path=str(fitted), backend="ibm_kingston", approval_code=code_)
    (folder / "fit.json").write_text('{"angle": 0.3}')                             # as planned again: accepted
    agent.submit(path=str(fitted), backend="ibm_kingston", approval_code=code_)
    assert len(started) == 2 and started[1][1]["circuits"]["from"] == "built for this run"
    os.rename(store.with_name("moved-away"), store)

    # Saved circuits that are not the ones the plan described are refused, whatever the file beside them says.
    import qiskit

    other = qiskit.QuantumCircuit(2)
    other.x(0)
    other.measure_all()
    swapped = pickle.dumps({**pickle.loads((store / "circuits.pkl").read_bytes()), "lucj": other})
    (store / "circuits.pkl").write_bytes(swapped)
    with pytest.raises(agent.ToolError, match="no longer the ones the plan described"):
        agent.submit(path=str(fitted), backend="ibm_kingston", approval_code=code_)
    (store / "plan.json").write_text(json.dumps(dict(manifest, file_sha256=hashlib.sha256(swapped).hexdigest())))
    with pytest.raises(agent.ToolError, match=r"no longer the ones the plan described \(lucj\)"):
        agent.submit(path=str(fitted), backend="ibm_kingston", approval_code=code_)
    # A file the workload names changed after the plan: the code no longer covers this run.
    (store / "circuits.pkl").write_bytes(kept.read_bytes())
    (store / "plan.json").write_text(json.dumps(manifest))
    (folder / "steps.py").write_text(STEPS + "# changed\n")
    with pytest.raises(agent.ToolError, match="approval_code does not match"):
        agent.submit(path=str(fitted), backend="ibm_kingston", approval_code=code_)
    assert len(started) == 2


def test_the_generated_script_uses_the_saved_circuits_and_checks_them(fitted, tmp_path):
    """A script given the circuits of a plan does not build its own; a file that changed since is refused."""
    import qiskit

    from qwl.cli import write

    a = analyze(load(fitted))
    write(a, tmp_path / "build")
    saved = qiskit.QuantumCircuit(2)                  # stands for what the plan built: here, all ones
    saved.x([0, 1])
    saved.measure_all()
    fixed = qiskit.qasm3.loads(QASM)
    data = pickle.dumps({"lucj": saved, "fixed": fixed})
    (tmp_path / "circuits.pkl").write_bytes(data)
    env = dict(os.environ, QWL_STATE_DIR=str(tmp_path / "state"), PYTHONWARNINGS="ignore",
               QWL_CIRCUITS=str(tmp_path / "circuits.pkl"), QWL_CIRCUITS_SHA256=hashlib.sha256(data).hexdigest())
    script = [sys.executable, str(tmp_path / "build" / "workload.py")]
    (fitted.parent / "fit.json").write_text("not even JSON")             # the function is never called
    proc = subprocess.run(script, env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr[-3000:]
    assert json.loads(proc.stdout) == {"shots": 100}
    assert (tmp_path / "state" / "circuits.pkl").read_bytes() == data    # the run keeps its own copy, for its record
    events = (tmp_path / "state" / "s.pkl").read_bytes()
    assert pickle.loads(events)["counts"][0] == {"11": 100}

    for name in ("s.pkl", "post.pkl", "outputs.json"):                   # as if it had been interrupted before sampling
        os.remove(tmp_path / "state" / name)
    resumed = subprocess.run(script + ["--resume"], capture_output=True, text=True,
                             env={k: v for k, v in env.items() if not k.startswith("QWL_CIRCUITS")})
    assert resumed.returncode == 0 and json.loads(resumed.stdout) == {"shots": 100}      # continued with its own copy
    assert pickle.loads((tmp_path / "state" / "s.pkl").read_bytes())["counts"][0] == {"11": 100}
    refused = subprocess.run(script, env=dict(env, QWL_CIRCUITS_SHA256="0" * 64), capture_output=True, text=True)
    assert refused.returncode != 0 and "is not the file of circuits that was approved for this run" in refused.stderr


@pytest.mark.skipif(not have("qiskit_ibm_runtime"), reason="qiskit-ibm-runtime not installed")
def test_qwl_run_and_qwl_submit_hand_the_approved_circuits_to_the_script(fitted, monkeypatch, capsys, tmp_path):
    started = submitted(monkeypatch)
    monkeypatch.chdir(tmp_path)
    ran = []

    class Finished:
        returncode, stdout = 0, ""

    monkeypatch.setattr(cli.subprocess, "run", lambda cmd, env=None, **kw: ran.append((cmd, env)) or Finished())
    assert cli.main(["plan", str(fitted), "--backend", "ibm_kingston"]) == 0
    code_ = capsys.readouterr().out.split("approval:  ")[1].split()[0]
    assert code_ == agent.plan(path=str(fitted), backend="ibm_kingston")["approval_code"]
    (fitted.parent / "fit.json").write_text('{"angle": 1.5}')
    out = str(tmp_path / "out")
    assert cli.main(["run", str(fitted), "--backend", "ibm_kingston", "-o", out, "--approve", code_]) == 0
    (cmd, env), = ran
    plan_file = agent.home() / "plans" / code_ / "circuits.pkl"
    assert env["QWL_CIRCUITS"] == os.path.join(out, "circuits.pkl")
    assert pathlib.Path(env["QWL_CIRCUITS"]).read_bytes() == plan_file.read_bytes()
    assert env["QWL_CIRCUITS_SHA256"] == hashlib.sha256(plan_file.read_bytes()).hexdigest()
    assert cli.main(["run", str(fitted), "--backend", "ibm_kingston", "-o", out, "--approve", "0" * 12]) == 1
    assert "--approve does not match" in capsys.readouterr().err and len(ran) == 1
    assert cli.main(["run", str(fitted), "-o", out, "-q"]) == 0 and "QWL_CIRCUITS" not in ran[-1][1]   # a simulator builds its own
    assert cli.main(["submit", str(fitted), "--backend", "ibm_kingston", "--approve", code_, "--json"]) == 0
    (run_dir, record, extra), = started
    assert pathlib.Path(record["circuits"]["file"]).read_bytes() == plan_file.read_bytes()
