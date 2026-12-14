"""The tutorials in tutorials/: every QWL document in them is valid and gives what the text says it gives.

Nothing here contacts IBM Quantum; the documents run on the ideal simulator, with a seed.
"""

import math
import pathlib
import re

import pytest
import yaml

from qwl import agent
from qwl.cli import write
from qwl.loader import merge
from qwl.validate import analyze
from test_qwl import device, execute, ideal, outputs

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
    on_a_device = {"noisy-bell", "idle", "ghz", "ghz-check", "mitigate"}       # Parts 2 and 3: a simulated IBM machine
    assert set(found) == on_a_device | {
        "bell", "coin", "not-a-coin", "two-coins", "dial", "average", "two-questions", "ask-twice", "disturbed",
        "impostor", "second-question", "agree", "hidden-coin",                  # Part 1
        "teleport", "repair", "search", "bell-test", "tune", "bell-jobs"}       # Parts 3 and 4
    for name, doc in found.items():
        a = analyze(doc)
        assert a.ok, (name, a.errors)
        if name in on_a_device:
            assert doc["target"] == {"simulator": "FakeManilaV2"} and a.access == "device", name
        else:
            assert a.access == "ideal" and "target" not in doc, name   # as an agent writes them: the simulator, no seed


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


def test_the_install_guide_matches_the_package():
    """INSTALL.md is the one installation guide: its domains, script and release must match the package."""
    import qwl
    guide = (ROOT / "INSTALL.md").read_text()
    domains = re.search(r"```text\n\s*(quantum\.cloud\.ibm\.com.*?)```", guide, re.S).group(1).split()
    assert domains[:4] == list(agent.IBM_HOSTS)                               # the four hosts qwl status lists,
    assert domains[4:] == ["www.ibm.com", "www.youtube.com", "i.ytimg.com",    # then IBM's pages, videos, thumbnails
                           "github.com", "quantum-advantage-tracker.github.io"]  # and the Quantum Advantage Tracker
    script = re.search(r"```bash\n(.*?)```", guide, re.S).group(1)
    assert re.search(r"^QWL_REF=v(\S+)$", script, re.M).group(1) == qwl.__version__   # installs this release
    assert script.count("--allow-submit") == 2                                # both ways of starting the server
    assert "set -e" not in script and script.rstrip().endswith("exit 0")      # a failed step never blocks a session
    assert "skill/quantum-workload/SKILL.md" in script
    assert "apt-get install -y -qq graphviz" in script                        # machine maps need Graphviz
    assert "src/qwl/data/working-with-the-person.md" in script and '"$HOME/.claude/CLAUDE.md"' in script
    assert (ROOT / "src" / "qwl" / "data" / "working-with-the-person.md").read_text().startswith(
        "# Working with the person (QWL)\n")                     # the heading the script checks for
    # the course is fetched on its own, from the main branch and not from QWL_REF, to where QWL looks for courses
    fetch = script[script.index("git clone"):script.index("# Give each checked-out repository")]
    assert "--sparse https://github.com/JavaFXpert/qwl " in fetch and "sparse-checkout set courses" in fetch
    assert "QWL_REF" not in fetch and '"$HOME/.qwl/courses/"' in fetch and fetch.rstrip().endswith("|| true")
    assert (ROOT / "courses" / "foundations" / "course.yaml").is_file()     # what the script copies is there
    for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", guide):
        if not target.startswith("http"):
            assert (ROOT / target).exists(), target
    # updating takes the whole script and the list of domains: releases have added to both
    updating = " ".join(guide.split("## Updating QWL")[1].split("\n## ")[0].split())
    assert "replace the whole script with the one in Step 2" in updating
    assert "compare **Allowed domains** with the list in Step 1" in updating
    assert not re.search(r"QWL_REF=v\d", updating)                             # no tag here to go out of date


def test_the_documents_write_commands_the_command_line_has(capsys):
    """Every ``qwl COMMAND`` a document shows is a command of the command line, with the word it needs after it
    (``qwl runs prune``, ``qwl template plan``). The changelog's past entries are left as they were written."""
    from qwl import cli

    def accepts(*words):
        with pytest.raises(SystemExit) as stopped:
            cli.main([*words, "--help"])
        capsys.readouterr()
        return stopped.value.code == 0

    shown = {}
    for path in sorted(ROOT.rglob("*.md")):
        inside = path.relative_to(ROOT).parts
        if path.name == "CHANGELOG.md" or any(part.startswith(".") or part in ("build", "node_modules") for part in inside):
            continue
        text = path.read_text(encoding="utf-8")
        for said in re.findall(r"`(qwl [^`\n]+)`", text) + re.findall(r"^\s*(qwl [a-z].*)$", text, re.M):
            words = said.split()[1:3]
            if words[0].startswith("-"):
                continue                                                      # qwl --version
            if words[0] in ("runs", "template"):                              # these take an action next
                words = (words + [""])[:2]
                words[1] = words[1].strip(",")
            else:
                words = words[:1]
            shown.setdefault(tuple(words), str(path.relative_to(ROOT)))
    assert len(shown) > 15, shown
    for words, where in sorted(shown.items()):
        assert accepts(*words), f"{where} shows 'qwl {' '.join(words)}', which the command line does not have"


@pytest.mark.parametrize("name", ["course-1-foundations.md",
                                  "course-2-real-machines.md",
                                  "course-3-algorithms.md", "course-4-solving-problems.md", "README.md"])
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
    for numbers in ("[968, 851, 838, 793]", "[762, 948, 311]", "[0.792, 0.927, 0.710]", "[0.995, 1.003, 0.942]"):
        assert numbers in script, numbers                                                     # Parts 2 and 3
    for name in ("dial", "two-questions", "second-question", "ghz-growth", "search-rounds", "mitigation", "chain-16"):
        assert (TUTORIALS / "images" / f"{name}.svg").exists()


# ----------------------------------------------------------------- Parts 2 to 4
def ones(counts, bit):
    """Shots in which the bit ``bit`` places from the right was 1."""
    return sum(n for answer, n in counts.items() if answer[-1 - bit] == "1")


@ideal
def test_the_algorithm_lessons_give_what_they_say(tmp_path):
    found = documents()
    sent = run(found["teleport"], tmp_path / "teleport")["answers"]
    assert abs(ones(sent, 2) / 1000 - 0.75) < 0.06                                          # the message arrived
    for pair in ("00", "01", "10", "11"):                                                   # the sender's bits: chance
        assert abs(sum(n for answer, n in sent.items() if answer[1:] == pair) - 250) < 70
    no_ifs = dict(found["teleport"], circuits={"teleport": dict(found["teleport"]["circuits"]["teleport"], ops=[
        op for op in found["teleport"]["circuits"]["teleport"]["ops"] if not (isinstance(op, dict) and "if" in op)])})
    assert abs(ones(run(no_ifs, tmp_path / "noifs")["answers"], 2) - 500) < 80              # without the fix: a coin

    assert run(found["repair"], tmp_path / "repair") == {"syndrome": {"11": 1000}, "final": {"111": 1000}}
    for where, syndrome in (("data[0]", "01"), ("data[2]", "10"), (None, "00")):            # the lesson's table
        ops = list(found["repair"]["circuits"]["code"]["ops"])
        at = ops.index({"x": "data[1]"})
        ops[at:at + 1] = [{"x": where}] if where else []
        moved = dict(found["repair"], circuits={"code": dict(found["repair"]["circuits"]["code"], ops=ops)})
        assert run(moved, tmp_path / f"repair-{syndrome}") == {"syndrome": {syndrome: 1000}, "final": {"111": 1000}}

    assert run(found["search"], tmp_path / "search")["histogram"] == {"11": 1000}
    ops = list(found["search"]["circuits"]["grover"]["ops"])
    ops[1:2] = [{"x": 0}, {"cz": [0, 1]}, {"x": 0}]
    other = dict(found["search"], circuits={"grover": {"qubits": 2, "ops": ops}})
    assert run(other, tmp_path / "other")["histogram"] == {"10": 1000}                      # a different box marked
    round_ = [{"ccz": [0, 1, 2]}, {"h": [0, 1, 2]}, {"x": [0, 1, 2]}, {"ccz": [0, 1, 2]}, {"x": [0, 1, 2]},
              {"h": [0, 1, 2]}]
    three = {"qwl": "0.3", "name": "search-three",
             "circuits": {f"r{n}": {"qubits": 3, "ops": [{"h": [0, 1, 2]}] + round_ * n + ["measure_all"]}
                          for n in (1, 2, 3)},
             "tasks": {"find": {"sample": ["r1", "r2", "r3"], "shots": 1000}},
             "outputs": {"found": "${tasks.find.counts}"}}
    hits = [counts.get("111", 0) for counts in run(three, tmp_path / "three")["found"]]
    assert abs(hits[0] - 781) < 50 and abs(hits[1] - 945) < 30 and abs(hits[2] - 330) < 55  # a third round overshoots

    values = run(found["bell-test"], tmp_path / "belltest")["values"]
    s_value = values["z_with_plus"] + values["z_with_minus"] + values["x_with_plus"] - values["x_with_minus"]
    assert abs(s_value - 2 * math.sqrt(2)) < 1e-6                                           # past the limit of 2
    gloves = dict(found["bell-test"], circuits={"bell": {"qubits": 2, "ops": [{"id": 0}]}})
    g = run(gloves, tmp_path / "gloves")["values"]
    assert abs(g["z_with_plus"] + g["z_with_minus"] + g["x_with_plus"] - g["x_with_minus"] - math.sqrt(2)) < 1e-6

    tuned = run(found["tune"], tmp_path / "tune")
    assert abs(tuned["energy"] + math.sqrt(1.64)) < 1e-6 and len(tuned["settings"]) == 4
    strong = dict(found["tune"], observables={"energy": {"paulis": {"ZZ": 1.0, "XI": 1.0, "IX": 1.0}}})
    assert abs(run(strong, tmp_path / "strong")["energy"] + math.sqrt(5)) < 1e-5


@device
def test_the_lessons_on_a_simulated_device_give_what_they_say(tmp_path):
    found = documents()
    noisy = run(found["noisy-bell"], tmp_path / "noisy")["histogram"]
    wrong = noisy.get("01", 0) + noisy.get("10", 0)
    assert 5 <= wrong <= 90                                                                 # some wrong answers, not many
    idle = run(found["idle"], tmp_path / "idle")
    assert 0 < idle["rest"].get("1", 0) < 60 and 0 < idle["flip"].get("0", 0) < 60          # readout slips
    grown = run(found["ghz"], tmp_path / "ghz")
    right = [sum(n for answer, n in grown[size].items() if len(set(answer)) == 1) for size in ("two", "three", "four", "five")]
    assert right[0] > right[1] > right[3] and right[0] > 930 and right[3] < 880             # bigger is harder
    check = run(found["ghz-check"], tmp_path / "check")
    assert all(abs(v - 1) < 0.12 for v in check["values"].values())
    assert all(0 < e < 0.05 for e in check["errors"].values())                              # a measured number has an error
    both = run(found["mitigate"], tmp_path / "mitigate")
    for name in ("zzi", "izz", "xxx"):
        assert abs(both["mitigated"][name] - 1) < abs(both["plain"][name] - 1)              # closer to the truth
    assert both["plain"]["xxx"] < 0.85 < both["mitigated"]["xxx"]


def test_the_loop_lesson_quotes_the_examples_as_they_are():
    """Lesson 16 prints parts of an example and its Python function; they must be the files' own text."""
    lesson = (TUTORIALS / "course-4-solving-problems.md").read_text()
    function = (ROOT / "examples" / "lib" / "search.py").read_text()
    quoted = re.search(r"```python\n(.*?)```", lesson, re.S).group(1)
    for line in quoted.strip().splitlines():
        assert line in function, line
    profile = (ROOT / "examples" / "profiles" / "ibm-hpc-try.yaml").read_text()
    for line in ("  backend: ibm_kingston", "  type: slurm", "  qpu_access: qrmi", "    walltime: 30m"):
        assert line in lesson and line in profile, line


@ideal
def test_the_supercomputer_lesson_runs_as_jobs_and_shows_the_files_it_prints(tmp_path, monkeypatch):
    """Lesson 18: the document through the simulate tool, as an agent would run it, on a machine with no Slurm."""
    import shutil

    from qwl import agent

    if shutil.which("sbatch"):
        pytest.skip("this checks the stand-in, for a machine without Slurm")
    monkeypatch.setenv("QWL_SLURM_STANDIN", str(tmp_path / "standin"))
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    lesson = (TUTORIALS / "course-4-solving-problems.md").read_text()
    out = agent.simulate(document=yaml.safe_dump(documents()["bell-jobs"], sort_keys=False))
    assert out["slurm"]["scheduler"] == "stand-in"
    assert [(j["task"], j["state"]) for j in out["slurm"]["jobs"]] == [
        ("preflight", "COMPLETED"), ("count", "COMPLETED"), ("check", "COMPLETED")]
    assert "| 1 | (preflight) | completed |" in lesson and "| 3 | `check` | completed |" in lesson
    assert set(out["outputs"]["histogram"]) == {"00", "11"} and abs(out["outputs"]["xx"] - 1) < 1e-9
    assert out["slurm"]["job_files"]["check.sbatch"].strip() in lesson            # the job file printed is the one written
    for line in out["slurm"]["job_files"]["submit.sh"].splitlines():
        if line.startswith("jid_") or ": job $" in line:              # the lines that hand the jobs over
            assert line in lesson, line
    tight = dict(documents()["bell-jobs"], runtime={"type": "slurm", "coupling": "tight"})
    one = agent.simulate(document=yaml.safe_dump(tight, sort_keys=False))
    assert len(one["slurm"]["jobs"]) == 1 and set(one["slurm"]["job_files"]) == {"job.sbatch"}
