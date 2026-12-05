"""`expect:` lets a workload say what a correct result looks like, and every run checks it."""

import importlib.util
import json
import pathlib

import pytest
import yaml

from qwl import agent, cli, mcp_server
from qwl.codegen import generate
from qwl.loader import load, merge
from qwl.validate import analyze

ROOT = pathlib.Path(__file__).resolve().parents[1]


def have(*mods):
    return all(importlib.util.find_spec(m) is not None for m in mods)


ideal = pytest.mark.skipif(not have("qiskit", "qiskit_aer"), reason="qiskit and qiskit-aer not installed")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("QWL_SLURM_STANDIN", str(tmp_path / "standin"))
    monkeypatch.chdir(tmp_path)


BELL = """
qwl: "0.3"
name: bell
circuits:
  bell:
    qubits: 2
    ops:
      - h: 0
      - cx: [0, 1]
      - measure_all
tasks:
  readout: {sample: bell, shots: 1000}
outputs:
  histogram: ${tasks.readout.counts}
expect:
  - {name: only_bell, value: "${tasks.readout.counts}", only_keys: ["00", "11"], tolerance: 0.02,
     note: A Bell pair gives 00 or 11.}
"""


def problems(text, *overlays):
    doc = yaml.safe_load(text)
    for overlay in overlays:
        doc = merge(doc, yaml.safe_load(overlay))
    return analyze(doc).errors


def with_expect(*entries):
    doc = yaml.safe_load(BELL)
    doc["tasks"]["post"] = {"compute": {"python": "json:dumps"}, "args": {"obj": "${tasks.readout.counts}"}}
    doc["observables"] = {"zz": {"paulis": {"ZZ": 1.0}}}
    doc["circuits"]["plain"] = {"qubits": 2, "ops": [{"h": 0}]}
    doc["tasks"]["est"] = {"estimate": "plain", "observables": ["zz"]}
    doc["inputs"] = {"limit": 3, "label": "abc"}
    doc["expect"] = list(entries)
    return analyze(doc).errors


# ------------------------------------------------------------------ the language
def test_expectations_are_checked_statically_with_their_place():
    assert problems(BELL) == []
    assert with_expect({"value": "${tasks.post.result.n}", "at_least": 100},                       # a number
                       {"value": "${tasks.post.result.e}", "below": "${tasks.post.result.hf}"},     # references on both sides
                       {"value": "${tasks.post.result.n}", "at_most": "${inputs.limit}"},
                       {"value": "${tasks.est.values.zz}", "above": -0.1, "name": "zz", "note": "why"},
                       {"value": "${tasks.post.result}", "equals": {"a": [1, 2]}},
                       {"value": "${tasks.post.result.hist}", "only_keys": ["0 0", "11"]}) == []

    def one(entry):
        (found,) = with_expect(entry)
        return found

    assert one({"value": "${tasks.post.result}"}) == (
        "expect[0]: an expectation has one comparison (below, at_most, above, at_least, equals, only_keys); found none")
    assert "found ['below', 'above']" in one({"value": "${tasks.post.result}", "below": 1, "above": 0})
    assert one({"value": "tasks.post.result", "below": 1}) == (
        "expect[0].value: 'tasks.post.result' is not a reference; name the value to check, such as ${tasks.<name>.counts}")
    assert one({"value": "${tasks.post.result}", "below": "low"}) == (
        "expect[0].below: 'low' is not a number, or a reference to one such as ${tasks.<name>.result} or ${inputs.<name>}")
    assert one({"value": "${tasks.psot.result}", "below": 1}) == (
        "expect[0]: ${tasks.psot.result} - no task 'psot'; did you mean 'post'?")
    assert one({"value": "${tasks.post.result}", "below": "${tasks.readout.total}"}).startswith(
        "expect[0]: ${tasks.readout.total} - a 'sample' task publishes")
    assert one({"value": "${loop.state.x}", "below": 1}) == "expect[0]: ${loop.state.x} - only valid inside a 'repeat' task"
    assert one({"value": "${tasks.post.result}", "below": "${inputs.label}"}) == (
        "expect[0].below: input 'label' is 'abc', not a number")
    assert one({"value": "${tasks.post.result}", "below": 1, "tolerance": 0.1}) == (
        "expect[0].tolerance: goes with 'only_keys' (the fraction of shots allowed elsewhere); 'below' compares exactly")
    assert one({"value": "${tasks.readout.counts}", "at_least": 100}) == (
        "expect[0]: ${tasks.readout.counts} is a histogram, not a number, so 'at_least' cannot compare it; use "
        "only_keys, or compare a number that a compute task works out from it")
    assert one({"value": "${tasks.est.values.zz}", "only_keys": ["00"]}).startswith(
        "expect[0]: only_keys checks a histogram of counts, and ${tasks.est.values.zz} is not one")
    assert one({"value": "${tasks.readout.counts}", "only_keys": ["zero"]}) == (
        "expect[0].only_keys[0]: 'zero' is not a bitstring; only_keys lists the allowed outcomes, such as [\"00\", \"11\"]")
    assert "unknown key 'atleast' (did you mean 'at_least'?)" in with_expect({"value": "${tasks.post.result}", "atleast": 1})[0]
    assert with_expect({"name": "a", "value": "${tasks.post.result}", "below": 1},
                       {"name": "a", "value": "${tasks.post.result}", "above": 0}) == [
        "expect[1].name: 'a' names an earlier expectation too; results are reported by name"]
    assert problems(BELL, "expect: {}")[0].startswith("expect: {} is not of type 'array'")
    assert "below|at_most|above|at_least|equals" in problems(BELL.split("expect:")[0], """
tasks: {loop_it: {repeat: {inner: {sample: bell}}, max_iterations: 2, until: {value: "${tasks.inner.counts}"}}}""")[0]
    # Existing documents are untouched: the section is optional, and the schema's version is the same.
    from qwl.schema import SCHEMA

    assert SCHEMA["$id"] == "urn:qwl:schema:0.3" and "expect" not in SCHEMA["required"]
    shipped = json.loads((ROOT / "schema" / "qwl-0.3.schema.json").read_text())
    assert shipped["properties"]["expect"]["items"]["properties"]["tolerance"]["maximum"] == 1


# ---------------------------------------------------------------------- running
NOISY = BELL.replace("outputs:", """  noisy: {compute: {python: "counts:noisy"}, args: {counts: "${tasks.readout.counts}"}}
outputs:""").replace('value: "${tasks.readout.counts}"', 'value: "${tasks.noisy.result}"')


@ideal
def test_a_bell_pair_passes_on_the_ideal_simulator_and_fails_on_noisy_counts(tmp_path, capsys):
    passed = agent.simulate(document=BELL)
    assert passed["expectations_passed"] is True and passed["outputs"]["histogram"].keys() == {"00", "11"}
    assert passed["expectations"] == [{"name": "only_bell", "expect": "${tasks.readout.counts} only_keys ['00', '11']",
                                       "note": "A Bell pair gives 00 or 11.", "status": "passed",
                                       "outside_fraction": 0.0, "tolerance": 0.02}]
    # The same expectation, fed counts as a noisy machine returns them: 4% of the shots are on 01 and 10.
    (tmp_path / "counts.py").write_text("def noisy(counts):\n    return {'00': 470, '11': 490, '01': 25, '10': 15}\n")
    path = tmp_path / "noisy.qwl.yaml"
    path.write_text(NOISY)
    failed = agent.simulate(path=str(path))
    assert failed["ok"] and failed["expectations_passed"] is False
    assert failed["outputs"]["histogram"].keys() == {"00", "11"}             # a failure does not take the outputs away
    (result,) = failed["expectations"]
    assert result["status"] == "failed" and result["outside_fraction"] == 0.04 and result["outside"] == {"01": 25, "10": 15}

    assert cli.main(["run", str(path), "--json"]) == 0                         # the outputs are printed as ever
    said = capsys.readouterr()
    assert json.loads(said.out)["histogram"].keys() == {"00", "11"}
    assert "expect     1 failed" in said.err
    assert ("  failed         only_bell: ${tasks.noisy.result} only_keys ['00', '11'] "
            "(4.0% of shots on other bitstrings; 2% allowed)") in said.err
    (run_dir,) = (tmp_path / ".qwl" / "bell" / "runs").iterdir()             # and it is in the run's record
    record = json.loads((run_dir / "run.json").read_text())
    assert record["expectations"] == [result] == json.loads((run_dir / "expect.json").read_text())
    assert record["status"] == "completed" and (run_dir / "outputs.json").exists()
    events = [json.loads(line) for line in (run_dir / "events.jsonl").read_text().splitlines()]
    assert {"passed": 0, "failed": 1, "not_evaluated": 0}.items() <= [e for e in events if e["event"] == "expectations"][0].items()
    listed = agent.collect(run_dir.name)
    assert listed["expectations_passed"] is False and listed["expectations"] == [result]
    tool = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "qwl_simulate", "arguments": {"document": BELL}}})["result"]["structuredContent"]
    assert tool["expectations_passed"] is True
    assert "expectations" not in agent.simulate(document=BELL.split("expect:")[0])     # none stated, none reported


CHEMISTRY = """
qwl: "0.3"
name: n2
inputs: {found: 120}
tasks:
  hamiltonian: {compute: {python: "chem:hamiltonian"}}
  sqd: {compute: {python: "chem:sqd"}, args: {distinct: "${inputs.found}"}}
outputs:
  energy: ${tasks.sqd.result.energy_hartree}
expect:
  - {name: enough_bitstrings, value: "${tasks.sqd.result.distinct_bitstrings}", at_least: 100}
  - {name: beats_hartree_fock, value: "${tasks.sqd.result.energy_hartree}", below: "${tasks.hamiltonian.result.hartree_fock}"}
  - {name: sane, value: "${tasks.sqd.result.energy_hartree}", above: -200}
  - {name: exact_dimension, value: "${tasks.sqd.result.dimension}", equals: 4}
  - {name: missing, value: "${tasks.sqd.result.no_such_key}", below: 0}
  - {name: not_a_number, value: "${tasks.sqd.result.label}", at_most: 1}
"""
CHEM = """
def hamiltonian():
    return {"hartree_fock": -108.8}


def sqd(distinct):
    return {"energy_hartree": -108.99 if distinct >= 100 else -108.5, "distinct_bitstrings": distinct, "dimension": 4,
            "label": "n2"}
"""


@pytest.mark.skipif(not have("qiskit", "numpy"), reason="generated scripts need qiskit and numpy")
def test_numbers_from_compute_results_are_compared_with_each_other(tmp_path):
    """The case that prompted this: a weak circuit gave 12 distinct bitstrings, and nothing said so."""
    (tmp_path / "chem.py").write_text(CHEM)
    path = tmp_path / "n2.qwl.yaml"
    path.write_text(CHEMISTRY)
    good = {r["name"]: r for r in agent.simulate(path=str(path))["expectations"]}
    assert [good[n]["status"] for n in ("enough_bitstrings", "beats_hartree_fock", "sane", "exact_dimension")] == ["passed"] * 4
    assert good["beats_hartree_fock"]["value"] == -108.99 and good["beats_hartree_fock"]["compared_with"] == -108.8
    assert good["missing"]["status"] == "not evaluated" and good["missing"]["reason"] == "KeyError: 'no_such_key'"
    assert good["not_a_number"] == {"name": "not_a_number", "expect": "${tasks.sqd.result.label} at_most 1",
                                    "status": "not evaluated", "reason": "the value is str, not a number"}
    weak = agent.simulate(path=str(path), inputs={"found": 12})
    by_name = {r["name"]: r for r in weak["expectations"]}
    assert weak["expectations_passed"] is False and weak["outputs"] == {"energy": -108.5}
    assert by_name["enough_bitstrings"]["status"] == "failed" and by_name["enough_bitstrings"]["value"] == 12
    assert by_name["beats_hartree_fock"]["status"] == "failed" and by_name["sane"]["status"] == "passed"


@ideal
def test_every_histogram_of_a_sweep_is_checked_and_slurm_jobs_check_too(tmp_path):
    sweep = """
qwl: "0.3"
name: sweep
circuits:
  c:
    qubits: 1
    parameters: [t]
    ops:
      - ry(t): 0
      - measure_all
tasks:
  s: {sample: c, bind: {t: [0, pi]}, shots: 50}
outputs: {h: "${tasks.s.counts}"}
expect:
  - {value: "${tasks.s.counts}", only_keys: ["0"]}
  - {value: "${tasks.s.counts[0]}", only_keys: ["0"]}
  - {value: "${tasks.s.counts}", only_keys: ["0", "1"]}
"""
    results = agent.simulate(document=sweep)["expectations"]
    assert [r["status"] for r in results] == ["failed", "passed", "passed"]      # the second point is all ones
    assert results[0]["outside_fraction"] == 1.0 and results[0]["name"] == "expect[0]"
    jobs = agent.simulate(document=sweep + "runtime: {type: slurm, coupling: loose}\n")
    assert [r["status"] for r in jobs["expectations"]] == ["failed", "passed", "passed"] and jobs["slurm"]["jobs"]
    on_hardware = generate(analyze(merge(yaml.safe_load(sweep), {"target": {"backend": "ibm_kingston"}})))
    assert "_checked(S)" in on_hardware and "EXPECT = [{'name': 'expect[0]'" in on_hardware   # hardware runs check alike


# ---------------------------------------------------------------- the plan
@ideal
def test_a_hardware_plan_is_refused_when_the_simulation_failed_its_expectations(tmp_path, capsys):
    (tmp_path / "counts.py").write_text("def noisy(counts):\n    return {'00': 470, '11': 490, '01': 25, '10': 15}\n")
    path = tmp_path / "noisy.qwl.yaml"
    path.write_text(NOISY)

    unknown = agent.plan(path=str(path), backend="ibm_kingston")              # never simulated: said, not refused
    assert "approval_code" in unknown and unknown["expectations"]["declared"] == 1
    assert "No finished simulator run of this same document was found here" in unknown["expectations"]["statement"]
    assert unknown["expectations"]["statement"] in unknown["notes"] and "Simulate it first" in unknown["plan"]

    run_id = agent.simulate(path=str(path))["run_id"]                          # simulated: it fails what it expects
    refused = agent.plan(path=str(path), backend="ibm_kingston")
    assert refused["valid"] is True and "approval_code" not in refused
    assert refused["refused"].startswith("No approval code is given for this hardware run. The latest simulator run "
                                         f"of this document ({run_id}, finished ")
    assert "FAILED 1 of its 1 expectation: only_bell" in refused["refused"]
    assert "4.0% of shots on other bitstrings; 2% allowed" in refused["refused"]
    assert "--allow-failed-expect" in refused["refused"] and refused["next"] == refused["refused"]
    assert refused["expectations"]["simulated"]["passed"] is False and "expectations, checked after every run" in refused["plan"]
    saved = [p.name for p in (agent.home() / "plans").iterdir()]
    assert saved == [unknown["approval_code"]]                                 # no new plan is saved to submit from
    assert "approval_code" not in agent.validate(path=str(path), backend="ibm_kingston")   # nor a code another way
    assert cli.main(["plan", str(path), "--backend", "ibm_kingston"]) == 1
    said = capsys.readouterr()
    assert "error: No approval code is given for this hardware run" in said.err and "approval:" not in said.out
    assert cli.main(["plan", str(path), "--backend", "ibm_kingston", "--json"]) == 1
    assert "approval_code" not in json.loads(capsys.readouterr().out)

    allowed = agent.plan(path=str(path), backend="ibm_kingston", allow_failed_expect=True)
    assert allowed["approval_code"] == unknown["approval_code"] and "refused" not in allowed
    assert "given all the same, because that was explicitly asked for" in allowed["expectations"]["statement"]
    assert allowed["expectations"]["statement"] in allowed["plan"]             # the plan the person sees says so
    assert cli.main(["plan", str(path), "--backend", "ibm_kingston", "--allow-failed-expect"]) == 0
    assert f"approval:  {allowed['approval_code']}" in capsys.readouterr().out
    tool = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "qwl_plan", "arguments": {"path": str(path), "backend": "ibm_kingston", "allow_failed_expect": True}}})
    assert tool["result"]["structuredContent"]["approval_code"] == allowed["approval_code"]
    on_a_simulator = agent.plan(path=str(path))                                # a simulator plan is never refused
    assert "refused" not in on_a_simulator and on_a_simulator["expectations"]["simulated"]["run_id"] == run_id

    # The workload is fixed and simulated again: the latest run passes, and the plan is given.
    (tmp_path / "counts.py").write_text("def noisy(counts):\n    return {'00': 495, '11': 500, '01': 5}\n")
    again = agent.simulate(path=str(path))
    fixed = agent.plan(path=str(path), backend="ibm_kingston")
    assert "approval_code" in fixed and fixed["approval_code"] != unknown["approval_code"]     # counts.py changed
    assert f"({again['run_id']}, finished" in fixed["expectations"]["statement"]
    assert "passed all 1 of its 1 expectation." in fixed["expectations"]["statement"]
    # A run of other inputs, or of an edited document, says nothing about this one.
    other = agent.plan(path=str(path), backend="ibm_kingston", inputs=None)
    assert other["expectations"]["simulated"]["run_id"] == again["run_id"]
    path.write_text(NOISY.replace("shots: 1000", "shots: 500"))
    assert "simulated" not in agent.plan(path=str(path), backend="ibm_kingston")["expectations"]
