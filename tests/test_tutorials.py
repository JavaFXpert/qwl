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
    assert set(found) == {"bell", "coin", "not-a-coin", "two-coins", "dial", "average", "two-questions", "ask-twice",
                          "disturbed", "impostor", "second-question", "agree", "hidden-coin"}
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



@ideal
def test_the_uncertainty_lesson_gives_what_it_says(tmp_path):
    found = documents()
    both = run(found["two-questions"], tmp_path / "both")
    for i, (z, x) in enumerate(zip(both["z"], both["x"])):
        assert abs(z - math.cos(i * math.pi / 8)) < 1e-9 and abs(x - math.sin(i * math.pi / 8)) < 1e-9
        assert abs(z * z + x * x - 1) < 1e-9                                                # the budget: always 1
    twice = run(found["ask-twice"], tmp_path / "twice")
    assert set(twice["z_answers"]) == {"0", "1"} and abs(twice["z_answers"]["0"] - 500) < 80   # asked Z: a coin toss
    assert twice["x_answers"] == {"0": 1000}                                                # asked X: sure
    after = run(found["disturbed"], tmp_path / "after")["answers"]
    assert set(after) == {"00", "01", "10", "11"} and all(abs(n - 250) < 70 for n in after.values())
    x_was_one = after["10"] + after["11"]                                                   # left character: the X answer
    assert abs(x_was_one - 500) < 80                                                        # asking Z first undid it


@ideal
def test_the_entanglement_lesson_gives_what_it_says(tmp_path):
    found = documents()
    assert run(found["impostor"], tmp_path / "impostor") == {"zeros": {"00": 500}, "ones": {"11": 500}}
    asked_x = run(found["second-question"], tmp_path / "x")
    assert set(asked_x["bell"]) == {"00", "11"}                                             # still agrees
    score = lambda counts: (counts.get("00", 0) + counts.get("11", 0)                      # noqa: E731
                            - counts.get("01", 0) - counts.get("10", 0)) / sum(counts.values())
    assert score(asked_x["bell"]) == 1
    for pair in ("zeros", "ones"):
        assert set(asked_x[pair]) == {"00", "01", "10", "11"} and abs(score(asked_x[pair])) < 0.15
        assert 1 + score(asked_x[pair]) < 1.2 < 1 + score(asked_x["bell"])                 # not entangled: about 1; Bell: 2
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
    third = run(found["average"], tmp_path / "third", {"tasks": {"scan": {"bind": {"theta": "pi/3"}}}})["z"]
    assert abs(third - 0.5) < 1e-9                                                          # lesson 4: a third of the way round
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
    for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", text) + re.findall(r'<img src="([^"]+)"', text):
        if not target.startswith("http"):
            assert (TUTORIALS / target).resolve().exists(), (name, target)
    for alt in re.findall(r"!\[([^\]]*)\]", text) + re.findall(r'<img [^>]*alt="([^"]*)"', text):
        assert len(alt) > 40, (name, alt)                           # every picture is described for those who cannot see it
    headings = {re.sub(r"[^a-z0-9 -]", "", h.lower()).replace(" ", "-")
                for h in re.findall(r"^#+ (.*)$", text, re.M)}
    for anchor in re.findall(r"\]\(#([^)]+)\)", text):
        assert anchor in headings, (name, anchor)


def test_the_figures_are_drawn_from_the_numbers_in_the_lessons():
    """The figure script repeats numbers from the lessons' tables; this keeps the two from drifting apart."""
    script = (ROOT / "tools" / "make_tutorial_figures.py").read_text()
    course = (TUTORIALS / "course-1-foundations.md").read_text()
    ones = [int(n) for n in re.findall(r"^\| [^|]+ \| (\d+) \| \d\.\d{3} \| \d\.\d{3} \|$", course, re.M)]
    assert len(ones) == 9 and str(ones) in script                                            # lesson 3's column
    for row in re.findall(r"^\| (?:Bell pair|A pair that is always `\d\d`) \| (\d+) \| (\d+) \| (\d+) \| (\d+) \|$", course, re.M):
        wanted = {k: int(v) for k, v in zip(("00", "01", "10", "11"), row) if int(v)}
        assert str(wanted).replace("'", '"') in script, wanted                               # lesson 6's table
    for name in ("dial", "two-questions", "second-question"):
        assert (TUTORIALS / "images" / f"{name}.svg").exists()
