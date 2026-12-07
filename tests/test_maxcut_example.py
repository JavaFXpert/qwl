"""examples/15-maxcut-vqe: MaxCut by VQE with the graph given when it is run, as a program calls a managed workflow.

Nothing here contacts IBM: the managed workflow runs on the stand-in, or its entrypoint runs with a stand-in for
IBM's client packages and a simulator where the QPU would be.
"""

import json
import os
import pathlib
import subprocess
import sys

import pytest

from qwl import cli
from test_managed import SERVERLESS, account, have, ibm  # noqa: F401  (fixtures)

ROOT = pathlib.Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
WORKLOAD = EX / "15-maxcut-vqe.qwl.yaml"
PROFILE = EX / "profiles" / "maxcut-managed.yaml"
TRIANGLES = [[0, 1], [1, 2], [2, 0], [3, 4], [4, 5], [5, 3], [0, 3]]     # two triangles joined: the largest cut is 5

ideal = pytest.mark.skipif(not have("qiskit", "qiskit_aer", "scipy"), reason="qiskit, qiskit-aer and scipy needed")


@pytest.fixture
def maxcut(monkeypatch):
    monkeypatch.syspath_prepend(str(EX))
    import lib.maxcut

    return lib.maxcut


@pytest.mark.skipif(not have("qiskit"), reason="qiskit not installed")
def test_the_cost_is_lowest_on_the_largest_cut_and_cuts_are_read_with_qubit_0_last(maxcut):
    from qiskit.primitives import BitArray
    from qiskit.quantum_info import Statevector

    graph = [[0, 1], [1, 2, 2.0], [2, 3]]
    cost = maxcut.cost(4, graph)
    assert cost.num_qubits == 4
    # nodes 0 and 2 on one side, 1 and 3 on the other: every edge is cut, 4 in all. Qiskit writes qubit 0 last.
    best = Statevector.from_label("1010")
    assert best.expectation_value(cost).real == pytest.approx(4 / 2 - 4)       # cut = total weight / 2 - cost
    samples = BitArray.from_counts({"1010": 3, "0000": 1})
    found = maxcut.best_cut(samples, 4, graph)
    assert found["cut"] == 4 and found["largest_cut"] == 4 and found["bitstring"] == "1010"
    assert found["partition"] == [[0, 2], [1, 3]] and found["mean_cut"] == 3 and found["share_on_largest"] == 0.75
    assert maxcut.ansatz(4, layers=2).num_parameters == 12
    for bad, said in (([[0, 4]], "nodes are 0 to 3"), ([[1, 1]], "two different ones"), ([[0]], "an edge is"),
                      ([], "no edges")):
        with pytest.raises(ValueError, match=said):
            maxcut.cost(4, bad)


@ideal
def test_the_graph_is_an_input_and_the_largest_cut_of_another_graph_is_found(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["run", str(WORKLOAD), "-q", "--set", f"graph={json.dumps(TRIANGLES)}"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["cut"] == out["largest_cut"] == 5 and out["evaluations"] == 30
    side = set(out["partition"][0])
    assert sorted(out["partition"][0] + out["partition"][1]) == list(range(6))
    assert sum((i in side) != (j in side) for i, j in TRIANGLES) == 5        # the partition given is a cut of 5


@ideal
def test_collect_steps_gives_each_optimizer_step_of_a_run(tmp_path, capsys, monkeypatch):
    """qwl collect RUN --steps: each evaluation the search recorded, which a page can replay; without --steps, the
    summary alone. A line cut short, or a job submitted but not yet answered, is not a step."""
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["run", str(WORKLOAD), "-q", "--set", f"graph={json.dumps(TRIANGLES)}"]) == 0
    capsys.readouterr()
    assert cli.main(["collect", "--json"]) == 0
    run_id = json.loads(capsys.readouterr().out)["runs"][0]["run_id"]

    assert cli.main(["collect", run_id, "--json"]) == 0
    summary = json.loads(capsys.readouterr().out)["minimize"]["search"]
    assert summary["evaluations"] == 30 and "steps" not in summary

    found = next(tmp_path.glob(f".qwl/*/runs/{run_id}/search.evals.jsonl"))
    with open(found, "a") as fh:
        fh.write(json.dumps({"index": 31, "x": [0.0] * 6, "job_id": "d0waiting"}) + "\n" + '{"index": 32, "x"')
    assert cli.main(["collect", run_id, "--json", "--steps"]) == 0
    loop = json.loads(capsys.readouterr().out)["minimize"]["search"]
    steps = loop["steps"]
    assert len(steps) == loop["evaluations"] == 30 and [s["index"] for s in steps] == list(range(1, 31))
    assert all(len(s["x"]) == 6 and set(s) <= {"index", "iteration", "x", "value", "std_error", "job_id"}
               for s in steps)
    assert min(s["value"] for s in steps) == pytest.approx(loop["best_value"])
    assert "job_id" not in steps[0]          # a simulator runs no jobs


@ideal
@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in's jobs use POSIX process groups")
def test_a_program_starts_the_uploaded_workflow_with_a_graph_and_collects_it_by_its_job_id(tmp_path, capsys):
    """What a web app's server does (examples/clients/maxcut_client.py), against the managed-workflow stand-in."""
    root = tmp_path / "standin"
    assert cli.main(["managed-standin", str(root), "--python", "current"]) == 0
    build = tmp_path / "build"
    assert cli.main(["compile", str(WORKLOAD), "-f", str(PROFILE), "--simulator", "ideal", "-o", str(build)]) == 0
    capsys.readouterr()
    env = {**os.environ, "PYTHONPATH": str(root / "lib"), "PYTHONWARNINGS": "ignore"}
    uploaded = subprocess.run([sys.executable, str(build / "deploy.py"), "--no-run"], capture_output=True, text=True,
                              env=env, timeout=120)
    assert uploaded.returncode == 0, uploaded.stderr[-2000:]

    client = [sys.executable, str(EX / "clients" / "maxcut_client.py"), json.dumps(TRIANGLES)]
    called = subprocess.run(client, capture_output=True, text=True, env=env, timeout=300)
    assert called.returncode == 0, called.stderr[-2000:]
    assert "not IBM's service: jobs run on this machine\nstarted standin-" in called.stderr
    answer = json.loads(called.stdout)
    assert answer["status"] == "DONE" and answer["job_id"].startswith("standin-")
    assert answer["result"]["cut"] == answer["result"]["largest_cut"] == 5
    assert [e["status"] for e in answer["run"]["expectations"]] == ["passed", "passed"]
    assert answer["run"]["seed"] == 7


# qiskit_serverless inside the job: the arguments the caller gave, and a simulated device where the QPU would be
# (seven qubits, with a device's gates: the circuit is compiled for it as it would be for the QPU).
SERVERLESS_WITH_ARGUMENTS = SERVERLESS.replace(
    "def get_arguments():\n    return {}",
    "def get_arguments():\n    return json.loads(os.environ.get('QWL_TEST_ARGUMENTS', '{}'))") + """

def get_runtime_service():
    from qiskit_ibm_runtime.fake_provider import FakeNairobiV2

    class Service:
        def backend(self, name, **options):
            return FakeNairobiV2()

    return Service()
"""


@ideal
@pytest.mark.skipif(not have("qiskit_ibm_runtime"), reason="needs the IBM primitives in local mode")
def test_an_approved_workflow_takes_any_graph_on_its_nodes_and_refuses_another_number_of_nodes(
        tmp_path, ibm, account, capsys, monkeypatch):  # noqa: F811
    """The approval code covers the circuit for six qubits. A graph only changes the cost observable, so any graph
    on six nodes runs; another number of nodes builds another circuit, which the entrypoint refuses before its first
    task, at IBM, with no QPU time used."""
    assert cli.main(["plan", str(WORKLOAD), "-f", str(PROFILE), "--json"]) == 0
    code = json.loads(capsys.readouterr().out)["approval_code"]
    out = tmp_path / "out"
    assert cli.main(["compile", str(WORKLOAD), "-f", str(PROFILE), "-o", str(out), "--approve", code]) == 0
    capsys.readouterr()
    assert "APPROVED_CIRCUITS = {'ansatz': '" in (out / "source" / "entrypoint.py").read_text()
    (ibm.folder.parent / "qiskit_serverless").mkdir()
    (ibm.folder.parent / "qiskit_serverless" / "__init__.py").write_text(SERVERLESS_WITH_ARGUMENTS)
    saved = tmp_path / "saved.json"
    monkeypatch.setenv("QWL_TEST_SERVERLESS_OUT", str(saved))

    def run(state, **arguments):
        env = dict(os.environ, QWL_STATE_DIR=str(tmp_path / state), PYTHONWARNINGS="ignore",
                   QWL_TEST_ARGUMENTS=json.dumps(arguments))
        return subprocess.run([sys.executable, str(out / "source" / "entrypoint.py")], capture_output=True,
                              text=True, env=env, timeout=600)

    another_graph = run("graph", graph=TRIANGLES)
    assert another_graph.returncode == 0, another_graph.stderr[-2000:]
    result = json.loads(saved.read_text())
    assert result["cut"] == result["largest_cut"] == 5
    saved.unlink()

    fewer_nodes = run("nodes", nodes=5, graph=[[0, 1], [1, 2]])
    assert fewer_nodes.returncode != 0 and not saved.exists()
    assert "cannot start: circuit 'ansatz' as built here is not what the approved plan holds, so nothing was run " \
           "and no QPU time was used" in fewer_nodes.stderr
