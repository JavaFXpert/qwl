"""Tests for the pieces that let an AI agent use QWL: machine-readable reports, the language card,
the agent operations and the MCP server.

The MCP server is driven by the official MCP client library when it is installed. Nothing here
contacts IBM Quantum: the submission path is tested up to the point where a process would start.
"""

import asyncio
import importlib.util
import json
import math
import os
import pathlib
import re
import signal
import subprocess
import sys
import time

import pytest
import yaml

from qwl import agent, cli, mcp_server, report
from qwl.loader import load
from qwl.validate import analyze

ROOT = pathlib.Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
BELL = (EX / "01-bell.qwl.yaml").read_text()


def have(*mods):
    return all(importlib.util.find_spec(m) is not None for m in mods)


ideal = pytest.mark.skipif(not have("qiskit", "qiskit_aer"), reason="qiskit and qiskit-aer not installed")
client = pytest.mark.skipif(not have("mcp", "qiskit", "qiskit_aer"), reason="the MCP client library is not installed")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", False)
    monkeypatch.setattr(agent, "ALLOW_TEMPLATES", False)


# ------------------------------------------------------------ reports
def test_validate_json_describes_a_valid_workload(capsys):
    assert cli.main(["validate", str(EX / "05-vqe.qwl.yaml"), "--json", "--backend", "ibm_kingston"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["valid"] is True and out["name"] == "vqe" and out["uses_qpu"] is True
    assert out["target"]["kind"] == "cloud" and out["target"]["backend"] == "ibm_kingston"
    assert [(t["name"], t["verb"], t["runs_on"], t["needs"]) for t in out["tasks"]] == [
        ("search", "minimize", "qpu", []), ("confirm", "estimate", "qpu", ["search"])]
    assert re.fullmatch(r"[0-9a-f]{12}", out["approval_code"])


def test_validate_json_reports_errors_as_data(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text(BELL.replace("sample: bell", "sampel: bell").replace("cx: [0, 1]", "cx: [0, 7]"))
    assert cli.main(["validate", str(bad), "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["valid"] is False and out["errors"][0]["where"] == "tasks.readout"
    assert "did you mean 'sample' instead of 'sampel'?" in out["errors"][0]["message"]
    bad.write_text(BELL.replace("cx: [0, 1]", "cx: [0, 7]"))
    assert cli.main(["validate", str(bad), "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["errors"][0]["where"].startswith("circuits.bell.ops") and "out of range" in out["errors"][0]["message"]


def test_a_wrong_reference_is_reported_at_the_output_that_holds_it():
    doc = BELL.replace("outputs:\n  histogram: ${tasks.readout.counts}",
                       "outputs:\n  good: ${tasks.readout.counts}\n  first: ${tasks.readout.counts[0]}\n"
                       "  missing: ${tasks.nothing.counts}")
    errors = {e["where"]: e["message"] for e in agent.validate(document=doc)["errors"]}
    assert set(errors) == {"outputs.first", "outputs.missing"}
    assert "drop the [0]" in errors["outputs.first"] and "no task 'nothing'" in errors["outputs.missing"]


def test_plan_json_and_the_approval_code_follow_the_effective_document(capsys):
    def code(*extra):
        assert cli.main(["plan", str(EX / "02-sweep.qwl.yaml"), "--json", *extra]) == 0
        return json.loads(capsys.readouterr().out)

    base = code("--backend", "ibm_kingston")
    assert "ibm_kingston via IBM Quantum Compute Service" in base["plan"]
    assert code("--backend", "ibm_kingston")["approval_code"] == base["approval_code"]          # stable
    assert code("--backend", "ibm_fez")["approval_code"] != base["approval_code"]               # another machine
    assert code("--backend", "ibm_kingston", "--set", "points=50")["approval_code"] != base["approval_code"]
    assert code()["uses_qpu"] is False


# ------------------------------------------------------------ language card
def card_documents():
    blocks = re.findall(r"```yaml\n(qwl: .*?)```", agent.card(), re.S)
    return [yaml.safe_load(block) for block in blocks if "{...}" not in block]      # the skeleton is not a workload


def test_the_card_is_short_and_every_complete_example_in_it_is_valid():
    card = agent.card()
    assert len(card.splitlines()) < 360                    # short enough for an agent to read in full every time
    docs = card_documents()
    assert len(docs) >= 6
    for doc in docs:
        a = analyze(doc)
        assert a.ok, (doc["name"], a.errors)
        assert a.access == "ideal"                         # examples never name a backend
    for verb in ("sample", "estimate", "minimize", "repeat", "compute", "launch"):
        assert f"`{verb}`" in card


def test_the_card_fragments_are_valid_too():
    card = agent.card()
    circuits = yaml.safe_load(re.search(r"```yaml\n(circuits:\n  mycircuit:.*?)```", card, re.S).group(1))
    doc = {"qwl": "0.3", "name": "fragment", **circuits,
           "tasks": {"s": {"sample": "mycircuit", "bind": {"theta": 0.1, "phi": [0.4, 0.8]}}}}
    a = analyze(doc)
    assert a.ok, a.errors
    observables = yaml.safe_load(re.search(r"```yaml\n(observables:.*?)```", card, re.S).group(1))["observables"]
    assert set(observables) == {"zz", "energy", "chain"}
    for line in re.findall(r"^target: (\{.*?\})", card, re.M):
        target = yaml.safe_load(line)
        doc = {"qwl": "0.3", "name": "t", "target": target, "circuits": {"c": {"qubits": 1, "ops": ["measure_all"]}},
               "tasks": {"s": {"sample": "c"}}}
        assert analyze(doc).ok, target
    for value in re.findall(r"^  theta: (.+?)\s+#", card, re.M):
        doc = {"qwl": "0.3", "name": "b", "circuits": {"c": {"qubits": 1, "parameters": ["theta"],
                                                             "ops": [{"ry(theta)": 0}, "measure_all"]}},
               "tasks": {"s": {"sample": "c", "bind": {"theta": yaml.safe_load(value)}}}}
        assert analyze(doc).ok, value


@ideal
def test_the_card_examples_give_the_answers_they_claim():
    by_name = {doc["name"]: doc for doc in card_documents()}
    run = lambda name: agent.simulate(document=yaml.safe_dump(by_name[name], sort_keys=False))["outputs"]  # noqa: E731
    assert set(run("bell")["histogram"]) == {"00", "11"}
    out = run("bell-correlations")
    assert abs(out["zz"] - 1) < 1e-9 and abs(out["xx"] - 1) < 1e-9
    histograms = run("rabi")["histograms"]
    assert len(histograms) == 9 and histograms[0] == {"0": 2000} and histograms[8] == {"1": 2000}
    received = run("teleport")["received"]
    assert abs(received["1"] / 4000 - 0.3188) < 0.03          # sin^2(0.6): the prepared state arrived
    assert abs(run("vqe")["energy"] - (-(1.64 ** 0.5))) < 1e-3


@ideal
def test_the_card_loop_example_runs_with_the_function_it_shows(tmp_path):
    """The loop example needs the Python function printed beside it; run both exactly as the card gives them."""
    import math

    card = agent.card()
    function = re.search(r"```python\n# steps.py\n(.*?)```", card, re.S).group(1)
    doc = next(d for d in card_documents() if d["name"] == "bisect-angle")
    (tmp_path / "steps.py").write_text(function)
    (tmp_path / "bisect.qwl.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))
    out = agent.simulate(path=str(tmp_path / "bisect.qwl.yaml"))["outputs"]
    assert out["converged"] is True and out["iterations"] < 30
    assert abs(out["angle"] - math.acos(0.25)) < 2e-3
    for word in ("`state:`", "`update:`", "`until:`", "${loop.index}", "max_iterations"):
        assert word in card


# ------------------------------------------------------------ operations
@ideal
def test_simulate_from_text_and_from_a_file_with_its_own_code():
    out = agent.simulate(document=BELL)
    assert out["ok"] and out["simulator"] == "ideal simulator" and sum(out["outputs"]["histogram"].values()) == 1024
    out = agent.simulate(path=str(EX / "06-feedback-search.qwl.yaml"), inputs={"target_z": 0.5})
    assert out["outputs"]["converged"] is True and abs(out["outputs"]["expectation"] - 0.5) < 1e-3
    kept = pathlib.Path(os.environ["QWL_HOME"]) / "workloads" / "bell" / "bell.qwl.yaml"
    assert kept.read_text() == BELL                               # what was run is on disk, by name


@ideal
def test_simulate_returns_the_seed_and_repeats_a_run_given_it():
    coin = yaml.safe_dump({k: v for k, v in yaml.safe_load(BELL).items() if k != "target"})     # no seed written
    first, second = agent.simulate(document=coin), agent.simulate(document=coin)
    assert first["seed"] != second["seed"]                  # each run chooses its own seed
    again = agent.simulate(document=coin, seed=first["seed"])
    assert again["outputs"] == first["outputs"] and again["seed"] == first["seed"]
    # Two seeds can give the same histogram: 9 and 11 both give 525 and 499 for this workload, which made a
    # comparison of two runs' outputs fail now and then. What a seed promises is that it repeats its run.
    for seed in (9, 11):
        one, other = agent.simulate(document=coin, seed=seed), agent.simulate(document=coin, seed=seed)
        assert one["seed"] == other["seed"] == seed and one["outputs"] == other["outputs"]
    assert agent.simulate(document=BELL)["seed"] == 37                       # the document's own
    with pytest.raises(agent.ToolError, match="whole number from 0 to 4294967295"):
        agent.simulate(document=coin, seed=-3)
    tool = mcp_server._BY_NAME["qwl_simulate"]
    assert tool["inputSchema"]["properties"]["seed"]["maximum"] == 2 ** 32 - 1
    called = rpc("tools/call", {"name": "qwl_simulate", "arguments": {"document": coin, "seed": first["seed"]}})
    assert called["result"]["structuredContent"]["outputs"] == first["outputs"]


@ideal
def test_collect_lists_simulations_and_local_runs_beside_hardware_runs(tmp_path, monkeypatch, capsys):
    """Every run is on record: the ones the tools made, and the ones 'qwl run' made in the current directory."""
    monkeypatch.chdir(tmp_path)
    simulated = agent.simulate(document=BELL)
    (tmp_path / "bell.qwl.yaml").write_text(BELL.replace("shots: 1024", "shots: 64"))
    assert cli.main(["run", "bell.qwl.yaml", "--json", "-q"]) == 0
    capsys.readouterr()
    (local_dir,) = (tmp_path / ".qwl" / "bell" / "runs").iterdir()
    hardware = agent.home() / "runs" / "bell-on-hardware"                    # a submitted run, as its record reads
    (hardware / "state").mkdir(parents=True)
    (hardware / "run.json").write_text(json.dumps(
        {"run_id": "bell-on-hardware", "name": "bell", "backend": "ibm_kingston", "started": "then", "pid": None}))
    (hardware / "state" / "events.jsonl").write_text(json.dumps(
        {"event": "run_waiting", "task": "readout", "job_id": "d1abc", "job_status": "QUEUED"}) + "\n")

    listed = {r["run_id"]: r for r in agent.collect()["runs"]}
    assert set(listed) == {simulated["run_id"], local_dir.name, "bell-on-hardware"}
    mine, local, queued = listed[simulated["run_id"]], listed[local_dir.name], listed["bell-on-hardware"]
    assert mine["status"] == "completed" and mine["outputs"] == simulated["outputs"] and mine["seed"] == 37
    assert mine["kind"] == local["kind"] == "simulation" and mine["target"] == local["target"] == "ideal simulator"
    assert sum(local["outputs"]["histogram"].values()) == 64 and local["files"] == str(local_dir)
    assert local["started"] and local["finished"] and local["inputs"] == {}
    assert queued["status"] == "waiting" and queued["kind"] == "hardware" and queued["backend"] == "ibm_kingston"

    assert agent.collect(local_dir.name)["outputs"] == local["outputs"]
    with pytest.raises(agent.ToolError, match="nothing to continue"):
        agent.collect(local_dir.name, resume=True)                           # a local run is continued by 'qwl run'
    record = json.loads((local_dir / "run.json").read_text())
    (local_dir / "run.json").write_text(json.dumps(dict(record, status="failed")))
    (local_dir / "events.jsonl").write_text(json.dumps({"event": "run_started"}) + "\n"
                                            + json.dumps({"event": "run_failed"}) + "\n")
    stopped = agent.collect(local_dir.name)
    assert stopped["status"] == "failed" and f"--resume {local_dir.name}" in stopped["next"]
    with pytest.raises(agent.ToolError, match=f"qwl run <the workload file> --resume {local_dir.name}"):
        agent.collect(local_dir.name, resume=True)
    with pytest.raises(agent.ToolError, match="no run"):
        agent.collect("../bell")
    tool = rpc("tools/call", {"name": "qwl_collect", "arguments": {}})["result"]["structuredContent"]
    assert {r["run_id"] for r in tool["runs"]} == set(listed)
    assert cli.main(["collect"]) == 0                                        # not a terminal: the same listing, as JSON
    assert {r["run_id"] for r in json.loads(capsys.readouterr().out)["runs"]} == set(listed)


@ideal
def test_simulate_never_uses_a_backend_named_in_the_document():
    on_hardware = BELL.replace("  seed: 37", "  seed: 37\n  backend: ibm_kingston")
    assert agent.validate(document=on_hardware)["uses_qpu"] is True
    out = agent.simulate(document=on_hardware)
    assert out["simulator"] == "ideal simulator" and set(out["outputs"]["histogram"]) == {"00", "11"}


def test_language_errors_come_back_as_data_and_usage_errors_as_exceptions():
    out = agent.validate(document="qwl: '0.3'\nname: x\ntasks: {s: {sample: nothing}}\n")
    assert out["valid"] is False and "no circuit" in out["errors"][0]["message"]
    assert agent.validate(document="not: [valid, yaml: here")["valid"] is False
    with pytest.raises(agent.ToolError, match="exactly one of 'document'"):
        agent.validate()
    with pytest.raises(agent.ToolError, match="no such file"):
        agent.validate(path="/nonexistent/w.yaml")


@ideal
def test_draw_returns_text_diagrams():
    out = agent.draw(document=BELL)
    assert list(out["circuits"]) == ["bell"] and "┤ H ├" in out["circuits"]["bell"]
    with pytest.raises(agent.ToolError, match="no circuit named 'nope'"):
        agent.draw(document=BELL, circuit="nope")
    assert "images" not in out                                  # a picture only when asked for


@ideal
def test_a_document_that_cannot_be_run_yet_is_drawn_where_its_circuits_are_sound(tmp_path, capsys):
    """A learner's first circuit often has no measurement, or no task yet. That is when a picture helps most,
    and a document that does not validate used to have none."""
    unmeasured = BELL.replace("      - measure_all\n", "")
    assert unmeasured != BELL
    out = agent.draw(document=unmeasured)
    assert out["valid"] is False and "has no measurements" in out["errors"][0]["message"]
    assert "┤ H ├" in out["circuits"]["bell"] and "M" not in out["circuits"]["bell"]     # drawn as written
    assert "cannot be run yet" in out["drawn"] and "cannot be run yet" in out["next"]
    # a document with circuits and no task yet
    only_circuits = yaml.safe_dump({k: v for k, v in yaml.safe_load(BELL).items() if k in ("qwl", "name", "circuits")})
    out = agent.draw(document=only_circuits)
    assert out["valid"] is False and "'tasks' is a required property" in out["errors"][0]["message"]
    assert "┤ H ├" in out["circuits"]["bell"]
    with pytest.raises(agent.ToolError, match="no circuit named 'nope'"):
        agent.draw(document=only_circuits, circuit="nope")
    # where a circuit itself is at fault there is nothing to draw: the errors, as before
    out = agent.draw(document=BELL.replace("cx: [0, 1]", "cx: [0, 7]"))
    assert out["valid"] is False and "circuits" not in out and "drawn" not in out
    # a valid document is answered as it always was
    assert sorted(agent.draw(document=BELL)) == ["circuits"]
    # the picture comes too, and the tool says both things
    if have("matplotlib", "pylatexenc"):
        out = agent.draw(document=unmeasured, image="png")
        assert pathlib.Path(out["images"]["bell"]).read_bytes().startswith(b"\x89PNG")
        assert out["next"].startswith("Show the person each file in 'images'") and "cannot be run yet" in out["next"]
    tool = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": "qwl_draw", "arguments": {"document": unmeasured}}})["result"]
    assert tool["isError"] is False and tool["structuredContent"]["valid"] is False
    assert "bell" in tool["structuredContent"]["circuits"]
    assert "is drawn all the same where its circuits are sound" in " ".join(
        mcp_server._BY_NAME["qwl_draw"]["description"].split())
    # the command line: the drawing on standard output, the reason on standard error, and status 1
    file = tmp_path / "unmeasured.qwl.yaml"
    file.write_text(unmeasured)
    assert cli.main(["draw", str(file)]) == 1
    shown = capsys.readouterr()
    assert "┤ H ├" in shown.out and "cannot be run yet" in shown.err and "has no measurements" in shown.err
    file.write_text(BELL)
    assert cli.main(["draw", str(file)]) == 0 and capsys.readouterr().err == ""


@ideal
@pytest.mark.parametrize("kind, start", [("svg", b"<?xml"), ("png", b"\x89PNG")])
def test_draw_can_also_save_a_picture_of_each_circuit(kind, start):
    pytest.importorskip("matplotlib")
    pytest.importorskip("pylatexenc")
    out = agent.draw(document=BELL, image=kind)
    picture = pathlib.Path(out["images"]["bell"])
    assert picture.parent == agent.home() / "drawings" and picture.suffix == f".{kind}"
    assert picture.read_bytes().startswith(start)
    assert "┤ H ├" in out["circuits"]["bell"]                   # the text drawing comes too, as the fallback
    assert "Show the person each file in 'images' as a picture they see at once" in out["next"]
    assert "not as an attachment to open" in out["next"]
    with pytest.raises(agent.ToolError, match="image must be 'svg' or 'png'"):
        agent.draw(document=BELL, image="gif")


@ideal
def test_circuit_pictures_are_black_and_white_unless_color_is_asked_for(monkeypatch):
    pytest.importorskip("matplotlib")
    pytest.importorskip("pylatexenc")
    from qiskit import QuantumCircuit

    styles = []
    real = QuantumCircuit.draw

    def spy(self, *args, **kwargs):
        if kwargs.get("output") == "mpl":
            styles.append(kwargs.get("style"))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(QuantumCircuit, "draw", spy)
    plain = agent.draw(document=BELL, image="svg")
    colored = agent.draw(document=BELL, image="png", style="color")
    assert styles == ["bw", "iqp"]                              # the default is black and white
    assert pathlib.Path(plain["images"]["bell"]).exists() and pathlib.Path(colored["images"]["bell"]).exists()
    with pytest.raises(agent.ToolError, match="style must be one of"):
        agent.draw(document=BELL, image="svg", style="sepia")
    tool = next(t for t in mcp_server.TOOLS if t["name"] == "qwl_draw")
    assert tool["inputSchema"]["properties"]["style"]["enum"] == ["bw", "color"]


def test_the_draw_tool_offers_a_picture_and_the_instructions_prefer_pictures_to_text():
    tool = next(t for t in mcp_server.TOOLS if t["name"] == "qwl_draw")
    assert tool["inputSchema"]["properties"]["image"]["enum"] == ["png", "svg"]
    text = " ".join(mcp_server.INSTRUCTIONS.split())             # however the instructions are wrapped
    assert 'call qwl_draw with image "png" and show the person the file it returns' in text      # PNG shows in place
    assert "displayed rather than attached" in text
    assert "a small Mermaid diagram if this client renders Mermaid" in text
    assert "Use plain-text drawings only where neither works" in text


def _pictures():
    for mod in ("matplotlib", "seaborn"):
        pytest.importorskip(mod)


PNG = b"\x89PNG"
GHZ5 = BELL.replace("name: bell", "name: ghz5")


@ideal
def test_pictures_of_a_circuits_ideal_state():
    _pictures()
    for kind in ("bloch", "qsphere", "city", "hinton", "paulivec"):
        out = agent.plot(kind=kind, document=BELL)
        picture = pathlib.Path(out["image"])
        assert picture.parent == agent.home() / "drawings" and picture.read_bytes().startswith(PNG)
        assert out["circuit"] == "bell" and out["qubits"] == 2 and "ideal, noiseless machine" in out["shows"]
        assert "not as an attachment to open" in out["next"]
    bloch = agent.plot(kind="bloch", document=BELL)
    assert bloch["entangled_qubits"] == [0, 1] and "Q-sphere or the state city" in bloch["shows"]
    with pytest.raises(agent.ToolError, match="kind must be one of"):
        agent.plot(kind="wave", document=BELL)
    with pytest.raises(agent.ToolError, match="no circuit named 'other'"):
        agent.plot(kind="city", document=BELL, circuit="other")
    with pytest.raises(agent.ToolError, match="give the workload"):
        agent.plot(kind="city")


@ideal
def test_a_state_picture_is_refused_past_its_size_and_for_a_circuit_with_no_single_state():
    from qiskit import QuantumCircuit
    from qiskit.circuit import Parameter
    from qiskit.quantum_info import Statevector

    from qwl import plots

    five = Statevector.from_label("0" * 5)
    for kind in ("city", "hinton", "paulivec"):
        with pytest.raises(plots.PlotError, match="up to 4 qubits; this state has 5"):
            plots.save_state(five, kind, "unused.png")
    with pytest.raises(plots.PlotError, match="up to 6 qubits"):
        plots.save_state(Statevector.from_label("0" * 7), "qsphere", "unused.png")
    with pytest.raises(plots.PlotError, match="up to 8 qubits"):
        plots.save_state(Statevector.from_label("0" * 9), "bloch", "unused.png")
    turned = QuantumCircuit(1)
    turned.ry(Parameter("theta"), 0)
    with pytest.raises(plots.PlotError, match="parameters with no values \\(theta\\)"):
        plots.ideal_state(turned)
    midway = QuantumCircuit(1, 1)
    midway.h(0)
    midway.measure(0, 0)
    midway.h(0)
    with pytest.raises(plots.PlotError, match="no single state"):
        plots.ideal_state(midway)
    measured = QuantumCircuit(2, 2)
    measured.h(0)
    measured.cx(0, 1)
    measured.measure([0, 1], [0, 1])
    assert plots.bloch_lengths(plots.ideal_state(measured)) == [0.0, 0.0]     # final measurements left out
    alone = QuantumCircuit(1)
    alone.h(0)
    assert plots.bloch_lengths(plots.ideal_state(alone)) == [1.0]


@ideal
def test_qiskits_histogram_of_a_runs_counts_or_of_counts_given(monkeypatch):
    _pictures()
    from qiskit import visualization

    asked = []
    real = visualization.plot_histogram

    def spy(data, **kwargs):
        asked.append((dict(data), kwargs))
        return real(data, **kwargs)

    monkeypatch.setattr(visualization, "plot_histogram", spy)
    run = agent.simulate(document=BELL)
    out = agent.plot(kind="histogram", run_id=run["run_id"])
    assert out["output"] == "histogram" and pathlib.Path(out["image"]).read_bytes().startswith(PNG)
    assert asked[-1][0] == run["outputs"]["histogram"] and asked[-1][1] == {}    # Qiskit's own histogram, as it is
    assert out["outcomes"] == 2 and "note" not in out and "kept" not in out
    given = agent.plot(kind="histogram", counts={"00": 5, "11": 7})
    assert given["outcomes"] == 2 and pathlib.Path(given["image"]).exists()
    some = {format(i, "05b"): i + 1 for i in range(32)}
    agent.plot(kind="histogram", counts=some)
    assert asked[-1][1] == {}                                                       # 32 outcomes: every one drawn
    many = {format(i, "06b"): i + 1 for i in range(33)}
    wide = agent.plot(kind="histogram", counts=many)
    assert asked[-1][1] == {"number_to_keep": 16} and wide["kept"] == 16           # past 32: Qiskit's own cap
    assert "16 most frequent of 33 outcomes, and the others together as one bar, 'rest'" in wide["note"]
    with pytest.raises(agent.ToolError, match="give 'counts', or the run_id"):
        agent.plot(kind="histogram")
    with pytest.raises(agent.ToolError, match="holds no counts"):
        agent.plot(kind="histogram", run_id=run["run_id"], output="nothing")
    with pytest.raises(agent.ToolError, match="no run 'nope'"):
        agent.plot(kind="histogram", run_id="nope")


@ideal
def test_a_sweeps_list_of_counts_is_drawn_as_qiskit_draws_a_list(monkeypatch):
    _pictures()
    from qiskit import visualization

    asked = []
    real = visualization.plot_histogram
    monkeypatch.setattr(visualization, "plot_histogram",
                        lambda data, **kwargs: asked.append((data, kwargs)) or real(data, **kwargs))
    sweep = (EX / "02-sweep.qwl.yaml").read_text()
    run = agent.simulate(document=sweep)
    with pytest.raises(agent.ToolError, match=r"name the output to draw; outputs with counts are \['histograms', 'last'\]"):
        agent.plot(kind="histogram", run_id=run["run_id"])
    points = agent.plot(kind="histogram", run_id=run["run_id"], output="histograms")
    assert pathlib.Path(points["image"]).read_bytes().startswith(PNG)
    assert asked[-1][0] == run["outputs"]["histograms"]                             # the list, as Qiskit takes it
    assert asked[-1][1] == {"legend": ["point 0", "point 1", "point 2", "point 3", "point 4"]}


TWO_QUESTIONS = """qwl: "0.3"
name: two-questions
circuits:
  turn:
    qubits: 1
    parameters: [theta]
    ops:
      - ry(theta): 0
observables:
  z: {paulis: {Z: 1.0}}
  x: {paulis: {X: 1.0}}
tasks:
  scan:
    estimate: turn
    observables: [z, x]
    bind:
      theta: {from: 0, to: pi, points: 5}
outputs:
  z: ${tasks.scan.values.z}
  x: ${tasks.scan.values.x}
"""


@ideal
def test_a_sweep_is_drawn_as_a_curve_against_the_values_swept(monkeypatch):
    _pictures()
    from qwl import plots

    drawn = []
    real = plots.save_sweep
    monkeypatch.setattr(plots, "save_sweep", lambda series, path, **kw: drawn.append((series, kw)) or real(series, path, **kw))
    sweep = (EX / "02-sweep.qwl.yaml").read_text()
    run = agent.simulate(document=sweep, inputs={"points": 3})
    out = agent.plot(kind="sweep", run_id=run["run_id"], output="histograms")        # counts: the share of 1
    assert pathlib.Path(out["image"]).read_bytes().startswith(PNG) and out["kind"] == "sweep" and out["points"] == 3
    assert out["outcome"] == "1" and out["outputs"] == ["histograms"] and "note" not in out
    assert out["x"]["name"] == "theta" and out["x"]["labels"] == ["0", "π/2", "π"]   # read from the run, input and all
    assert out["x"]["values"] == pytest.approx([0, math.pi / 2, math.pi])
    shares = [c.get("1", 0) / 1000 for c in run["outputs"]["histograms"]]
    assert out["series"] == [{"name": "share of 1", "values": shares}] and shares[0] == 0 and shares[-1] == 1
    assert drawn[-1][1]["shares"] and drawn[-1][1]["y_label"] == "share of shots that gave 1"
    assert "a sweep of 3 points (ideal simulator)" in drawn[-1][1]["title"]
    assert "table with a row for each value swept" in out["then"] and "displayed" in out["next"]
    zero = agent.plot(kind="sweep", run_id=run["run_id"], output="histograms", outcome="0")
    assert zero["series"][0]["values"] == pytest.approx([1 - s for s in shares])
    with pytest.raises(agent.ToolError, match="'last' of run .* is not a sweep's list of numbers or of counts"):
        agent.plot(kind="sweep", run_id=run["run_id"], output="last")
    with pytest.raises(agent.ToolError, match="'outcome' is one outcome of the run, such as '0', not '11'"):
        agent.plot(kind="sweep", run_id=run["run_id"], output="histograms", outcome="11")

    both = agent.simulate(document=TWO_QUESTIONS)                                    # numbers: every list, one picture
    out = agent.plot(kind="sweep", run_id=both["run_id"])
    assert out["outputs"] == ["z", "x"] and [s["name"] for s in out["series"]] == ["z", "x"]
    assert out["x"]["labels"] == ["0", "π/4", "π/2", "3π/4", "π"] and "outcome" not in out
    assert out["series"][0]["values"] == pytest.approx([1, 0.7071, 0, -0.7071, -1], abs=1e-3)
    one = agent.plot(kind="sweep", run_id=both["run_id"], output="x", x_label="the angle")
    assert one["outputs"] == ["x"] and one["x"]["name"] == "the angle" and drawn[-1][1]["y_label"] == "x"
    beside = agent.plot(kind="sweep", run_id=both["run_id"], output="z",
                        series=[{"name": "from counts", "values": [1, 0.7, -0.05, -0.73, -1]}])
    assert [(s["name"], s.get("beside", False)) for s in drawn[-1][0]] == [("z", False), ("from counts", True)]
    assert [s["name"] for s in beside["series"]] == ["z", "from counts"]
    with pytest.raises(agent.ToolError, match="'outcome' goes with an output that is counts"):
        agent.plot(kind="sweep", run_id=both["run_id"], outcome="1", output="z")
    with pytest.raises(agent.ToolError, match="different numbers of points .'z': 5, 'short': 2"):
        agent.plot(kind="sweep", run_id=both["run_id"], output="z", series=[{"name": "short", "values": [1, 2]}])

    grid = TWO_QUESTIONS.replace("theta: {from: 0, to: pi, points: 5}", "theta: [0.1, 0.2, 0.4]")
    listed = agent.plot(kind="sweep", run_id=agent.simulate(document=grid)["run_id"], output="z")
    assert listed["x"]["values"] == [0.1, 0.2, 0.4] and listed["x"]["labels"] == ["0.1", "0.2", "0.4"]
    bell = agent.simulate(document=BELL)
    with pytest.raises(agent.ToolError, match="has no output that is a sweep"):
        agent.plot(kind="sweep", run_id=bell["run_id"])


def test_a_sweep_of_numbers_given_and_how_angles_are_written():
    _pictures()
    from qwl import plots

    given = agent.plot(kind="sweep", series=[{"name": "energy", "values": [0.5, -0.25, -1]}], x=[0, 0.5, 1],
                       x_label="field")
    assert pathlib.Path(given["image"]).read_bytes().startswith(PNG) and "run_id" not in given
    assert given["x"] == {"name": "field", "values": [0.0, 0.5, 1.0], "labels": ["0", "0.5", "1"]}
    numbered = agent.plot(kind="sweep", series=[{"name": "a", "values": [1, 2]}, {"name": "b", "values": [2, 1]}])
    assert numbered["x"]["values"] == [0, 1] and numbered["x"]["labels"] == ["0", "1"] and numbered["points"] == 2
    for wrong, said in (({}, "from a finished run .run_id. or from 'series' given"),
                        ({"series": [{"name": "a", "values": []}]}, "'a' is a list of numbers"),
                        ({"series": [{"values": [1]}]}, "series 1 needs a 'name'"),
                        ({"series": [{"name": "a", "values": [[1, 2], [3, 4]]}]}, "a sweep on a grid"),
                        ({"series": [{"name": "a", "values": [1, 2]}], "x": [0]}, "'x' has 1 values and the series have 2"),
                        ({"series": [{"name": "a", "values": [1]}], "outcome": "1"}, "go with a run"),
                        ({"series": [{"name": str(i), "values": [1]} for i in range(7)]}, "at most 6 lines")):
        with pytest.raises(agent.ToolError, match=said):
            agent.plot(kind="sweep", **wrong)
    assert [plots.pi_label(v) for v in (0, math.pi, -math.pi / 2, 3 * math.pi / 8, 2 * math.pi, 1.0, 0.39)] == \
        ["0", "π", "-π/2", "3π/8", "2π", None, None]
    assert plots.sweep_labels([0, 0, 0]) == ["0", "0", "0"] and plots.sweep_labels([0, 1, 2]) == ["0", "1", "2"]
    assert plots.sweep_labels([math.pi / 3, 1.0]) == ["1.047", "1"]                  # one that is not: none are
    assert agent._span(0, 1, points=3) == [0, 0.5, 1] and agent._span(1, 100, points=3, log=True) == pytest.approx([1, 10, 100])
    assert agent._span(0, 1, step=0.25) == [0, 0.25, 0.5, 0.75, 1] and agent._span(2, 9, points=1) == [2.0]


def test_recommended_videos_are_one_picture_of_numbered_thumbnails(tmp_path, monkeypatch):
    _pictures()
    from matplotlib import pyplot

    from qwl import plots

    fetched = []

    def download(url, path):                     # stands in for i.ytimg.com: tests never reach the network
        fetched.append(url)
        figure = pyplot.figure(figsize=(4.8, 3.6))
        figure.savefig(path, format="png")
        pyplot.close(figure)
        return pathlib.Path(path)

    monkeypatch.setattr(plots, "_download", download)
    videos = [{"title": "Your First Quantum Experiment", "youtube_id": "kniiVC538nY"},
              {"title": "Entanglement in Action", "youtube_id": "GSsElSQgMbU"},
              {"title": "A video IBM hosts", "image": str(download("unused", tmp_path / "own.png"))}]
    fetched.clear()
    for n in (1, 2, 3):                          # one or two videos are a picture of one or two thumbnails
        out = agent.plot(kind="videos", videos=videos[:n])
        assert out["videos"] == n and pathlib.Path(out["image"]).read_bytes().startswith(PNG)
        assert "numbered list" in out["then"] and "not as an attachment to open" in out["next"]
    first, second = (f"https://i.ytimg.com/vi/{v}/hqdefault.jpg" for v in ("kniiVC538nY", "GSsElSQgMbU"))
    assert fetched == [first, first, second, first, second]                      # the file given is not downloaded
    with pytest.raises(agent.ToolError, match="at most 3 videos"):
        agent.plot(kind="videos", videos=videos + videos[:1])
    with pytest.raises(agent.ToolError, match="is not a YouTube video ID"):
        agent.plot(kind="videos", videos=[{"title": "x", "youtube_id": "../../etc"}])
    with pytest.raises(agent.ToolError, match="needs a 'title'"):
        agent.plot(kind="videos", videos=[{"youtube_id": "kniiVC538nY"}])
    with pytest.raises(agent.ToolError, match="give 'videos'"):
        agent.plot(kind="videos")

    def unreachable(url, path):
        raise OSError("Tunnel connection failed: 403 Forbidden")

    monkeypatch.setattr(plots, "_download", unreachable)
    with pytest.raises(agent.ToolError, match="the network has to allow i.ytimg.com"):
        agent.plot(kind="videos", videos=videos[:1])
    tool = next(t for t in mcp_server.TOOLS if t["name"] == "qwl_plot")
    assert tool["inputSchema"]["properties"]["videos"]["maxItems"] == plots.MOST_VIDEOS == 3


def test_a_real_machines_map_is_a_read_only_question_to_ibm_in_its_own_process(monkeypatch):
    asked = []
    monkeypatch.setattr(agent, "_ask_ibm", lambda arguments, timeout=90, question="backends":
                        asked.append((arguments, question)) or {"backend": "ibm_kingston", "path": arguments[-1]})
    out = agent.plot(kind="error_map", backend="ibm_kingston")
    assert asked == [(["--name", "ibm_kingston", "--kind", "error_map", "--path", out["image"]], "map")]
    assert out["image"].endswith("drawings/ibm_kingston-error_map.png") and "nothing was submitted" in out["source"]
    with pytest.raises(agent.ToolError, match="give 'backend'"):
        agent.plot(kind="gate_map")
    with pytest.raises(agent.ToolError, match="name the machine to draw"):
        agent.plot(kind="gate_map", backend="least_busy")


@pytest.mark.skipif(not have("qiskit_ibm_runtime", "matplotlib", "seaborn"), reason="qiskit-ibm-runtime and seaborn")
def test_maps_of_fake_devices_are_drawn_offline_and_ibms_map_question_draws_the_machine_it_reads(tmp_path, monkeypatch):
    import shutil

    from qwl import ibm, plots

    if not shutil.which("dot"):
        from qiskit.visualization import gate_map

        def no_graphviz(*args, **kwargs):
            raise RuntimeError("The 'Graphviz' library is required to use 'plot_coupling_map'.")

        monkeypatch.setattr(gate_map, "plot_gate_map", no_graphviz)
        with pytest.raises(agent.ToolError, match="need the Graphviz programs.*apt-get install -y graphviz"):
            agent.plot(kind="gate_map", backend="fake_manila")
        return
    for kind in ("gate_map", "error_map"):
        out = agent.plot(kind=kind, backend="fake_manila")
        assert pathlib.Path(out["image"]).read_bytes().startswith(PNG) and "offline" in out["source"]
    assert agent.plot(kind="gate_map", backend="FakeManilaV2")["backend"] == "FakeManilaV2"   # as simulators name it
    with pytest.raises(agent.ToolError, match="no fake device named 'fake_nowhere'"):
        agent.plot(kind="gate_map", backend="fake_nowhere")

    class Service:                           # stands in for IBM: answers with a fake device, submits nothing
        def backend(self, name):
            assert name == "ibm_kingston"
            return plots.fake_backend("fake_manila")

    found = ibm.draw_map(Service(), {"--name": "ibm_kingston", "--kind": "gate_map", "--path": str(tmp_path / "m.png")})
    assert found == {"backend": "ibm_kingston", "path": str(tmp_path / "m.png")}
    assert (tmp_path / "m.png").read_bytes().startswith(PNG)


def test_the_plot_tool_and_the_rules_that_point_to_it():
    from qwl import plots

    tool = next(t for t in mcp_server.TOOLS if t["name"] == "qwl_plot")
    assert tool["read_only"] and tool["inputSchema"]["required"] == ["kind"]
    assert tool["inputSchema"]["properties"]["kind"]["enum"] == list(plots.KINDS)
    assert plots.STATE_KINDS == {"bloch": 8, "qsphere": 6, "city": 4, "hinton": 4, "paulivec": 4}
    text = " ".join(mcp_server.INSTRUCTIONS.split())
    assert "call qwl_plot and show its picture the same way" in text
    assert "Mermaid chart stays the usual way" not in text                    # the picture is the usual histogram now
    assert "'histogram', the usual way to show the counts of a run" in tool["description"]
    extras = (pathlib.Path(__file__).parent.parent / "pyproject.toml").read_text()
    for extra in ("ideal", "ibm", "hpc"):
        assert '"seaborn"' in re.search(rf"^{extra} = \[(.*?)\]", extras, re.M | re.S).group(1), extra


def test_submit_is_off_unless_the_operator_turned_it_on_and_needs_the_planned_code(monkeypatch):
    planned = agent.plan(document=BELL, backend="ibm_kingston")
    assert planned["uses_qpu"] and "wait for their explicit approval" in planned["next"]
    code = planned["approval_code"]
    with pytest.raises(agent.ToolError, match="switched off on this server"):
        agent.submit(document=BELL, backend="ibm_kingston", approval_code=code)
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", True)
    with pytest.raises(agent.ToolError, match="give exactly one of 'approval_code'"):           # no code at all
        agent.submit(document=BELL, backend="ibm_kingston", approval_code=None)
    with pytest.raises(agent.ToolError, match="approval_code does not match"):                    # another machine
        agent.submit(document=BELL, backend="ibm_fez", approval_code=code)
    with pytest.raises(agent.ToolError, match="approval_code does not match"):                    # an edited workload
        agent.submit(document=BELL.replace("shots: 1024", "shots: 100000"), backend="ibm_kingston", approval_code=code)
    with pytest.raises(agent.ToolError, match="submit is for IBM backends"):
        agent.submit(document=BELL, approval_code=code)
    with pytest.raises(agent.ToolError, match="name one with 'backend'"):
        agent.dry_run(document=BELL)


def test_an_approved_submission_builds_the_ibm_script_and_starts_it(monkeypatch):
    """Everything up to starting the process; the process itself is not started, so IBM is never contacted."""
    if not have("qiskit_ibm_runtime"):
        pytest.skip("qiskit-ibm-runtime not installed")
    started = []
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", True)
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "stand-in-key-for-this-test")

    def launch(run_dir, record, extra):                              # records the run as the real one does, starts nothing
        record["pid"] = None
        (run_dir / "run.json").write_text(json.dumps(record))
        started.append((run_dir, record, extra))

    monkeypatch.setattr(agent, "_launch", launch)
    code = agent.plan(document=BELL, backend="ibm_kingston")["approval_code"]
    out = agent.submit(document=BELL, backend="ibm_kingston", approval_code=code)
    (run_dir, record, extra), = started
    assert out["run_id"] == run_dir.name and extra == ["--detach"]   # submit and stop: nothing waits on the queue
    script = (run_dir / "build" / "workload.py").read_text()
    assert "_service().backend('ibm_kingston')" in script and "_journal('readout', job, _loop)" in script
    assert record["command"][-1].endswith("workload.py") and record["approval_code"] == code
    assert "QISKIT_IBM_TOKEN" not in script and "token" not in json.dumps(record)
    assert "stand-in-key-for-this-test" not in script + json.dumps(record) + json.dumps(out)
    assert "pending_jobs_at_plan" not in record                      # no account here: the queue was not read


def test_the_queue_a_plan_saw_travels_with_the_run_and_spaces_its_check_backs(monkeypatch):
    """The plan's queue length is kept with the plan (outside the approval code) and recorded on the run it approves,
    so that a run queued behind a long queue is checked every 10 minutes and not every minute."""
    if not have("qiskit_ibm_runtime"):
        pytest.skip("qiskit-ibm-runtime not installed")
    started = []
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", True)
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "stand-in-key-for-this-test")
    unqueued = agent.plan(document=BELL, backend="ibm_kingston")["approval_code"]     # the queue not read
    monkeypatch.setattr(agent, "_queue", lambda a: ({"checked": True, "backend": "ibm_kingston", "pending_jobs": 450},
                                                     {"checked": False, "reason": "not asked in this test"}))

    def launch(run_dir, record, extra):
        record["pid"] = None
        (run_dir / "run.json").write_text(json.dumps(record))
        started.append(record)
    monkeypatch.setattr(agent, "_launch", launch)
    code = agent.plan(document=BELL, backend="ibm_kingston")["approval_code"]       # 450 jobs waiting
    assert code == unqueued                                          # the queue is not part of what the code covers
    plan = json.loads((agent.home() / "plans" / code / "plan.json").read_text())
    assert plan["pending_jobs"] == 450
    agent.submit(document=BELL, backend="ibm_kingston", approval_code=code)
    assert started[0]["pending_jobs_at_plan"] == 450


def test_a_run_in_a_session_holds_its_session_until_it_ends(monkeypatch):
    """A workload in mode: session keeps one process, and so one session, for the whole run. With --detach the
    script stops at each job not yet finished, which closes the session; a minimize would then open a session of
    its own for every evaluation, each waiting in IBM's queue again, as the service on Render would run it."""
    if not have("qiskit_ibm_runtime", "scipy"):
        pytest.skip("qiskit-ibm-runtime and scipy needed")
    started = []
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", True)
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "stand-in-key-for-this-test")

    def launch(run_dir, record, extra):                              # records the run as the real one does, starts nothing
        record["pid"] = None
        (run_dir / "run.json").write_text(json.dumps(record))
        started.append((run_dir.name, extra))

    monkeypatch.setattr(agent, "_launch", launch)
    vqe = (EX / "05-vqe.qwl.yaml").read_text()
    assert "mode: session" in vqe and "minimize" in vqe
    code = agent.plan(document=vqe, backend="ibm_kingston")["approval_code"]
    run_id = agent.submit(document=vqe, backend="ibm_kingston", approval_code=code)["run_id"]
    assert started[-1] == (run_id, [])                               # held: not stopped at each job
    (agent.home() / "runs" / run_id / "state").mkdir(parents=True, exist_ok=True)
    (agent.home() / "runs" / run_id / "state" / "events.jsonl").write_text(
        json.dumps({"event": "run_failed", "error": "the machine went away"}) + "\n")
    agent.collect(run_id, resume=True)                               # continued after an interruption: held again
    assert started[-1] == (run_id, ["--resume"])
    batch = vqe.replace("mode: session", "mode: batch")              # a batch is not held: its jobs need no process
    code = agent.plan(document=batch, backend="ibm_kingston")["approval_code"]
    agent.submit(document=batch, backend="ibm_kingston", approval_code=code)
    assert started[-1][1] == ["--detach"]


SLOW = """
qwl: "0.3"
name: slow
tasks:
  first: {compute: {python: "json:dumps"}, args: {obj: 1}}
  wait:
    launch: [python, -c, "import time, sys; time.sleep(float(open(sys.argv[1]).read())); print(7)", "${inputs.delay_file}"]
    capture: json
    needs: [first]
inputs: {delay_file: delay.txt}
outputs: {answer: "${tasks.wait.result}"}
"""


def wait_for(run_id, statuses, seconds=60):
    deadline = time.time() + seconds
    while time.time() < deadline:
        state = agent.collect(run_id)
        if state["status"] in statuses:
            return state
        time.sleep(0.3)
    raise AssertionError(f"run {run_id} is still {state['status']}")


@pytest.mark.skipif(not have("qiskit", "numpy"), reason="generated scripts need qiskit and numpy")
def test_background_runs_are_followed_interrupted_and_resumed(monkeypatch, tmp_path):
    """The process handling behind qwl_submit and qwl_collect, exercised with a classical workload."""
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", True)
    delay = tmp_path / "delay.txt"                                   # how long the program sleeps, changed between runs

    def start(seconds):
        delay.write_text(str(seconds))
        _, a = agent._analysis(SLOW, None, {"delay_file": str(delay)})
        run_dir = agent._new_run(a)
        record = {"run_id": run_dir.name, "name": "slow", "backend": None, "started": "now",
                  "command": agent._build(a, run_dir)}
        agent._launch(run_dir, record, [])
        return run_dir.name

    quick = start(0.2)
    done = wait_for(quick, {"completed"})
    assert done["outputs"] == {"answer": 7} and done["tasks_completed"] == ["first", "wait"]

    slow = start(30)
    while "first" not in wait_for(slow, {"running"})["tasks_completed"]:
        time.sleep(0.2)
    pid = json.loads((agent.home() / "runs" / slow / "run.json").read_text())["pid"]
    os.killpg(pid, signal.SIGKILL)                                   # the machine went away mid-run
    state = wait_for(slow, {"interrupted", "failed"})
    assert "resume=true" in state["next"]
    delay.write_text("0.2")                                          # the rest is quick; the first task is kept
    record_file = agent.home() / "runs" / slow / "run.json"
    record = json.loads(record_file.read_text())
    record["command"][0] = "/gone/after/an/update/python"            # the install was refreshed since the run began
    record_file.write_text(json.dumps(record))
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", False)
    with pytest.raises(agent.ToolError, match="submitting is switched off"):
        agent.collect(slow, resume=True)
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", True)
    script = pathlib.Path(record["command"][1])                      # looks like a script built before --detach
    script.write_text(script.read_text().replace('"--detach"', "'--detach'"))
    launched = []
    launch = agent._launch
    monkeypatch.setattr(agent, "_launch", lambda d, r, extra: launched.append(extra) or launch(d, r, extra))
    assert agent.collect(slow, resume=True)["status"] in ("running", "completed")
    assert launched == [["--resume"]]                                # so it is continued the way it understands
    done = wait_for(slow, {"completed"})
    events = [json.loads(line) for line in (agent.home() / "runs" / slow / "state" / "events.jsonl").read_text().splitlines()]
    assert [e["task"] for e in events if e["event"] == "task_started"].count("first") == 1     # not run twice
    listed = agent.collect()["runs"]
    assert {r["run_id"] for r in listed} == {quick, slow} and all(r["status"] == "completed" for r in listed)
    with pytest.raises(agent.ToolError, match="no run"):
        agent.collect("../../etc")


def test_a_run_reports_the_machine_it_used_and_each_job_once(monkeypatch):
    """A least_busy run names the machine the script chose; a job re-attached on resume is listed once."""
    run_dir = agent.home() / "runs" / "bell-then"
    (run_dir / "state").mkdir(parents=True)
    (run_dir / "run.json").write_text(json.dumps(
        {"run_id": "bell-then", "name": "bell", "backend": "least_busy", "started": "then", "pid": None}))
    assert agent.collect("bell-then")["backend"] == "least_busy"            # nothing chosen yet
    lines = [{"event": "backend_selected", "backend": "ibm_quiet"},
             {"event": "job_submitted", "task": "readout", "job_id": "d1abc", "iteration": None},
             {"event": "backend_selected", "backend": "ibm_quiet"},           # resumed: written by an older script
             {"event": "job_submitted", "task": "readout", "job_id": "d1abc", "iteration": None}]
    (run_dir / "state" / "events.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
    state = agent.collect("bell-then")
    assert state["backend"] == "ibm_quiet" and state["backend_requested"] == "least_busy"
    assert state["jobs"] == [{"task": "readout", "job_id": "d1abc"}]
    assert agent._machine("ibm_kingston", lines[:0]) == {"backend": "ibm_kingston"}
    assert agent._machine("ibm_quiet", lines) == {"backend": "ibm_quiet"}      # named and used: nothing to add


# ------------------------------------------------------------ backends and queues
class _Status:
    def __init__(self, operational, pending_jobs, status_msg="active"):
        self.operational, self.pending_jobs, self.status_msg = operational, pending_jobs, status_msg


class _Backend:
    def __init__(self, name, qubits, status):
        self.name, self.num_qubits, self._status = name, qubits, status

    def status(self):
        if isinstance(self._status, Exception):
            raise self._status
        return self._status


class _Service:
    """Stands in for IBMQuantumComputeService: the same two methods, no network."""

    def __init__(self):
        self.asked = []
        self.all = [_Backend("ibm_busy", 156, _Status(True, 4200)),
                    _Backend("ibm_down", 156, _Status(False, 3, "maintenance")),
                    _Backend("ibm_quiet", 133, _Status(True, 12)),
                    _Backend("ibm_held", 156, _Status(True, 1, "maintenance")),    # takes a job, runs it later
                    _Backend("ibm_small", 27, _Status(True, 0)),
                    _Backend("ibm_odd", 156, RuntimeError("no status"))]

    def backends(self, **filters):
        self.asked.append(("backends", filters))
        return [b for b in self.all if b.num_qubits >= filters.get("min_num_qubits", 0)]

    def backend(self, name):
        self.asked.append(("backend", name))
        return next(b for b in self.all if b.name == name)


def test_backends_are_listed_least_busy_first_and_unusable_ones_last():
    from qwl import ibm

    service = _Service()
    listed = ibm.rows(service)
    assert [(r["name"], r["pending_jobs"]) for r in listed] == [
        ("ibm_small", 0), ("ibm_quiet", 12), ("ibm_busy", 4200), ("ibm_held", 1), ("ibm_down", 3), ("ibm_odd", None)]
    assert listed[0] == {"name": "ibm_small", "qubits": 27, "operational": True, "pending_jobs": 0, "status": "active",
                         "ready": True}
    assert listed[3]["operational"] is True and listed[3]["ready"] is False    # shortest queue, but in maintenance
    assert listed[4]["operational"] is False and listed[4]["status"] == "maintenance"
    assert listed[5]["status"] == "unknown (RuntimeError)"              # one unreadable machine does not hide the rest
    big = ibm.rows(service, min_qubits=100)
    assert [r["name"] for r in big] == ["ibm_quiet", "ibm_busy", "ibm_held", "ibm_down", "ibm_odd"]
    assert service.asked[-1] == ("backends", {"min_num_qubits": 100})
    assert [r["name"] for r in ibm.rows(service, name="ibm_busy")] == ["ibm_busy"]
    assert service.asked[-1] == ("backend", "ibm_busy")                  # one machine: one question
    assert [r["name"] for r in ibm.rows(service, min_qubits=100, name="least_busy")] == ["ibm_quiet"]


@pytest.mark.skipif(not have("qiskit_ibm_runtime"), reason="qiskit-ibm-runtime not installed")
def test_each_machine_says_what_it_is_and_its_calibration_comes_only_with_details():
    import warnings

    from qwl import ibm

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from qiskit_ibm_runtime.fake_provider import FakeFez, FakeSherbrooke
        fez, sherbrooke = FakeFez(), FakeSherbrooke()
    assert ibm.describe(fez) == {"processor": "Heron r2", "two_qubit_gate": "CZ", "clops": 195000,
                                 "dynamic_circuits": True, "online_since": "2024-05-14"}
    assert ibm.describe(sherbrooke)["processor"] == "Eagle r3" and ibm.describe(sherbrooke)["two_qubit_gate"] == "ECR"
    measured = ibm.calibration(fez)
    assert measured["available"] and 0 < measured["median_two_qubit_error"] < 0.02
    assert 0 < measured["median_readout_error"] < 0.05 and 50 < measured["median_t1_us"] < 1000
    assert measured["calibrated"].startswith("2025-")

    class Service:                                   # fake devices stand in for IBM's machines: no network
        def backends(self, **filters):
            return [fez, sherbrooke]

    plain = ibm.rows(Service())
    assert {r["processor"] for r in plain} == {"Heron r2", "Eagle r3"} and not any("calibration" in r for r in plain)
    detailed = ibm.rows(Service(), details=True)
    assert all(r["calibration"]["available"] for r in detailed)
    assert ibm.describe(object()) == {}              # a machine whose configuration cannot be read: no fields, no error


def test_the_backends_tool_asks_for_calibration_only_with_details_and_the_plan_names_the_processor(monkeypatch):
    canned = [{"name": "ibm_fez", "qubits": 156, "operational": True, "pending_jobs": 5, "status": "active",
               "ready": True, "processor": "Heron r2", "two_qubit_gate": "CZ"}]
    asked = []
    monkeypatch.setattr(agent, "_ask_ibm", lambda arguments, timeout=90: asked.append((arguments, timeout)) or canned)
    agent.backends()
    agent.backends(min_qubits=100, details=True)
    assert asked == [([], 90), (["--min-qubits", "100", "--details", "1"], 180)]
    monkeypatch.setattr(agent, "account_configured", lambda: True)
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "stand-in-key-for-this-test")
    assert agent.plan(document=BELL, backend="ibm_fez")["queue"]["processor"] == "Heron r2"
    tool = next(t for t in mcp_server.TOOLS if t["name"] == "qwl_backends")
    assert tool["inputSchema"]["properties"]["details"]["type"] == "boolean"
    text = " ".join(mcp_server.INSTRUCTIONS.split())
    assert "a small table (backend with its processor, such as ibm_fez (Heron r2), shots, jobs waiting" in text
    assert "When listing quantum computers, give each one's processor (family and revision, such as Heron r2)" in text
    assert "call qwl_backends with details, and weigh the machines against the workload" in text
    assert "Recommend one and say why, and leave the choice to the person" in text


def test_the_backends_tool_and_the_queue_line_in_a_plan(monkeypatch):
    canned = [{"name": "ibm_kingston", "qubits": 156, "operational": True, "pending_jobs": 37, "status": "active",
               "ready": True}]
    asked = []
    monkeypatch.setattr(agent, "_ask_ibm", lambda arguments, timeout=90: asked.append(arguments) or canned)
    out = agent.backends(min_qubits=100)
    assert out["backends"] == canned and asked == [["--min-qubits", "100"]] and "change from minute to minute" in out["note"]

    # A plan checks the queue only when an account is set up here; otherwise it stays offline and instant.
    monkeypatch.setattr(agent, "account_configured", lambda: False)
    offline = agent.plan(document=BELL, backend="ibm_kingston")
    assert offline["queue"] == {"checked": False, "reason": "no IBM Quantum account is set up where QWL runs"}
    assert len(asked) == 1
    monkeypatch.setattr(agent, "account_configured", lambda: True)
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "stand-in-key-for-this-test")
    online = agent.plan(document=BELL, backend="ibm_kingston")
    assert online["queue"] == {"checked": True, "backend": "ibm_kingston", "qubits": 156, "operational": True,
                               "pending_jobs": 37, "status": "active", "ready": True}
    canned[0].update(status="maintenance", ready=False)                  # still takes jobs, but will hold this one
    held = agent.plan(document=BELL, backend="ibm_kingston")["queue"]
    assert "'maintenance', not 'active'" in held["warning"] and "before they approve" in held["warning"]
    canned[0].update(status="active", ready=True)
    assert asked[-1][:3] == ["--name", "ibm_kingston", "--circuits"]     # the same question carries the circuits
    assert online["approval_code"] == offline["approval_code"]           # the queue is information, not part of the plan
    picked = agent.plan(document=BELL.replace("  seed: 37", "  seed: 37\n  min_qubits: 100"), backend="least_busy")
    assert asked[-1][:4] == ["--name", "least_busy", "--min-qubits", "100"] and "chosen again when the run starts" in picked["queue"]["note"]
    assert "queue" not in agent.plan(document=BELL)                      # a simulator has no queue

    def failing(arguments, timeout=90):
        raise agent.ToolError("IBM Quantum did not answer within 60 seconds")

    monkeypatch.setattr(agent, "_ask_ibm", failing)
    slow = agent.plan(document=BELL, backend="ibm_kingston")
    assert slow["valid"] and slow["queue"]["checked"] is False and "did not answer" in slow["queue"]["reason"]


def test_a_host_that_cannot_be_reached_is_named_instead_of_blaming_the_key(monkeypatch):
    """IBM's clients report a blocked host as a problem with the credentials. QWL says which host it was."""
    from qwl import hosts

    serverless = ("QiskitServerlessException: Credentials couldn't be verified: | Message: Could not reach the "
                  "Functions service. Check your network connection.")
    said = hosts.network_hint(serverless)
    assert said.startswith("qiskit-serverless.quantum.ibm.com could not be reached from here")
    assert "not of the key" in said and "have qiskit-serverless.quantum.ibm.com allowed" in said
    storage = ("ProxyError: HTTPSConnectionPool(host='s3.us-east.cloud-object-storage.appdomain.cloud', port=443): Max "
               "retries exceeded with url: /bucket/result (Caused by ProxyError('Unable to connect to proxy'))")
    said = hosts.network_hint(storage)
    assert said.startswith("s3.us-east.cloud-object-storage.appdomain.cloud could not be reached from here")
    assert "the host depends on the region" in said
    try:                                                    # an exception, with the one that caused it
        try:
            raise OSError("HTTPSConnectionPool(host='iam.cloud.ibm.com', port=443): Max retries exceeded")
        except OSError as cause:
            raise RuntimeError("could not sign in") from cause
    except RuntimeError as exc:
        assert hosts.network_hint(exc).startswith("iam.cloud.ibm.com could not be reached from here")
    assert hosts.network_hint("ConnectionError: timed out").startswith("IBM could not be reached from here")
    assert "two common causes" in hosts.network_hint("InvalidAccountError: 'Unable to retrieve instances.'")
    assert hosts.network_hint("IBMNotAuthorizedError: 401 the token has no access") == ""        # that one is the key
    assert hosts.network_hint(ValueError("shots must be positive")) == ""

    # The question a plan or 'qwl backends' asks: the answer names the host first, then what the client said.
    monkeypatch.setenv("QISKIT_IBM_TOKEN", SECRET)

    class Answered:
        stdout, stderr = json.dumps({"error": storage.replace("s3.us-east.cloud-object-storage.appdomain.cloud",
                                                              "quantum.cloud.ibm.com")}), ""

    monkeypatch.setattr(agent.subprocess, "run", lambda *a, **k: Answered())
    with pytest.raises(agent.ToolError) as failure:
        agent.backends()
    text = str(failure.value)
    assert text.startswith("quantum.cloud.ibm.com could not be reached from here") and "(IBM's client reported: ProxyError" in text
    assert SECRET not in text


class _Account(_Service):
    """An account as IBM's client describes it: its instances with their plans, and its backends, mocks included."""

    def __init__(self, plan="premium", mocks=True):
        super().__init__()
        self.plan, self.mocks = plan, mocks

    def active_instance(self):
        return "crn:v1:bluemix:public:quantum-computing:us-east:a/0123abc:4567def::"

    def instances(self):
        return [{"crn": self.active_instance(), "plan": self.plan, "name": "my-instance"},
                {"crn": "crn:v1:bluemix:public:quantum-computing:eu-de:a/89ab:cdef::", "plan": "open", "name": "other"}]

    def backends(self, include_mocks=False, **filters):
        found = super().backends(**filters)
        return found + ([_Backend("mock_busy", 156, _Status(True, 0))] if include_mocks and self.mocks else [])


class _Reads:
    """A client of the Functions service that can be read from. Anything else it is asked to do fails the test."""

    def __init__(self, listed, error=None):
        self.listed, self.error, self.asked = listed, error, []

    def __call__(self):
        return self

    def list(self):
        self.asked.append("list")
        if self.error:
            raise self.error
        return self.listed

    def __getattr__(self, name):
        raise AssertionError(f"the account report called {name}(): it only reads")


def test_the_account_report_reads_and_never_guesses(monkeypatch, capsys):
    """Whether an account can use managed workflows or Functions could only be found out by uploading one."""
    from qwl import ibm

    workflows, functions = _Reads(["n2-sqd"]), _Reads(["ibm/circuit-function", "q-ctrl/optimization-solver"])
    out = ibm.account(_Account(), workflows=workflows, functions=functions)
    assert out["plan"] == "premium" and out["instances"] == 2              # the plan of the instance in use
    services = out["services"]
    assert services["job_service"] == {"available": "yes", "basis": "6 backend(s) can be used by this instance"}
    assert services["dry_runs"]["available"] == "yes" and "1 mock device(s)" in services["dry_runs"]["basis"]
    assert services["managed_workflows"] == {"available": "yes", "basis": "1 managed workflow(s) are uploaded for this account"}
    assert services["functions_catalog"]["available"] == "yes" and "2 catalog function(s)" in services["functions_catalog"]["basis"]
    assert workflows.asked == functions.asked == ["list"]                   # it listed, and did nothing else
    assert "nothing was uploaded, run or created" in out["note"]
    dumped = json.dumps(out)
    assert "0123abc" not in dumped and "my-instance" not in dumped         # neither the instance's CRN nor its name

    # What reading cannot settle is "unknown", with what was found; a refusal is "no"; a blocked host is named.
    refused = PermissionError("403 Forbidden: this plan has no access to the Functions service")
    blocked = ConnectionError("HTTPSConnectionPool(host='qiskit-serverless.quantum.ibm.com', port=443): Max retries exceeded")
    out = ibm.account(_Account(plan="open", mocks=False), workflows=_Reads([]), functions=_Reads([], refused))
    services = out["services"]
    assert out["plan"] == "open" and services["dry_runs"]["available"] == "no"
    assert services["managed_workflows"]["available"] == "unknown"
    assert "Whether the account may upload one cannot be read" in services["managed_workflows"]["basis"]
    assert services["functions_catalog"]["available"] == "no" and "IBM refused the question" in services["functions_catalog"]["basis"]
    out = ibm.account(_Account(), workflows=_Reads([], blocked), functions=_Reads([]))
    assert out["services"]["managed_workflows"]["available"] == "unknown"
    assert out["services"]["managed_workflows"]["basis"].startswith("qiskit-serverless.quantum.ibm.com could not be reached")
    assert out["services"]["functions_catalog"] == {"available": "no", "basis": "the catalog offers this account no function"}

    class Old(_Account):                                                   # a client that cannot list mock devices
        def backends(self, **filters):
            return _Service.backends(self, **filters)

        def instances(self):
            raise RuntimeError("instances cannot be listed")

    out = ibm.account(Old(), workflows=_Reads([]), functions=_Reads([]))
    assert out["plan"] == "unknown" and out["services"]["dry_runs"]["available"] == "unknown"

    # 'qwl status' contacts nobody unless asked to; asked, it adds what IBM answered.
    monkeypatch.setenv("QISKIT_IBM_TOKEN", SECRET)
    asked = []

    def ask(arguments, timeout=90, question="backends"):
        asked.append(question)
        return ibm.account(_Account(), workflows=_Reads(["n2-sqd"]), functions=_Reads([]))

    monkeypatch.setattr(agent, "_ask_ibm", ask)
    assert "ibm_online" not in agent.status() and not asked
    online = agent.status(online=True)
    assert asked == ["account"] and online["ibm_online"]["checked"] is True and online["ibm_online"]["plan"] == "premium"
    assert online["ibm_reachable"].startswith("yes") and SECRET not in json.dumps(online)
    tool = rpc("tools/call", {"name": "qwl_status", "arguments": {"online": True}})["result"]["structuredContent"]
    assert tool["ibm_online"]["services"]["managed_workflows"]["available"] == "yes"
    assert "ibm_online" not in rpc("tools/call", {"name": "qwl_status", "arguments": {}})["result"]["structuredContent"]
    assert cli.main(["status", "--online"]) == 0
    assert json.loads(capsys.readouterr().out)["ibm_online"]["services"]["dry_runs"]["available"] == "yes"

    def unreachable(arguments, timeout=90, question="backends"):
        raise agent.ToolError("quantum.cloud.ibm.com could not be reached from here")

    monkeypatch.setattr(agent, "_ask_ibm", unreachable)
    offline = agent.status(online=True)
    assert offline["ibm_online"] == {"checked": False, "reason": "quantum.cloud.ibm.com could not be reached from here"}
    assert offline["ibm_reachable"].startswith("no: quantum.cloud.ibm.com")


def test_asking_about_backends_without_an_account_says_what_to_do(tmp_path, monkeypatch):
    if not have("qiskit_ibm_runtime"):
        pytest.skip("qiskit-ibm-runtime not installed")
    monkeypatch.setenv("HOME", str(tmp_path))                            # no saved account, no token in the environment
    monkeypatch.delenv("QISKIT_IBM_TOKEN", raising=False)
    assert agent.account_configured() is False
    (tmp_path / ".qiskit").mkdir()
    (tmp_path / ".qiskit" / "qiskit-ibm.json").write_text("{}")          # the empty file the client leaves behind
    assert agent.account_configured() is False
    with pytest.raises(agent.ToolError) as failure:
        agent.backends()
    assert "No IBM Quantum account is set up where QWL runs" in str(failure.value)
    assert "Do not read, print or repair the key yourself" in str(failure.value)
    assert cli.main(["backends"]) == 1
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "stand-in")
    assert agent.account_configured() is True


SECRET = "Zx9-THIS-IS-A-STAND-IN-KEY-of-44-characters-"


@pytest.mark.parametrize("token,instance,problem", [
    ("${QISKIT_IBM_TOKEN}", None, "QISKIT_IBM_TOKEN looks like a placeholder that was never filled in"),
    ("$QISKIT_IBM_TOKEN", None, "QISKIT_IBM_TOKEN looks like a placeholder that was never filled in"),
    ('"' + SECRET + '"', None, "QISKIT_IBM_TOKEN has quotes or braces around it"),
    ("'" + SECRET + "'", None, "QISKIT_IBM_TOKEN has quotes or braces around it"),
    (SECRET + "\n", None, "QISKIT_IBM_TOKEN has spaces or a line break at the start or end"),
    (SECRET, "${QISKIT_IBM_INSTANCE}", "QISKIT_IBM_INSTANCE looks like a placeholder that was never filled in"),
])
def test_malformed_credentials_are_explained_before_ibm_is_contacted(monkeypatch, token, instance, problem):
    """The case seen on a Grok Bot: the server process held something that was not the key."""
    monkeypatch.setenv("QISKIT_IBM_TOKEN", token)
    monkeypatch.delenv("QISKIT_IBM_INSTANCE", raising=False)
    if instance:
        monkeypatch.setenv("QISKIT_IBM_INSTANCE", instance)
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", True)
    asked = []
    monkeypatch.setattr(agent.subprocess, "run", lambda *a, **k: asked.append(a))     # nothing may be started
    monkeypatch.setattr(agent, "_launch", lambda *a: asked.append(a))
    code = agent.plan(document=BELL, backend="ibm_kingston")["approval_code"]
    for call in (lambda: agent.backends(),
                 lambda: agent.dry_run(document=BELL, backend="ibm_kingston"),
                 lambda: agent.submit(document=BELL, backend="ibm_kingston", approval_code=code)):
        with pytest.raises(agent.ToolError) as failure:
            call()
        text = str(failure.value)
        assert problem in text and "Do not read, print or repair the key yourself" in text
        assert f"Server process {os.getpid()}" in text and SECRET not in text
    assert asked == []
    queue = agent.plan(document=BELL, backend="ibm_kingston")["queue"]
    assert queue["checked"] is False and "call qwl_status" in queue["reason"]


def test_status_describes_the_setup_and_never_the_secrets(monkeypatch):
    monkeypatch.setenv("QISKIT_IBM_TOKEN", SECRET)
    monkeypatch.setenv("QISKIT_IBM_INSTANCE", "crn:v1:bluemix:public:quantum-computing:us-east:a/0123:4567::")
    out = agent.status()
    assert out["process"]["pid"] == os.getpid() and out["process"]["started"] == agent.STARTED
    assert out["submit_enabled"] is False and out["language"] == "0.3"
    assert out["ibm_account"] == {"QISKIT_IBM_TOKEN": "set and well formed", "QISKIT_IBM_INSTANCE": "set and well formed",
                                  "saved_accounts": out["ibm_account"]["saved_accounts"],
                                  "source": "environment variables", "usable": True}
    dumped = json.dumps(out)
    assert SECRET not in dumped and "0123:4567" not in dumped
    # Nor the key's length. Looked for in the account section only: the rest holds a process ID, a start time and
    # a folder path, where the same digits turn up by chance (pytest's 44th temporary folder made this test fail).
    assert str(len(SECRET)) not in json.dumps(out["ibm_account"])
    assert set(out["packages"]) == {"qiskit", "qiskit-aer", "qiskit-ibm-runtime", "samplomatic"}
    # Set up is not the same as reachable: the report contacts nobody, and says which hosts IBM's client needs.
    assert out["ibm_set_up"] is have("qiskit_ibm_runtime") and out["ibm_reachable"].startswith("not checked")
    assert len(out["ibm_hosts"]) == 4 and "globalcatalog.cloud.ibm.com" in out["ibm_hosts"]
    shell = agent.status(server=False)                      # 'qwl status': no server, so no server flag to misread
    assert "submit_enabled" not in shell and "process" not in shell and "--approve CODE" in shell["hardware_runs"]
    assert agent._network("InvalidAccountError: 'Unable to retrieve instances. Please check that you are using a "
                          "valid API token.'") and agent._network("ProxyError('Tunnel connection failed: 403')")
    assert not agent._network("IBMNotAuthorizedError: 401 the token has no access to the instance")
    # The hosts, feature by feature: managed workflows and the Functions catalog reach more than a run on a backend.
    listed = out["hosts"]
    assert set(listed) == {"job_service", "managed_workflows", "functions_catalog", "result_storage"}
    assert listed["job_service"]["hosts"] == out["ibm_hosts"]
    for feature in ("managed_workflows", "functions_catalog"):
        assert listed[feature]["hosts"][0] == "qiskit-serverless.quantum.ibm.com" and len(listed[feature]["hosts"]) == 5
    storage = listed["result_storage"]                      # the region is read out of the instance's CRN, and only that
    assert storage["hosts"] == ["s3.us-east.cloud-object-storage.appdomain.cloud"] and "for us-east" in storage["note"]
    monkeypatch.setenv("QISKIT_IBM_INSTANCE", "an-instance-by-name")
    unknown = agent.status()["hosts"]["result_storage"]     # an instance given by name: the region is not known here
    assert unknown["hosts"] == ["s3.<region>.cloud-object-storage.appdomain.cloud"] and "replace <region>" in unknown["note"]
    monkeypatch.setenv("QISKIT_IBM_INSTANCE", "crn:v1:bluemix:public:quantum-computing:eu-de:a/0123abc:4567def::")
    monkeypatch.setenv("IBM_SERVERLESS_HOST_URL_OVERRIDE", "https://serverless.example.test/api")
    there = agent.status()["hosts"]
    assert there["result_storage"]["hosts"] == ["s3.eu-de.cloud-object-storage.appdomain.cloud"]
    assert "a likely host, not a certain one" in there["result_storage"]["note"]
    assert there["managed_workflows"]["hosts"][0] == "serverless.example.test"            # where the client was pointed
    assert "0123abc" not in json.dumps(agent.status()) and "4567def" not in json.dumps(agent.status())   # only the region
    monkeypatch.setenv("QISKIT_IBM_INSTANCE", "crn:v1:bluemix:public:quantum-computing:us-east:a/0123:4567::")
    monkeypatch.delenv("IBM_SERVERLESS_HOST_URL_OVERRIDE")
    monkeypatch.setenv("QISKIT_IBM_TOKEN", '"' + SECRET + '"')
    bad = agent.status()
    assert bad["ibm_set_up"] is False and bad["ibm_account"]["usable"] is False
    assert bad["ibm_account"]["QISKIT_IBM_TOKEN"] == "has quotes or braces around it" and SECRET not in json.dumps(bad)
    assert rpc("tools/call", {"name": "qwl_status", "arguments": {}})["result"]["structuredContent"]["qwl"] == out["qwl"]


# ------------------------------------------------------------ MCP server
def rpc(method, params=None, ident=1):
    return mcp_server.handle({"jsonrpc": "2.0", "id": ident, "method": method, "params": params or {}})


def test_mcp_protocol_basics():
    init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}})
    assert init["result"]["protocolVersion"] == "2025-06-18" and init["result"]["capabilities"] == {"tools": {}}
    assert init["result"]["serverInfo"]["name"] == "qwl" and "WAIT for their explicit approval" in init["result"]["instructions"]
    assert rpc("initialize", {"protocolVersion": "2099-01-01"})["result"]["protocolVersion"] == mcp_server.PROTOCOL_VERSIONS[0]
    assert mcp_server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert rpc("ping")["result"] == {}
    assert rpc("resources/list")["error"]["code"] == -32601
    tools = rpc("tools/list")["result"]["tools"]
    assert [t["name"] for t in tools] == ["qwl_card", "qwl_status", "qwl_validate", "qwl_draw", "qwl_code", "qwl_plot", "qwl_simulate", "qwl_plan",
                                          "qwl_backends", "qwl_dry_run", "qwl_submit", "qwl_templates", "qwl_course",
                                          "qwl_course_step", "qwl_collect"]
    listing = next(t for t in tools if t["name"] == "qwl_backends")
    assert listing["annotations"]["readOnlyHint"] is True and "submits nothing" in listing["description"]
    for t in tools:
        assert t["inputSchema"]["type"] == "object" and t["description"]
    submit = next(t for t in tools if t["name"] == "qwl_submit")
    assert "USES QPU TIME" in submit["description"] and submit["inputSchema"]["required"] == ["backend"]
    assert {"approval_code", "template"} <= set(submit["inputSchema"]["properties"])     # one of the two, checked
    assert submit["annotations"]["readOnlyHint"] is False


def test_mcp_tool_calls_return_text_and_structured_results():
    ok = rpc("tools/call", {"name": "qwl_validate", "arguments": {"document": BELL}})["result"]
    assert ok["isError"] is False and ok["structuredContent"]["valid"] is True
    assert json.loads(ok["content"][0]["text"]) == ok["structuredContent"]
    bad = rpc("tools/call", {"name": "qwl_validate", "arguments": {"document": BELL, "shots": 3}})["result"]
    assert bad["isError"] is True and "unknown argument(s) ['shots']" in bad["structuredContent"]["error"]
    assert rpc("tools/call", {"name": "nope", "arguments": {}})["result"]["isError"] is True
    refused = rpc("tools/call", {"name": "qwl_submit", "arguments": {
        "document": BELL, "backend": "ibm_kingston", "approval_code": "0" * 12}})["result"]
    assert refused["isError"] is True and "switched off" in refused["structuredContent"]["error"]
    card = rpc("tools/call", {"name": "qwl_card", "arguments": {}})["result"]["structuredContent"]["card"]
    assert card.startswith("# QWL 0.3 language card")


def test_the_wire_carries_only_protocol_messages(tmp_path):
    """Start the real server process and speak raw JSON-RPC to it: one line in, one line out."""
    proc = subprocess.Popen([sys.executable, "-m", "qwl.cli", "mcp", "--home", str(tmp_path / "h")],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"},
             {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
              "params": {"name": "qwl_plan", "arguments": {"document": BELL, "backend": "ibm_kingston"}}}]
    out, err = proc.communicate("\n".join(json.dumps(m) for m in lines) + "\nnot json\n", timeout=60)
    replies = [json.loads(line) for line in out.splitlines()]
    assert [r.get("id") for r in replies] == [1, 2, None] and replies[2]["error"]["code"] == -32700
    assert replies[1]["result"]["structuredContent"]["approval_code"]
    assert "QPU submission disabled" in err and proc.returncode == 0


@client
def test_a_real_mcp_client_can_define_check_and_simulate_a_workload(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    field = lambda obj, snake, camel: getattr(obj, snake, None) if hasattr(obj, snake) else getattr(obj, camel)  # noqa: E731

    async def conversation(args):
        params = StdioServerParameters(command=sys.executable, args=["-m", "qwl.cli", "mcp", "--home", str(tmp_path / "h"), *args])
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                names = [t.name for t in (await session.list_tools()).tools]

                async def call(name, **arguments):
                    result = await session.call_tool(name, arguments)
                    return field(result, "is_error", "isError"), json.loads(result.content[0].text)

                draft = BELL.replace("cx: [0, 1]", "cnot: [0, 1]")              # an agent's plausible first attempt
                _, first = await call("qwl_validate", document=draft)
                _, fixed = await call("qwl_validate", document=BELL)
                _, simulated = await call("qwl_simulate", document=BELL)
                _, planned = await call("qwl_plan", document=BELL, backend="ibm_kingston")
                refused = await call("qwl_submit", document=BELL, backend="ibm_kingston",
                                     approval_code=planned["approval_code"])
                wrong = await call("qwl_submit", document=BELL, backend="ibm_kingston", approval_code="nope")
                return field(init, "server_info", "serverInfo").name, names, first, fixed, simulated, planned, refused, wrong

    server, names, first, fixed, simulated, planned, refused, wrong = asyncio.run(conversation([]))
    assert server == "qwl" and "qwl_submit" in names and len(names) == 15
    assert first["valid"] is False and "unknown gate 'cnot'" in first["errors"][0]["message"]
    assert "cx" in first["errors"][0]["message"]                               # the message carries the fix
    assert fixed["valid"] is True
    assert simulated["outputs"]["histogram"] == {"00": 533, "11": 491}
    assert planned["uses_qpu"] is True
    assert refused[0] is True and "switched off" in refused[1]["error"]
    *_, wrong = asyncio.run(conversation(["--allow-submit"]))
    assert wrong[0] is True and "approval_code does not match" in wrong[1]["error"]


def test_a_waiting_run_is_checked_on_each_collect_and_never_by_a_listing(monkeypatch):
    """After a submission nothing is running. qwl_collect takes the run one step on; listing runs contacts nobody."""
    run_dir = agent.home() / "runs" / "bell-waiting"
    state = run_dir / "state"
    state.mkdir(parents=True)
    (run_dir / "run.json").write_text(json.dumps(
        {"run_id": "bell-waiting", "name": "bell", "backend": "ibm_kingston", "started": "then", "pid": None,
         "command": ["/old/python", "workload.py"]}))
    waiting = {"event": "run_waiting", "task": "readout", "job_id": "d1abc", "job_status": "QUEUED",
               "backend": "ibm_kingston"}
    lines = [{"event": "run_started"}, {"event": "task_failed", "task": "readout"}, {"event": "run_failed"},   # a first try
             {"event": "run_started"}, {"event": "job_submitted", "task": "readout", "job_id": "d1abc"}, waiting]
    log = state / "events.jsonl"
    log.write_text("".join(json.dumps(line) + "\n" for line in lines))
    steps = []

    def step(run_dir, record, extra):                    # stands in for the script: the job has finished by now
        steps.append((record["command"][0], extra))
        record["pid"] = None
        (run_dir / "run.json").write_text(json.dumps(record))
        with open(log, "a") as fh:
            for line in ({"event": "run_started"}, {"event": "task_completed", "task": "readout"},
                         {"event": "run_completed"}):
                fh.write(json.dumps(line) + "\n")
        (state / "outputs.json").write_text(json.dumps({"histogram": {"00": 51, "11": 49}}))

    monkeypatch.setattr(agent, "_launch", step)
    listed = agent.collect()["runs"]
    assert [r["status"] for r in listed if r["run_id"] == "bell-waiting"] == ["waiting"] and not steps
    held = agent.collect("bell-waiting")                 # submitting is off here, so the run is not taken further
    assert held["status"] == "waiting" and held["note"].startswith("not checked") and not steps
    assert held["waiting_for"] == {"task": "readout", "job_id": "d1abc", "job_status": "QUEUED"}
    assert held["next"].startswith("Still waiting. ")            # "then" is no time, so no minutes are claimed
    assert "Do not call qwl_collect again in this turn" in held["next"]   # a check never invites another at once
    assert "Never resubmit a waiting job" in held["next"]       # an earlier failure does not color the latest step
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", True)
    script = run_dir / "workload.py"
    script.write_text('parser.add_argument("--detach", action="store_true")\n')
    record = json.loads((run_dir / "run.json").read_text())
    record["command"][1] = str(script)
    (run_dir / "run.json").write_text(json.dumps(record))
    done = agent.collect("bell-waiting")
    assert steps == [(sys.executable, ["--resume", "--detach"])]
    assert done["status"] == "completed" and done["outputs"] == {"histogram": {"00": 51, "11": 49}}
    assert done["jobs"] == [{"task": "readout", "job_id": "d1abc"}]
    assert agent.collect("bell-waiting")["status"] == "completed" and len(steps) == 1     # nothing left to do


# ------------------------------------------------------------ the same check on the command line
def test_the_command_line_ties_a_hardware_run_to_its_plan(monkeypatch, capsys, tmp_path):
    """qwl run on an IBM backend needs the approval code of its plan, as qwl_submit does; simulators and dry runs do not."""
    if not have("qiskit_ibm_runtime"):
        pytest.skip("qiskit-ibm-runtime not installed")
    from qwl.codegen import run_fingerprint

    bell = tmp_path / "bell.qwl.yaml"
    bell.write_text(BELL)
    monkeypatch.chdir(tmp_path)
    started = []

    class Finished:
        returncode, stdout = 0, ""

    def run(cmd, env=None, **kw):                        # stands in for the script: it records its run, runs nothing
        started.append(cmd)
        a = analyze(load(bell, backend="ibm_kingston"))
        record = {"fingerprint": run_fingerprint(a), "status": "interrupted", "started": str(len(started))}
        pathlib.Path(env["QWL_STATE_DIR"], "run.json").write_text(json.dumps(record))
        return Finished()

    monkeypatch.setattr(cli.subprocess, "run", run)
    out = str(tmp_path / "build")
    on_hardware = ["run", str(bell), "--backend", "ibm_kingston", "-o", out]

    assert cli.main(on_hardware) == 1 and not started                       # no code: refused, nothing started
    assert "needs the approval code of its plan" in capsys.readouterr().err
    assert cli.main(on_hardware + ["--approve", "000000000000"]) == 1 and not started
    assert "does not match" in capsys.readouterr().err

    assert cli.main(["plan", str(bell), "--backend", "ibm_kingston"]) == 0
    code = re.search(r"^approval:  ([0-9a-f]{12}) ", capsys.readouterr().out, re.M).group(1)
    assert code == agent.plan(document=BELL, backend="ibm_kingston")["approval_code"]      # one code, both ways in
    assert cli.main(["run", str(bell), "--backend", "ibm_chicago", "-o", out, "--approve", code]) == 1   # other machine
    assert not started
    assert cli.main(on_hardware + ["--approve", code]) == 0 and len(started) == 1
    assert cli.main(on_hardware + ["--approve", code, "--resume"]) == 0 and started[-1][-1] == "--resume"

    assert cli.main(on_hardware + ["--dry-run"]) == 0 and started[-1][-1] == "--dry-run"   # uses no QPU time
    assert cli.main(["plan", str(bell)]) == 0 and "approval:" not in capsys.readouterr().out
    assert cli.main(["run", str(bell), "-o", out]) == 0 and len(started) == 4               # a simulator: no code


def test_the_command_line_submits_and_collects_through_the_same_code_as_the_tools(monkeypatch, capsys, tmp_path):
    """qwl submit and qwl collect: a folder per run, as the tools keep, behind the same approval check."""
    if not have("qiskit_ibm_runtime"):
        pytest.skip("qiskit-ibm-runtime not installed")
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "stand-in-key-for-this-test")
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", False)    # put back after the test, whatever the commands set
    bell = tmp_path / "bell.qwl.yaml"
    bell.write_text(BELL)
    started = []

    def launch(run_dir, record, extra):                  # stands in for the script: it submits, and stops waiting
        record["pid"] = None
        (run_dir / "run.json").write_text(json.dumps(record))
        (run_dir / "state").mkdir()
        lines = [{"event": "run_started"}, {"event": "job_submitted", "task": "readout", "job_id": "d1abc"},
                 {"event": "run_waiting", "task": "readout", "job_id": "d1abc", "job_status": "QUEUED"}]
        (run_dir / "state" / "events.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
        started.append((run_dir.name, extra))

    monkeypatch.setattr(agent, "_launch", launch)
    assert cli.main(["submit", str(bell)]) == 1 and "name one with --backend" in capsys.readouterr().err
    assert cli.main(["submit", str(bell), "--backend", "ibm_kingston"]) == 1 and not started
    assert "needs the approval code of its plan" in capsys.readouterr().err
    code = agent.plan(document=BELL, backend="ibm_kingston")["approval_code"]
    assert cli.main(["submit", str(bell), "--backend", "ibm_fez", "--approve", code]) == 1 and not started
    capsys.readouterr()
    assert agent.ALLOW_SUBMIT is False                   # no server flag is involved: the code is the gate
    assert cli.main(["submit", str(bell), "--backend", "ibm_kingston", "--approve", code]) == 0
    first = json.loads(capsys.readouterr().out)
    assert started == [(first["run_id"], ["--detach"])] and first["status"] == "waiting"
    assert first["jobs"] == [{"task": "readout", "job_id": "d1abc"}] and first["backend"] == "ibm_kingston"
    assert cli.main(["submit", str(bell), "--backend", "ibm_kingston", "--approve", code]) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["run_id"] != first["run_id"]           # a run of its own: the first one's record is untouched
    assert cli.main(["collect"]) == 0
    assert {r["run_id"] for r in json.loads(capsys.readouterr().out)["runs"]} >= {first["run_id"], second["run_id"]}
    assert cli.main(["collect", "no-such-run"]) == 1 and "no run 'no-such-run'" in capsys.readouterr().err


# ------------------------------------------------------------ skill and setup guide
def test_a_waiting_run_is_worded_for_the_call_that_found_it():
    """Just submitted: check once now. Found waiting by a check: not again this turn, and how long it has waited."""
    import datetime
    submitted = agent._waiting_next("2026-12-10T09:00:00+00:00", True)
    assert submitted.startswith("Submitted; the job is in IBM's queue. Check it once now with qwl_collect.")
    assert "how to cancel" in submitted and "Never resubmit a waiting job." in submitted
    assert "Do not call" not in submitted
    began = (datetime.datetime.now().astimezone() - datetime.timedelta(minutes=12, seconds=5)).isoformat()
    later = agent._waiting_next(began, False)
    assert later.startswith("Still waiting (submitted 12 minutes ago). Do not call qwl_collect again in this turn.")
    assert later.endswith("schedule the next one in 1 minute. Otherwise tell the person when to ask. "
                          "Never resubmit a waiting job.")                     # once a minute by default
    assert "schedule the next one in 1 minute, and tell the person how to cancel" in submitted
    behind = agent._waiting_next(began, False, job_status="QUEUED", pending=450)     # queued behind a long queue
    assert "schedule the next one in 10 minutes: it is still queued, and 450 jobs were waiting" in behind
    assert "Once it is running, check every minute" in behind
    assert "in 1 minute" in agent._waiting_next(began, False, job_status="RUNNING", pending=450)   # running: every minute
    assert "in 1 minute" in agent._waiting_next(began, False, job_status="QUEUED", pending=20)     # a short queue
    assert "in 1 minute" in agent._waiting_next(began, False, job_status="QUEUED", pending=None)   # queue unknown
    one = (datetime.datetime.now().astimezone() - datetime.timedelta(seconds=70)).isoformat()
    assert agent._waiting_next(one, False).startswith("Still waiting (submitted 1 minute ago).")
    assert agent._waiting_next(None, False).startswith("Still waiting. Do not call qwl_collect")
    managed = agent._waiting_next(began, True, "the workflow's job is at IBM", "qwl_collect (qwl collect)")
    assert managed.startswith("Submitted; the workflow's job is at IBM. Check it once now with qwl_collect (qwl collect).")


def test_the_rules_for_working_with_the_person_are_one_text_in_the_server_and_the_skill():
    """A client does not always pass the server's instructions on, so the skill carries the same rules."""
    rules = mcp_server.WORKING_WITH_THE_PERSON
    assert rules.startswith("- After qwl_submit") and mcp_server.INSTRUCTIONS.endswith(rules)
    skill = (ROOT / "skill" / "quantum-workload" / "SKILL.md").read_text()
    section = skill.split("## Working with the person\n", 1)[1].split("\n## ", 1)[0]
    assert " ".join(rules.split()) in " ".join(section.split())   # word for word, however it is wrapped


def test_the_server_instructions_say_how_to_format_answers():
    text = " ".join(mcp_server.INSTRUCTIONS.split())             # the rule as one line, however it is wrapped
    assert "Format answers so they are quick to read, in the conversation, with Markdown" in text
    assert "Always show a plan before approval as a small table" in text
    assert ('Always show a histogram of counts as a picture: call qwl_plot with kind "histogram" and the run\'s '
            'run_id (or the counts), and show the picture displayed rather than attached') in text
    assert "Where this client cannot show the picture, chart the counts as a Mermaid bar chart (xychart-beta)" in text
    assert "natural binary order (00, 01, 10, 11) unless the person asks otherwise" in text
    assert "In the table, and in a Mermaid chart: up to 4 qubits, include the outcomes that never occurred, as 0" in text
    assert "The picture is Qiskit's own histogram; past 32 outcomes it shows the 16 most frequent" in text
    assert "from 6 qubits only the 16 most frequent" in text
    assert "Answer a simple question in plain sentences, with no headings or tables" in text
    assert "Write mathematics as LaTeX ($...$ inline, $$...$$ for a display)" in text
    assert r"$|\Phi^+\rangle = (|00\rangle + |11\rangle)/\sqrt{2}$ or $\langle ZZ\rangle$" in text   # backslashes kept
    assert r"Use $...$ only for notation that needs LaTeX (symbols, operators, subscripts)" in text   # $XX$, $(+1, +1)$ fail
    assert "plain numbers, signs and pairs as ordinary text: eigenvalue +1, signs (+1, +1)" in text
    skill = (ROOT / "skill" / "quantum-workload" / "SKILL.md").read_text()
    assert "a histogram as a `qwl_plot` picture" in " ".join(skill.split())


def test_the_rules_point_to_the_quantum_advantage_tracker_and_how_to_read_it():
    text = " ".join(mcp_server.INSTRUCTIONS.split())
    assert "consult the Quantum Advantage Tracker (quantum-advantage-tracker.github.io)" in text
    assert ("GIT_LFS_SKIP_SMUDGE=1 git clone --depth 1 "
            "https://github.com/quantum-advantage-tracker/quantum-advantage-tracker.github.io") in text
    assert ("say its status (an open candidate, superseded by a classical result and by which method, or verified) "
            "and name it") in text
    assert "open candidates for the frontier, superseded ones for how claims get tested" in text
    assert "such a run needs a plan and the person's approval like any other" in text   # the tracker is no shortcut


def test_the_server_instructions_say_how_to_follow_up_explain_and_point_to_resources():
    text = mcp_server.INSTRUCTIONS
    assert "schedule further checks yourself without being asked" in text and "Never resubmit a" in text
    assert "once a minute\n  (every 10 minutes while the job is still queued behind more than 20 jobs" in text
    assert "how to cancel" in text
    assert ("For videos, look first on IBM Quantum Learning (quantum.cloud.ibm.com/learning), then the Qiskit channel "
            "on YouTube (youtube.com/@qiskit)") in " ".join(text.split())
    assert ('For the videos you recommend first (up to three), call qwl_plot with kind "videos", giving each one\'s '
            "title and YouTube video ID in the order of your list") in " ".join(text.split())
    assert ("Right under it, write the numbered list, its numbers matching the picture's: each video's title as a "
            "clickable link to the video, then its description") in " ".join(text.split())
    assert ("Before recommending a YouTube video, confirm its title and channel at "
            "https://www.youtube.com/oembed?url=<the video's link>&format=json") in " ".join(text.split())
    assert ("Recommend only videos and playlists confirmed that way, and leave out any you could not confirm rather "
            "than mentioning them") in " ".join(text.split())
    assert "start with the simplest answer in the conversation" in text and "only when asked" in text
    assert "quantum.cloud.ibm.com/docs" in text and "quantum.cloud.ibm.com/learning" in text
    assert "Open every link before giving it" in text
    assert "WAIT for their explicit approval" in text and "never" in text    # the existing rules are kept
    skill = (ROOT / "skill" / "quantum-workload" / "SKILL.md").read_text()
    assert "follow up on your own as the" in skill and "once a minute or as `qwl_collect`'s `next` says" in skill


def test_the_skill_and_setup_guide_match_the_server():
    skill = (ROOT / "skill" / "quantum-workload" / "SKILL.md").read_text()
    front = yaml.safe_load(skill.split("---")[1])
    assert front["name"] == "quantum-workload" and len(front["description"]) < 1024
    guide = (ROOT / "AGENTS-SETUP.md").read_text()
    for tool in mcp_server.TOOLS:
        assert f"`{tool['name']}`" in guide, tool["name"]
    for name in ("qwl_card", "qwl_status", "qwl_validate", "qwl_simulate", "qwl_plan", "qwl_backends", "qwl_dry_run",
                 "qwl_submit", "qwl_collect"):
        assert f"`{name}`" in skill, name
    assert "Never submit to a quantum computer on your own initiative" in skill
    assert "--allow-submit" in skill and "--allow-submit" in guide
    # the skill names every field the bench stores, as tools/bench/README.md lists them
    stored = (ROOT / "tools" / "bench" / "README.md").read_text().split("### What it stores")[1].split("### What you can change")[0]
    fields = {f for row in re.findall(r"^\s*\| (`[^|]+) \|", stored, re.M) for f in re.findall(r"`(\w+)`", row)}
    assert {"doc_json", "validation", "base_version", "applied_version", "message", "sent_at"} <= fields, fields
    bench = skill.split("## The workload bench")[1].split("## Without the tools")[0]
    for name in sorted(fields) + ["workloads/<name>", "edits/<name>", "pending", "applied", "rejected"]:
        assert f"`{name}`" in bench, name
    assert "An edit is never approval" in bench
    # the names a person may use for the bench, in the description that picks the skill and in the section
    assert "workload bench" in front["description"] and "workbench" in front["description"]
    assert "QWL workbench" in bench and '"workload bench"' in bench
    for command in re.findall(r"^qwl (\w+)", skill, re.M):
        assert command in ("card", "status", "validate", "draw", "run", "plan", "backends", "submit", "collect"), command
