"""The short Qiskit listing (qwl_code): it builds the circuits QWL builds, runs, and gives outputs like QWL's.

Nothing here contacts IBM: the listings that would run on a real machine are only read, never run.
"""

import contextlib
import io
import pathlib

import pytest
import yaml

from qwl import agent, mcp_server
from qwl.listing import Unsupported, _Listing
from qwl.loader import load
from qwl.validate import analyze
from test_qwl import ideal
from test_tutorials import documents

ROOT = pathlib.Path(__file__).resolve().parent.parent
EX = ROOT / "examples"
COVERED = ["01-bell", "02-sweep", "03-estimate", "04-feedforward", "09-active-correction", "14-expectations"]


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))


def _analysed(text, tmp_path):
    path = tmp_path / "w.qwl.yaml"
    path.write_text(text)
    return analyze(load(str(path)))


def _run(code) -> dict:
    """Run a listing as a person would, here; -> the names it defined."""
    names = {"__name__": "__main__"}
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(code, "<listing>", "exec"), names)
    return names


def _same_circuits(a, listing, names):
    """Each circuit the listing builds is the one QWL builds (compared as OpenQASM 3, parameters by name)."""
    from qiskit import qasm3

    from qwl.cli import _module

    module = _module(a)
    for circuit, var in listing.names.items():
        assert qasm3.dumps(names[var]) == qasm3.dumps(module._circuit(circuit)), circuit


def _like(ours, theirs, where):
    """An output of the listing has the shape of QWL's: the same shots in each histogram, values close."""
    if isinstance(theirs, dict) and all(isinstance(v, int) for v in theirs.values()):
        assert isinstance(ours, dict) and sum(ours.values()) == sum(theirs.values()), where
    elif isinstance(theirs, dict):
        assert isinstance(ours, dict) and set(ours) == set(theirs), where
        for key in theirs:
            _like(ours[key], theirs[key], f"{where}.{key}")
    elif isinstance(theirs, list):
        assert isinstance(ours, list) and len(ours) == len(theirs), where
        for i, (o, t) in enumerate(zip(ours, theirs)):
            _like(o, t, f"{where}[{i}]")
    else:
        assert abs(float(ours) - float(theirs)) < 0.15, (where, ours, theirs)


@ideal
@pytest.mark.parametrize("name", COVERED)
def test_the_listing_of_an_example_builds_its_circuits_runs_and_gives_its_outputs(name, tmp_path):
    text = (EX / f"{name}.qwl.yaml").read_text()
    a = _analysed(text, tmp_path)
    listing = _Listing(a)
    code = listing.build()
    assert code == agent.code(document=text)["code"]
    names = _run(code)
    _same_circuits(a, listing, names)
    lines = code.splitlines()
    for output, value in agent.simulate(document=text)["outputs"].items():
        heads = [i for i, line in enumerate(lines) if line.startswith(f"# outputs.{output}:")]
        assert len(heads) == 1, output
        defined = lines[heads[0] + 1]
        if defined.startswith("#"):
            continue                           # an output the listing leaves to QWL, and says so
        _like(names[defined.split(" = ")[0]], value, output)


# qiskit-ibm-runtime 0.52's local Estimator fails when a qubit's only gate is a swept ry ("Unexpected operand ry");
# the listings of these lessons are right, and run once it is fixed. Each is checked to fail only that way, so the
# day it is fixed this test says so and they join the others.
RUNTIME_RY_BUG = {"average", "two-questions"}


@ideal
def test_every_course_workload_it_covers_gets_a_listing_that_builds_the_same_circuits_and_runs(tmp_path):
    listed = refused = 0
    for name, doc in documents().items():
        a = _analysed(yaml.safe_dump(doc, sort_keys=False), tmp_path)
        try:
            listing = _Listing(a)
            code = listing.build()
        except Unsupported:
            refused += 1
            continue
        if name in RUNTIME_RY_BUG:
            with pytest.raises(Exception, match="Unexpected operand ry"):
                _run(code)
            circuits = code.split("# target")[0]           # the circuits are still checked: they are built first
            _same_circuits(a, listing, _run(circuits))
        else:
            _same_circuits(a, listing, _run(code))
        listed += 1
    assert listed >= 20 and refused <= 4, (listed, refused)        # the course is almost all sampling and estimating


def test_the_bell_listing_is_short_and_says_where_each_part_comes_from():
    code = agent.code(path=str(EX / "01-bell.qwl.yaml"))["code"]
    assert len(code.splitlines()) <= 26
    for part in ("# circuits.bell: 2 qubits", "bell = QuantumCircuit(2)", "backend = AerSimulator()",
                 "pm = generate_preset_pass_manager(backend=backend)", "bell_isa = pm.run(bell)",
                 "# tasks.readout: sample bell, 1024 shots", "sampler = Sampler(mode=backend)",
                 "readout = sampler.run([bell_isa], shots=1024).result()",
                 "# outputs.histogram: ${tasks.readout.counts}"):
        assert part in code, part
    assert "qwl" not in code.split("\n", 1)[1].lower()           # plain Qiskit: nothing of QWL's after the title
    assert "seed" not in code                                     # only what a reader needs: no seed options


def test_a_listing_for_a_real_machine_is_only_shown_and_says_it_uses_qpu_time():
    code = agent.code(path=str(EX / "01-bell.qwl.yaml"), backend="ibm_kingston")["code"]
    assert "service = QiskitRuntimeService()" in code and "backend = service.backend('ibm_kingston')" in code
    assert "QWL's plan and approval do not apply to it" in code and "uses QPU time" in code
    assert "pm.run(bell)" in code and "sampler.run([bell_isa], shots=1024)" in code
    assert "QISKIT_IBM_TOKEN" not in code and "token" not in code.lower()       # the account is the saved one


def test_what_the_listing_does_not_cover_is_refused_with_the_reason():
    with pytest.raises(agent.ToolError, match="task 'search' is a minimize task"):
        agent.code(path=str(EX / "05-vqe.qwl.yaml"))
    with pytest.raises(agent.ToolError, match="task 'run' is an execute task"):
        agent.code(path=str(EX / "07-directed-execution.qwl.yaml"))
    with pytest.raises(agent.ToolError, match="covers workloads whose tasks sample or estimate"):
        agent.code(path=str(EX / "15-maxcut-vqe.qwl.yaml"))


def test_the_code_tool_is_read_only_and_the_rules_say_when_to_use_it():
    tool = next(t for t in mcp_server.TOOLS if t["name"] == "qwl_code")
    assert tool["read_only"] and "nothing is run" in tool["description"]
    text = " ".join(mcp_server.INSTRUCTIONS.split())
    assert ("When the person asks to see the Qiskit code for a workload, call qwl_code and show the code it returns, "
            "in full, as a python code block") in text
