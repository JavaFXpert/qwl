"""Courses for the companion: a course's folder is read and checked (design/course-companion.md).

Nothing here contacts IBM Quantum. The checks that run a course's workloads use the ideal simulator.
"""

import importlib.util
import json
import pathlib
import shutil

import pytest
import yaml

from qwl import agent, cli, course
from qwl.loader import QwlError

ROOT = pathlib.Path(__file__).resolve().parents[1]
PART_1 = ROOT / "courses" / "foundations"

ideal = pytest.mark.skipif(importlib.util.find_spec("qiskit") is None or importlib.util.find_spec("qiskit_aer") is None,
                           reason="qiskit and qiskit-aer not installed")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))


def a_course(tmp_path, change=None, **files):
    """A copy of Part 1 to break: ``change`` alters its script, ``files`` adds or replaces workloads."""
    folder = tmp_path / "course"
    shutil.copytree(PART_1, folder)
    script = yaml.safe_load((folder / "course.yaml").read_text())
    if change:
        change(script)
    (folder / "course.yaml").write_text(yaml.safe_dump(script, sort_keys=False))
    for name, text in files.items():
        (folder / "workloads" / f"{name.replace('_', '-')}.qwl.yaml").write_text(text)
    return folder


def steps(script, lesson):
    return next(x for x in script["lessons"] if x["id"] == lesson)["steps"]


def told(found):
    return [f"{e['where']}: {e['message']}" for e in found["errors"]]


@ideal
def test_part_1_is_sound_and_its_check_leaves_nothing_behind(tmp_path, capsys):
    assert cli.main(["course", "check", str(PART_1), "--json"]) == 0
    found = json.loads(capsys.readouterr().out)
    assert found["valid"] is True and found["errors"] == [] and found["notes"] == []
    assert (found["course"], found["format"], found["seed"]) == ("foundations", "1", 7)
    assert [(x["id"], x["steps"]) for x in found["lessons"]] == [("one-qubit", 6), ("two-qubits", 9)]
    assert found["lessons"][1]["experiments"] == 2 and found["lessons"][1]["challenges"] == 1
    assert sorted(found["workloads"]) == ["bell", "bell-disagree", "coin", "not-a-coin", "three-h", "two-coins"]
    assert found["runs_code"] == []
    assert not (tmp_path / "home").exists()                      # its simulations ran in a home of their own
    assert agent.home() == tmp_path / "home"                     # and this process's home is as it was


def test_the_scripts_schema_is_a_valid_json_schema_and_matches_the_shipped_copy(capsys):
    import jsonschema

    jsonschema.Draft202012Validator.check_schema(course.SCHEMA)
    shipped = json.loads((ROOT / "schema" / "companion-1.schema.json").read_text())
    assert shipped == json.loads(json.dumps(course.SCHEMA))
    assert cli.main(["course", "schema"]) == 0
    assert json.loads(capsys.readouterr().out) == shipped
    assert jsonschema.Draft202012Validator(course.SCHEMA).is_valid(yaml.safe_load((PART_1 / "course.yaml").read_text()))


def test_a_script_that_is_not_well_formed_says_where_and_why(tmp_path):
    script = yaml.safe_load((PART_1 / "course.yaml").read_text())
    names = [p.name[:-len(".qwl.yaml")] for p in (PART_1 / "workloads").glob("*.qwl.yaml")]
    assert course.script_problems(script, names) == []
    one, two = steps(script, "one-qubit"), steps(script, "two-qubits")
    del one[1]["send"]                                           # given, with nothing to send
    one[2]["outcome"] = "always 2"                               # not one of the choices
    one[4]["choices"] = ["yes", "no"]                            # a check of both kinds at once
    one[5]["experiment"] = "four-h"                              # a workload that is not there
    two[0]["check"] = "and a question too"                       # two kinds in one step
    two[2]["answer"] = "qubit 7"
    two[3] = {"explore": "an applet"}                            # a kind format 1 has not
    two[7]["solution"] = "bell"                                  # the solution is where the challenge starts
    found = dict(course.script_problems(script, names))
    assert found == {
        "lesson one-qubit, step 2 (experiment coin)": "with wording: given, 'send' is the request the student sends as written",
        "lesson one-qubit, step 5 (check)": "a check has either 'choices' with 'answer' (a clickable question) or "
                                            "'passes_when' (a typed answer), not both and not neither",
        "lesson two-qubits, step 1": "a step is one of tell, experiment, check, challenge; this one has more than one of them",
        "lesson two-qubits, step 4": "a step is one of tell, experiment, check, challenge; this one has none of them",
    }
    script = yaml.safe_load((PART_1 / "course.yaml").read_text())
    one, two = steps(script, "one-qubit"), steps(script, "two-qubits")
    one[2]["outcome"], one[5]["experiment"], two[2]["answer"], two[7]["solution"] = "always 2", "four-h", "qubit 7", "bell"
    script["lessons"][1]["after"] = "lesson-zero"
    found = [f"{where}: {message}" for where, message in course.script_problems(script, names)]
    assert found == [
        "lesson one-qubit, step 3 (experiment not-a-coin): outcome: 'always 2' is not one of the choices",
        "lesson one-qubit, step 6 (experiment four-h): experiment: there is no workloads/four-h.qwl.yaml",
        "lesson two-qubits: after: 'lesson-zero' is not a lesson that comes before this one",
        "lesson two-qubits, step 3 (check): answer: 'qubit 7' is not one of the choices",
        "lesson two-qubits, step 8 (challenge): the solution is the workload the challenge starts from, so there is nothing to do",
    ]
    assert dict(course.script_problems({"companion": "1", "course": "c", "title": "t", "lessons": []})) == {
        "lessons": "[] should be non-empty"}
    # a script in a format this QWL does not read, and a folder that is no course
    newer = a_course(tmp_path, lambda s: s.update(companion="2"))
    with pytest.raises(QwlError, match="written in format '2' of the companion.*a newer QWL is needed"):
        course.check(newer)
    with pytest.raises(QwlError, match="no course.yaml here"):
        course.check(tmp_path)
    with pytest.raises(QwlError, match="no such folder"):
        course.check(tmp_path / "nowhere")


def test_what_a_run_shows():
    disagree = {"outcomes": ["01", "10"], "each_at_least": 0.4}
    assert course.holds(disagree, {"histogram": {"01": 489, "10": 511}}) is None
    assert course.holds(disagree, {"histogram": {"01": 489, "10": 511, "00": 0}}) is None      # a count of 0 did not appear
    assert course.holds(disagree, {"histogram": {"00": 519, "11": 481}}) == (
        "the run gave 00 in 519 of 1000 shots, 11 in 481 of 1000 shots: 01 and 10 did not appear; "
        "00 and 11 appeared and should not")
    assert "10 did not appear" in course.holds(disagree, {"histogram": {"01": 1000}})           # always 01 is not it
    assert course.holds(disagree, {"histogram": {"01": 900, "10": 100}}).endswith("10 came up in less than 40% of the shots")
    assert course.holds({"outcomes": ["0"]}, {"histogram": {"0": 1000}}) is None
    # which output, when a run has several, and a run with no counts
    two = {"first": {"0": 5}, "second": {"1": 5}, "energy": -1.0}
    assert "has to name one with 'of'" in course.holds({"outcomes": ["0"]}, two)
    assert course.holds({"outcomes": ["1"], "of": "second"}, two) is None
    assert course.holds({"outcomes": ["1"], "of": "energy"}, two) == "the run has no output 'energy' that is counts"
    assert course.holds({"outcomes": ["1"]}, {"energy": -1.0}) == "the run has no output that is counts"
    # a workload that names code or a program, or reaches outside this machine, is told apart
    assert not course._runs_code(yaml.safe_load((PART_1 / "workloads" / "bell.qwl.yaml").read_text()))
    assert course._runs_code({"tasks": {"t": {"compute": {"python": "steps:f"}}}})
    assert course._runs_code({"tasks": {"t": {"launch": ["solver"]}}})
    assert course._runs_code({"circuits": {"c": {"python": "lib:build"}}})


@ideal
def test_the_check_holds_a_script_to_the_simulator(tmp_path):
    """What a script says a run shows is run, not taken on trust."""
    bell = (PART_1 / "workloads" / "bell.qwl.yaml").read_text()

    def broken(script):
        one, two = steps(script, "one-qubit"), steps(script, "two-qubits")
        one[1]["shows"] = {"outcomes": ["0"]}                                  # says an H gate gives 0 every time
        one[2]["from"] = "twice-again"                                         # starts from the circuit it builds
        two[4]["experiment"] = "wide"                                          # a circuit that does not validate
        two[7]["solution"] = "two-coins"                                       # a solution that does not pass
        two.append({"challenge": "Make the qubits agree.", "from": "bell", "solution": "bell-again",
                    "passes_when": {"outcomes": ["00", "11"]}})                # met before the student does anything

    folder = a_course(tmp_path, broken,
                      twice_again=(PART_1 / "workloads" / "not-a-coin.qwl.yaml").read_text().replace("name: not-a-coin", "name: twice-again"),
                      wide=bell.replace("cx: [0, 1]", "cx: [0, 7]").replace("name: bell", "name: wide"),
                      bell_again=bell.replace("name: bell", "name: bell-again"),
                      left_over=bell.replace("name: bell", "name: left-over"))
    found = course.check(folder)
    assert found["valid"] is False
    wide, coin, twice, solution, start = told(found)
    assert wide == "workloads/wide.qwl.yaml: circuits.bell.ops[1]: qubit 7 is out of range; the circuit has 2 qubits"
    assert coin.startswith("lesson one-qubit, step 2 (experiment coin): the run does not show the outcome 'about half "
                           "each': the run gave 0 in ") and coin.endswith("of 1000 shots: 1 appeared and should not")
    assert twice == ("lesson one-qubit, step 3 (experiment not-a-coin): from: twice-again has the same circuit as "
                     "not-a-coin, so there is nothing to change")
    assert solution.startswith("lesson two-qubits, step 8 (challenge): the solution, two-coins, does not pass: the run "
                               "gave 00 in ") and solution.endswith("shots: 00 and 11 appeared and should not")
    assert start == ("lesson two-qubits, step 10 (challenge): bell, the circuit the challenge starts from, already "
                     "passes: there is nothing for the student to do")
    assert found["notes"] == ["workloads/bell-disagree.qwl.yaml is not named by any step",   # no longer the solution
                              "workloads/left-over.qwl.yaml is not named by any step"]


@ideal
def test_a_course_with_code_is_checked_only_when_told_to(tmp_path, capsys):
    """Checking a course runs its workloads, and a workload can name Python code or a program. A course fetched
    from somewhere else must not have its code run by a check that was not told to."""
    counted = (PART_1 / "workloads" / "coin.qwl.yaml").read_text().replace("name: coin", "name: coin-counted").replace(
        "outputs:", '  counted:\n    compute: {python: "steps:counted"}\noutputs:')
    folder = a_course(tmp_path, lambda s: steps(s, "one-qubit")[1].update(experiment="coin-counted"), coin_counted=counted)
    imported, called = folder / "workloads" / "imported.txt", folder / "workloads" / "called.txt"
    (folder / "workloads" / "steps.py").write_text(
        'import pathlib\n\npathlib.Path(__file__).with_name("imported.txt").write_text("x")\n\n\n'
        'def counted():\n    pathlib.Path(__file__).with_name("called.txt").write_text("x")\n    return 1\n')
    found = course.check(folder)
    assert found["valid"] is False and found["runs_code"] == ["coin-counted"] and found["ran"] is False
    assert told(found) == ["workloads/coin-counted.qwl.yaml: it names code or a program to run (compute, launch or "
                           "python), and checking a course runs its workloads. Read that code first; then check the "
                           "course with --allow-code"]
    assert not imported.exists() and not called.exists()                 # not even imported: nothing was validated
    assert cli.main(["course", "check", str(folder)]) == 1
    shown = capsys.readouterr()
    assert "none of them run" in shown.out and "--allow-code" in shown.err
    assert not imported.exists() and not called.exists()
    # told to, it runs the code as it runs the rest, and says that it did
    found = course.check(folder, allow_code=True)
    assert found["valid"] is True and found["ran"] is True and called.exists()
    assert found["notes"] == ["workloads/coin-counted.qwl.yaml names code or a program to run, which this check ran "
                              "(--allow-code); a companion teaches such a course only where the person who set it up "
                              "allows it"]
    assert cli.main(["course", "check", str(folder), "--allow-code"]) == 0
    assert capsys.readouterr().out.endswith("the course is sound\n")
    # a workload that calls a service at IBM has no place in a course of format 1, allowed or not
    calls = (PART_1 / "workloads" / "bell.qwl.yaml").read_text().replace("name: bell", "name: calls-ibm").replace(
        "outputs:", '  call:\n    invoke: {function: "ibm/circuit-function"}\noutputs:')
    folder = a_course(tmp_path / "second", lambda s: steps(s, "two-qubits")[4].update(experiment="calls-ibm"),
                      calls_ibm=calls)
    for allow in (False, True):
        found = course.check(folder, allow_code=allow)
        assert found["ran"] is False and told(found) == [
            "workloads/calls-ibm.qwl.yaml: it calls a service at IBM (invoke); a course's workloads in format 1 run on "
            "this machine only"]


def test_part_1_and_the_reading_course_share_their_workloads():
    """The companion's words are its own; its circuits are the reading course's, where that course prints them."""
    from test_tutorials import documents

    printed, shared = documents(), []
    for file in sorted((PART_1 / "workloads").glob("*.qwl.yaml")):
        doc = yaml.safe_load(file.read_text())
        assert doc["name"] == file.name[:-len(".qwl.yaml")]
        if doc["name"] in printed:
            assert doc == printed[doc["name"]], doc["name"]
            shared.append(doc["name"])
    assert shared == ["bell", "coin", "not-a-coin", "two-coins"]


def test_the_course_command_says_what_it_found(tmp_path, capsys):
    folder = a_course(tmp_path, lambda s: steps(s, "one-qubit")[1].update(outcome="heads"))
    assert cli.main(["course", "check", str(folder)]) == 1
    shown = capsys.readouterr()
    assert shown.err == "error: lesson one-qubit, step 2 (experiment coin): outcome: 'heads' is not one of the choices\n"
    assert cli.main(["course", "check", str(folder), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["errors"][0]["where"] == "lesson one-qubit, step 2 (experiment coin)"
    if ideal.args[0]:
        return                                                    # the rest runs the simulator
    assert cli.main(["course", "check", str(PART_1)]) == 0
    shown = capsys.readouterr().out
    assert "foundations: Part 1: Foundations  (format 1)" in shown
    assert "two-qubits  Two qubits: separate, then entangled: 4 tells, 2 experiments, 2 checks, 1 challenge" in shown
    assert shown.endswith("the course is sound\n")
