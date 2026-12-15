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
    """A copy of Part 1's first two lessons to break, with their workloads: ``change`` alters its script,
    ``files`` adds or replaces workloads."""
    folder = tmp_path / "course"
    shutil.copytree(PART_1, folder)
    script = yaml.safe_load((folder / "course.yaml").read_text())
    script["lessons"] = script["lessons"][:2]
    named = {s[key] for lesson in script["lessons"] for s in lesson["steps"]
             for key in ("experiment", "from", "solution") if key in s}
    for file in (folder / "workloads").glob("*.qwl.yaml"):
        if file.name[:-len(".qwl.yaml")] not in named:
            file.unlink()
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
    assert (found["course"], found["format"], found["seed"]) == ("foundations", "2", 7)
    assert [(x["id"], x["steps"]) for x in found["lessons"]] == [
        ("one-qubit", 6), ("two-qubits", 9), ("a-dial", 6), ("one-number", 8), ("two-questions", 11),
        ("really-entangled", 10)]
    assert found["lessons"][1]["experiments"] == 2 and found["lessons"][1]["challenges"] == 1
    assert sorted(found["workloads"]) == [
        "ask-x", "average", "average-half", "bell", "bell-disagree", "bell-x", "coin", "dial", "dial-sixty",
        "measure-twice", "not-a-coin", "one-flipped", "ones-then-h", "pair-ones", "pair-zeros", "quarter-turn",
        "three-h", "two-coins", "two-questions", "z-then-x"]
    assert len(list((PART_1 / "workloads").glob("*.qwl.yaml"))) == 20             # and none that no step names
    assert found["runs_code"] == []
    assert not (tmp_path / "home").exists()                      # its simulations ran in a home of their own
    assert agent.home() == tmp_path / "home"                     # and this process's home is as it was


def test_the_scripts_schema_is_a_valid_json_schema_and_matches_the_shipped_copy(capsys):
    import jsonschema

    jsonschema.Draft202012Validator.check_schema(course.SCHEMA)
    shipped = json.loads((ROOT / "schema" / "companion-2.schema.json").read_text())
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
    two[3] = {"explore": "an applet"}                            # a kind the format has not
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
    assert dict(course.script_problems({"companion": "2", "course": "c", "title": "t", "lessons": []})) == {
        "lessons": "[] should be non-empty"}
    # a script in a format this QWL does not read, and a folder that is no course
    newer = a_course(tmp_path, lambda s: s.update(companion="3"))
    with pytest.raises(QwlError, match="written in format '3' of the companion.*a newer QWL is needed"):
        course.check(newer)
    older = a_course(tmp_path / "older", lambda s: s.update(companion="1"))
    with pytest.raises(QwlError, match="format '1' of the companion, which this QWL no longer reads.*"
                                       'Format 2 is format 1 with more in it: write companion: "2"'):
        course.check(older)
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


def test_what_a_run_shows_when_it_is_a_number_or_a_sweep():
    half = {"of": "z", "near": 0.5, "within": 0.02}
    assert course.holds(half, {"z": 0.5000000000000002}) is None and course.holds(half, {"z": 0.52}) is None
    assert course.holds(half, {"z": 0.383}) == "the run gave 0.383 for 'z', and 0.48 to 0.52 passes"
    assert course.holds({"near": 0.5, "within": 0.02}, {"z": 0.5, "histogram": {"0": 1}}) is None    # the one number
    assert "has to name one with 'of'" in course.holds({"near": 0.5, "within": 0.02}, {"z": 0.5, "x": 0.1})
    assert course.holds(half, {"x": 0.5}) == "the run has no output 'z' that is a number"
    assert course.holds({"near": 1, "within": 0.1}, {"histogram": {"0": 1}}) == "the run has no output that is a number"
    assert course.window(half) == "0.48 to 0.52" and course.window({"near": -1, "within": 0.05}) == "-1.05 to -0.95"
    # a share of the shots, said as a percentage
    sixty = {"share_of": "1", "near": 0.6, "within": 0.05}
    assert course.holds(sixty, {"counts": {"0": 402, "1": 598}}) is None
    assert course.holds(sixty, {"counts": {"0": 321, "1": 679}}) == (
        "the run gave 67.9% for the share of 1, and 55% to 65% passes")
    assert course.holds(sixty, {"counts": {"0": 1000}}) == "the run gave 0% for the share of 1, and 55% to 65% passes"
    assert course.window(sixty) == "55% to 65%" and course.window({"share_of": "1", "near": 0.98, "within": 0.05}) == "93% to 100%"
    assert course.holds(sixty, {"counts": {"00": 5, "11": 5}}) == (
        "share_of: '1' has another number of bits than the outcomes of 'counts'")
    assert course.holds(sixty, {"z": 0.6}) == "the run has no output that is counts"
    assert course.measured(sixty, {"counts": {"0": 250, "1": 750}})[:2] == (0.75, "the share of 1")
    # a sweep: a list of numbers, or of counts, each point near its own number
    curve = {"of": "z", "near": [1, 0, -1], "within": 0.001}
    assert course.holds(curve, {"z": [1, 2.2e-16, -1]}) is None
    assert course.holds(curve, {"z": [1, 0.5, -0.5]}) == (
        "the run gave, for 'z', 0.5 at point 1, where -0.001 to 0.001 passes; -0.5 at point 2, where -1.001 to -0.999 passes")
    assert course.holds(curve, {"z": [1, 0]}) == "the run gave 2 numbers for 'z', and the rule is about a sweep of 3"
    assert course.holds(curve, {"z": 1.0}) == "the run gave one number for 'z', and the rule is about a sweep of 3"
    assert course.holds(half, {"z": [0.5, 0.5]}) == "the run gave 2 numbers for 'z', a sweep, and the rule is about one number"
    climb = {"share_of": "1", "near": [0, 0.5, 1], "within": 0.06}
    assert course.holds(climb, {"h": [{"0": 1000}, {"0": 475, "1": 525}, {"1": 1000}]}) is None
    assert course.holds(climb, {"h": [{"0": 1000}, {"0": 100, "1": 900}, {"1": 1000}]}) == (
        "the run gave, for the share of 1, 90% at point 1, where 44% to 56% passes")
    far = course.holds({"of": "z", "near": [0] * 5, "within": 0.1}, {"z": [1, 1, 1, 1, 1]})
    assert far.count("at point") == 3 and far.endswith("; and 2 more points are off")
    # several rules: all of them hold, and each that does not says why
    both = [{"of": "z", "near": 1, "within": 0.05}, {"of": "x", "near": -1, "within": 0.05}, {"of": "c", "outcomes": ["0"]}]
    assert course.holds(both, {"z": 1.0, "x": -1.0, "c": {"0": 9}}) is None
    assert course.holds(both, {"z": 1.0, "x": 1.0, "c": {"1": 9}}) == (
        "the run gave 1 for 'x', and -1.05 to -0.95 passes; the run gave 1 in 9 of 9 shots: 0 did not appear; "
        "1 appeared and should not")
    # how far a share strays by chance
    assert course.scatter(sixty, {"counts": {"0": 400, "1": 600}}) == (pytest.approx(0.01549, abs=1e-5), 1000)
    assert course.scatter(climb, {"h": [{"0": 100}, {"0": 50, "1": 50}, {"1": 100}]}) == (pytest.approx(0.05), 100)
    assert course.scatter(half, {"z": 0.5}) is None


def test_a_rule_that_is_not_well_formed_and_the_keys_format_2_adds(tmp_path):
    for rule, said in (({"near": 0.5}, ["'within' is a required property"]),
                       ({"near": 0.5, "within": 0}, ["within: 0 is less than or equal to the minimum of 0"]),
                       ({"near": "half", "within": 0.1}, ["near: 'half' is not valid under any of the given schemas"]),
                       ({"near": 0.5, "within": 0.1, "outcomes": ["0"]},
                        ["a rule is about counts (outcomes) or about a number (near, within), not both; give two rules in a list"]),
                       ({"share_of": "1", "near": 1.5, "within": 0.1}, ["near: a share of the shots is between 0 and 1"]),
                       ({"outcomes": ["0"], "each_at_least": 2}, ["each_at_least: 2 is greater than the maximum of 1"]),
                       ([], ["a list of rules has at least one rule"]),
                       ([{"outcomes": ["0"]}, {"within": 1}], ["rule 2: 'near' is a required property"]),
                       ("about half", ["a rule is a mapping: {outcomes, each_at_least} for counts, or {near, within} for a number"])):
        assert course.rule_problems(rule) == said, rule
    assert course.rule_problems([{"outcomes": ["0"]}, {"of": "z", "near": [1, 0], "within": 0.01}]) == []
    script = yaml.safe_load((PART_1 / "course.yaml").read_text())
    names = [p.name[:-len(".qwl.yaml")] for p in (PART_1 / "workloads").glob("*.qwl.yaml")]
    one, two = steps(script, "one-qubit"), steps(script, "two-qubits")
    one[2].update(hints=["Look at the line for the H gate.", "Ask for one more of it."], beside="coin")
    one[4]["hints"] = ["Think of the run with two H gates."]
    two[7].update(hints=["Which gate flips a qubit?"], passes_when=[{"outcomes": ["01", "10"], "each_at_least": 0.4}])
    assert course.script_problems(script, names) == []
    assert course.FORMAT == "2" and script["companion"] == "2"
    one[1]["beside"] = "not-a-coin"                               # an experiment that comes later
    one[2]["beside"] = "bell-disagree"                            # a workload, and no experiment
    one[5]["shows"] = {"near": 0.5}
    two[7]["passes_when"] = [{"outcomes": ["01"]}, {"share_of": "1", "near": 2, "within": 0.1}]
    two[7]["hints"] = []
    assert [f"{where}: {message}" for where, message in course.script_problems(script, names)] == [
        "lesson one-qubit, step 6 (experiment three-h).shows: 'within' is a required property",
        "lesson two-qubits, step 8 (challenge).passes_when: rule 2: near: a share of the shots is between 0 and 1",
        "lesson two-qubits, step 8 (challenge).hints: [] should be non-empty"]
    one[5]["shows"], two[7]["passes_when"] = {"outcomes": ["0", "1"]}, {"outcomes": ["01", "10"]}
    del two[7]["hints"]
    two[2]["recall"] = "nowhere"                                  # no such workload
    two[7]["recall"] = ["two-coins", "bell-disagree"]             # several, one of them a circuit they never ran
    assert [f"{where}: {message}" for where, message in course.script_problems(script, names)] == [
        "lesson one-qubit, step 2 (experiment coin): beside: 'not-a-coin' is not an experiment that comes before this one",
        "lesson one-qubit, step 3 (experiment not-a-coin): beside: 'bell-disagree' is not an experiment that comes before this one",
        "lesson two-qubits, step 3 (check): recall: there is no workloads/nowhere.qwl.yaml"]


DIAL = """qwl: "0.3"
name: dial
circuits:
  turn:
    qubits: 1
    parameters: [theta]
    ops:
      - ry(theta): 0
      - measure_all
tasks:
  scan:
    sample: turn
    bind:
      theta: {from: 0, to: pi, points: 3}
    shots: 1000
outputs:
  histograms: ${tasks.scan.counts}
"""
AVERAGE = """qwl: "0.3"
name: average
circuits:
  turn:
    qubits: 1
    parameters: [theta]
    ops:
      - ry(theta): 0
observables:
  z: {paulis: {Z: 1.0}}
tasks:
  scan:
    estimate: turn
    observables: [z]
    bind:
      theta: THETA
outputs:
  z: ${tasks.scan.values.z}
"""
TURNED = """qwl: "0.3"
name: NAME
circuits:
  turn:
    qubits: 1
    ops:
      - ry(ANGLE): 0
      - measure_all
tasks:
  run:
    sample: turn
    shots: 1000
outputs:
  counts: ${tasks.run.counts}
"""


@ideal
def test_the_check_holds_numbers_and_sweeps_to_the_simulator_and_notes_a_window_chance_can_miss(tmp_path):
    def third(script):
        script["lessons"].append({"id": "dial", "title": "A dial", "after": "two-qubits", "goal": "Read a curve.", "steps": [
            {"experiment": "dial", "request": "The angle left open.", "wording": "given", "send": "Leave the angle open.",
             "predict": "How does the share of 1s climb?", "choices": ["in equal steps", "slow, fast, slow"],
             "outcome": "slow, fast, slow", "hints": ["Look at the two ends."],
             "shows": {"share_of": "1", "near": [0, 0.5, 1], "within": 0.06}},
            {"challenge": "An angle that gives 1 in about 60% of the shots.", "from": "quarter-turn",
             "hints": ["Read it from between two points of your curve."],
             "passes_when": {"share_of": "1", "near": 0.6, "within": 0.05}, "solution": "dial-sixty"},
            {"experiment": "average", "from": "dial", "beside": "dial", "request": "The Z average.", "wording": "own",
             "predict": "What is it at the ends?", "choices": ["1 and -1", "0 and 1"], "outcome": "1 and -1",
             "shows": [{"of": "z", "near": [1, 0, -1], "within": 0.001}]},
            {"challenge": "The angle where the average is one half.", "from": "average",
             "passes_when": {"of": "z", "near": 0.5, "within": 0.02}, "solution": "average-half"}]})

    files = dict(dial=DIAL, average=AVERAGE.replace("THETA", "{from: 0, to: pi, points: 3}"),
                 average_half=AVERAGE.replace("THETA", "pi/3").replace("name: average", "name: average-half"),
                 quarter_turn=TURNED.replace("NAME", "quarter-turn").replace("ANGLE", "pi/2"),
                 dial_sixty=TURNED.replace("NAME", "dial-sixty").replace("ANGLE", "9*pi/16"))
    found = course.check(a_course(tmp_path, third, **files))
    assert found["valid"] is True and found["errors"] == [] and found["notes"] == []
    assert found["lessons"][2] == {"id": "dial", "title": "A dial", "steps": 4, "tells": 0, "experiments": 2,
                                   "checks": 0, "challenges": 2}

    def broken(script):
        third(script)
        dial = steps(script, "dial")
        dial[0]["shows"]["near"] = [0, 0.25, 1]                   # says the middle of the curve is a quarter
        dial[1]["passes_when"]["within"] = 0.02                   # a window that 1000 shots can miss by chance
        dial[2]["shows"] = [{"of": "z", "near": [1, 0, -1], "within": 0.001}, {"of": "x", "near": 0, "within": 1}]
        dial[3]["solution"], dial[3]["from"] = "average", "average-half"

    found = course.check(a_course(tmp_path / "second", broken, **files))
    curve, question, solution, start = told(found)
    assert curve.startswith("lesson dial, step 1 (experiment dial): the run does not show the outcome 'slow, fast, "
                            "slow': the run gave, for the share of 1, ") and curve.endswith(
                                "at point 1, where 19% to 31% passes")
    assert question == ("lesson dial, step 3 (experiment average): the run does not show the outcome '1 and -1': "
                        "the run has no output 'x' that is a number")
    assert solution == ("lesson dial, step 4 (challenge): the solution, average, does not pass: the run gave 3 "
                        "numbers for 'z', a sweep, and the rule is about one number")
    assert start == ("lesson dial, step 4 (challenge): average-half, the circuit the challenge starts from, already "
                     "passes: there is nothing for the student to do")
    assert found["notes"] == ["lesson dial, step 2 (challenge): within: 0.02 is less than three times the scatter of a "
                              "share from 1000 shots (0.046), so a right answer would fail now and then by chance"]


def test_the_check_notes_words_a_student_trips_on():
    """Two faults a student found taking the lessons, which the check can see without one: words that lean on
    another lesson while the step shows nothing of it, and a long lead-in before a step."""
    script = yaml.safe_load((PART_1 / "course.yaml").read_text())
    assert course.reading_notes(script) == []                     # Part 1 has neither
    one, two = steps(script, "one-qubit"), steps(script, "two-qubits")
    del two[1]["recall"]                                          # "as the single qubit did in lesson 1", unshown
    two[4]["request"] = "The pair of lesson 1 again."             # an experiment that starts from nothing
    two[7]["challenge"] += " As in lesson 1."                     # a challenge that starts from a circuit: shown
    one[0]["tell"] += " word" * 140
    found = course.reading_notes(script)
    assert [where for where, _ in found] == ["lesson one-qubit, step 2 (experiment coin)",
                                             "lesson two-qubits, step 2 (experiment two-coins)",
                                             "lesson two-qubits, step 5 (experiment bell)"]
    assert "words are said before this step, in one go; past 130 a student stops reading" in found[0][1]
    assert found[1][1].startswith("its words name another lesson, and the step shows nothing of it")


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
    # a workload that calls a service at IBM has no place in a course, allowed or not
    calls = (PART_1 / "workloads" / "bell.qwl.yaml").read_text().replace("name: bell", "name: calls-ibm").replace(
        "outputs:", '  call:\n    invoke: {function: "ibm/circuit-function"}\noutputs:')
    folder = a_course(tmp_path / "second", lambda s: steps(s, "two-qubits")[4].update(experiment="calls-ibm"),
                      calls_ibm=calls)
    for allow in (False, True):
        found = course.check(folder, allow_code=allow)
        assert found["ran"] is False and told(found) == [
            "workloads/calls-ibm.qwl.yaml: it calls a service at IBM (invoke); a course's workloads run on this "
            "machine only"]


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
    assert shared == ["average", "bell", "coin", "dial", "not-a-coin", "two-coins", "two-questions"]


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
    assert "foundations: Part 1: Foundations  (format 2)" in shown
    assert "two-qubits        Two qubits: separate, then entangled: 4 tells, 2 experiments, 2 checks, 1 challenge" in shown
    assert "really-entangled  Is it really entangled?: 4 tells, 3 experiments, 3 checks" in shown
    assert shown.endswith("the course is sound\n")
