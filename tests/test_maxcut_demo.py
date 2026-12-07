"""The MaxCut demo page (apps/maxcut-demo/web): its recorded runs are what its own mathematics says, and it
names neither the workload language nor where the service runs."""

import importlib.util
import itertools
import json
import math
import pathlib
import re
import shutil
import subprocess

import pytest

DEMO = pathlib.Path(__file__).resolve().parents[1] / "apps" / "maxcut-demo"
WEB = DEMO / "web"
RECORDED = json.loads((WEB / "data" / "recorded.json").read_text())


def edges(graph):
    return [(e[0], e[1], e[2] if len(e) > 2 else 1) for e in graph]


def energy(x, graph):
    """<sum w/2 Z_i Z_j> on the product state the circuit makes (one RY per qubit)."""
    return sum(w / 2 * math.cos(x[i]) * math.cos(x[j]) for i, j, w in edges(graph))


def cut(bits, graph):
    return sum(w for i, j, w in edges(graph) if bits[i] != bits[j])


def largest(nodes, graph):
    return max(cut(b, graph) for b in itertools.product((0, 1), repeat=nodes))


def test_presets_are_the_recorders():
    spec = importlib.util.spec_from_file_location("record", DEMO / "tools" / "record.py")
    record = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(record)
    assert [(p["key"], p["name"], p["nodes"], p["graph"]) for p in RECORDED] == [
        (k, n, m, g) for k, n, m, g in record.PRESETS]


@pytest.mark.parametrize("preset", RECORDED, ids=[p["key"] for p in RECORDED])
def test_recorded_run_matches_the_pages_mathematics(preset):
    """Each recorded step's value is the energy the page draws for its angles, and the answer is a largest cut."""
    run, nodes, graph = preset["ideal"], preset["nodes"], preset["graph"]
    assert len(run["steps"]) == run["outputs"]["evaluations"] == 30
    for step in run["steps"]:
        assert len(step["x"]) == nodes
        assert step["value"] == pytest.approx(energy(step["x"], graph), abs=1e-4)
    best = largest(nodes, graph)
    assert run["outputs"]["largest_cut"] == run["outputs"]["cut"] == best
    side = set(run["outputs"]["partition"][0])
    assert sorted(side | set(run["outputs"]["partition"][1])) == list(range(nodes))
    assert cut([int(i in side) for i in range(nodes)], graph) == best
    total = sum(w for _, _, w in edges(graph))
    assert total / 2 - run["outputs"]["energy"] <= best + 1e-9     # the expected cut never beats the largest


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_page_model_agrees():
    """model.js, which draws the page, gives the same energies and largest cuts as above."""
    script = (
        f"import * as m from {json.dumps((WEB / 'js' / 'model.js').as_uri())};\n"
        f"const presets = {json.dumps(RECORDED)};\n"
        "console.log(JSON.stringify(presets.map((p) => ({ largest: m.largestCut(p.nodes, p.graph),"
        " energies: p.ideal.steps.map((s) => m.energy(s.x, p.graph)) }))));\n")
    done = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    for preset, got in zip(RECORDED, json.loads(done.stdout)):
        assert got["largest"] == largest(preset["nodes"], preset["graph"])
        assert got["energies"] == pytest.approx([energy(s["x"], preset["graph"]) for s in preset["ideal"]["steps"]])


@pytest.mark.parametrize("word", ["qwl", "render"])
def test_page_does_not_name(word):
    """The demo is about Qiskit and IBM Quantum: it names neither the workload language nor the host."""
    for path in WEB.rglob("*"):
        if path.suffix in {".html", ".css", ".js", ".json"}:
            assert not re.search(word, path.read_text(), re.I), f"{path.relative_to(WEB)} says {word!r}"
