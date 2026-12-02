"""The tutorials in tutorials/: every QWL document in them is valid and gives what the text says it gives.

Nothing here contacts IBM Quantum; the documents run on the ideal simulator, with a seed.
"""

import math
import pathlib
import re

import pytest
import yaml

from qwl.cli import write
from qwl.loader import merge
from qwl.validate import analyze
from test_qwl import execute, ideal, outputs

ROOT = pathlib.Path(__file__).resolve().parents[1]
TUTORIALS = ROOT / "tutorials"
SEED = {"target": {"seed": 7}}          # the seed the printed numbers were made with


def documents():
    """Every QWL document shown in a tutorial, by its name."""
    found = {}
    for path in sorted(TUTORIALS.glob("*.md")):
        for block in re.findall(r"```yaml\n(.*?)```", path.read_text(), re.S):
            text = "\n".join(line[2:] if line.startswith("  ") else line for line in block.splitlines()) \
                if block.startswith("  ") else block
            doc = yaml.safe_load(text)
            if isinstance(doc, dict) and doc.get("qwl") == "0.3":
                assert found.setdefault(doc["name"], doc) == doc, f"two different documents named {doc['name']}"
    return found


def run(doc, tmp_path, change=None):
    a = analyze(merge(merge(doc, SEED), change or {}))
    assert a.ok, a.errors
    write(a, tmp_path / "build")
    execute(tmp_path / "build" / "workload.py", tmp_path)
    return outputs(tmp_path)


def test_every_document_in_the_tutorials_is_valid():
    found = documents()
    assert set(found) == {"bell", "coin", "not-a-coin", "two-coins", "dial", "average", "agree", "hidden-coin"}
    for name, doc in found.items():
        a = analyze(doc)
        assert a.ok, (name, a.errors)
        assert a.access == "ideal" and "target" not in doc, name      # as a Bot writes them: the simulator, no seed


@ideal
def test_the_lessons_give_what_the_course_says(tmp_path):
    found = documents()
    coin = run(found["coin"], tmp_path / "coin")["histogram"]
    assert set(coin) == {"0", "1"} and sum(coin.values()) == 1000 and abs(coin["0"] - 500) < 80
    assert run(found["not-a-coin"], tmp_path / "twice")["histogram"] == {"0": 1000}        # the second H undoes the first

    coins = run(found["two-coins"], tmp_path / "coins")["histogram"]
    assert set(coins) == {"00", "01", "10", "11"} and all(abs(n - 250) < 70 for n in coins.values())
    bell = run(found["bell"], tmp_path / "bell")["histogram"]
    assert set(bell) == {"00", "11"} and abs(bell["00"] - 500) < 80

    scan = run(found["dial"], tmp_path / "dial")["histograms"]
    angles = [i * math.pi / 8 for i in range(9)]
    assert len(scan) == 9 and scan[0] == {"0": 1000} and scan[8] == {"1": 1000}
    for theta, counts in zip(angles, scan):
        assert abs(counts.get("1", 0) / 1000 - math.sin(theta / 2) ** 2) < 0.06            # the "theory" column
    z = run(found["average"], tmp_path / "average")["z"]
    assert all(abs(value - math.cos(theta)) < 1e-9 for theta, value in zip(angles, z))     # exact: no shots involved

    agree = run(found["agree"], tmp_path / "agree")
    hidden = run(found["hidden-coin"], tmp_path / "hidden")
    assert abs(agree["zz"] - 1) < 1e-9 and abs(agree["xx"] - 1) < 1e-9                      # entangled: agrees about both
    assert abs(hidden["zz"] - 1) < 1e-9 and abs(hidden["xx"]) < 1e-9                        # copies: agree about Z only


@ideal
def test_the_changes_the_course_suggests_do_what_it_says(tmp_path):
    found = documents()
    ops = lambda *gates: {"circuits": {"bell": {"ops": list(gates)}}}                      # noqa: E731
    flipped = run(found["bell"], tmp_path / "flipped", ops({"h": 0}, {"cx": [0, 1]}, {"x": 1}, "measure_all"))
    assert set(flipped["histogram"]) == {"01", "10"}                                        # lesson 2: now they disagree
    turned = run(found["bell"], tmp_path / "turned", ops({"h": 0}, {"cx": [0, 1]}, {"h": [0, 1]}, "measure_all"))
    assert set(turned["histogram"]) == {"00", "11"}                                         # lesson 5: agreeing about X
    asking_x = dict(found["average"], observables={"z": {"paulis": {"X": 1.0}}})          # replaced, not merged in
    x = run(asking_x, tmp_path / "x")["z"]
    assert all(abs(value - math.sin(i * math.pi / 8)) < 1e-9 for i, value in enumerate(x))  # lesson 4: X runs the other way
    few = run(found["dial"], tmp_path / "few", {"tasks": {"scan": {"shots": 100}}})["histograms"]
    assert all(sum(counts.values()) == 100 for counts in few)                               # lesson 3: fewer shots


def test_the_quick_start_uses_the_setup_guides_prompts_word_for_word():
    guide = (ROOT / "AGENTS-SETUP.md").read_text()
    quick = (TUTORIALS / "quickstart-grok-bot.md").read_text()
    section = guide[guide.index("### Starter prompts for a new Bot"):guide.index("### What has been tried")]
    prompts = re.findall(r"```\n(.*?)```", section, re.S)
    assert len(prompts) == 3
    for prompt in prompts:
        assert prompt in quick, prompt[:60]


@pytest.mark.parametrize("name", ["quickstart-grok-bot.md", "course-1-foundations.md", "README.md"])
def test_links_between_the_documents_lead_somewhere(name):
    text = (TUTORIALS / name).read_text()
    for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", text):
        if not target.startswith("http"):
            assert (TUTORIALS / target).resolve().exists(), (name, target)
    headings = {re.sub(r"[^a-z0-9 -]", "", h.lower()).replace(" ", "-")
                for h in re.findall(r"^#+ (.*)$", text, re.M)}
    for anchor in re.findall(r"\]\(#([^)]+)\)", text):
        assert anchor in headings, (name, anchor)
