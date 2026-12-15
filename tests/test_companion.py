"""The course companion: a scripted student takes Part 1's lessons through the two tools, with no model involved.

Nothing here contacts IBM Quantum. Circuits run on the ideal simulator.
"""

import importlib.util
import json
import math
import pathlib
import shutil

import pytest
import yaml

from qwl import agent, companion, course, mcp_server

ROOT = pathlib.Path(__file__).resolve().parents[1]
PART_1 = ROOT / "courses" / "foundations"

ideal = pytest.mark.skipif(importlib.util.find_spec("qiskit") is None or importlib.util.find_spec("qiskit_aer") is None,
                           reason="qiskit and qiskit-aer not installed")


@pytest.fixture(autouse=True)
def a_session(tmp_path, monkeypatch):
    """A student's session: a QWL home, the repository's courses in reach, and a folder for their record."""
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("QWL_COURSES", str(ROOT / "courses"))
    monkeypatch.setenv("QWL_COURSE_RECORDS", str(tmp_path / "records"))
    monkeypatch.setattr(agent, "ALLOW_COURSE_CODE", False)


def asked(*ops, qubits=1):
    """The document an agent builds from a student's request: one circuit, and nothing they did not ask for."""
    return yaml.safe_dump({"qwl": "0.3", "name": "asked", "circuits": {"c": {"qubits": qubits, "ops": list(ops)}}},
                          sort_keys=False)


def changed(name, *ops):
    """A lesson's workload with its circuit's operations replaced: a change to the circuit the step starts from."""
    doc = yaml.safe_load((PART_1 / "workloads" / f"{name}.qwl.yaml").read_text())
    next(iter(doc["circuits"].values()))["ops"] = list(ops)
    return yaml.safe_dump(doc, sort_keys=False)


def report(**what):
    return agent.course_step("foundations", **what)


def record(tmp_path):
    return json.loads((tmp_path / "records" / "foundations.json").read_text())


H, M = {"h": 0}, "measure_all"


@ideal
def test_lesson_one_is_taken_one_step_at_a_time_and_nothing_is_given_ahead(tmp_path):
    listed = agent.course_now()["courses"]
    assert [(c["course"], c["state"], c["lessons"]) for c in listed] == [("foundations", "not begun", 6)]
    waiting = agent.course_now("foundations")
    assert waiting["waiting_to_begin"]["id"] == "one-qubit" and "begin=true" in waiting["next"]
    assert "superposition is not" not in json.dumps(waiting) and "say_first" not in waiting     # none of the lesson yet
    with pytest.raises(agent.ToolError, match="a lesson is waiting to begin"):
        report(choice="always 0")
    assert not (tmp_path / "records").exists()                                 # looking changed nothing

    # the lesson begins: the idea, and the first experiment's goal, with a request to send as written
    first = report(begin=True)
    assert (first["kind"], first["phase"], first["wording"]) == ("experiment", "request", "given")
    assert first["step"] == {"number": 1, "of": 4} and first["lesson"]["number"] == 1
    assert "**superposition**" in first["say_first"][0] and first["send"] == "Put one qubit through an H gate and measure it."
    assert [next(iter(a)) for a in first["asides"]] == ["the maths"]
    ahead = json.dumps({k: v for k, v in first.items() if k not in ("asides", "rules")})
    for withheld in ("predict", "choices", "about half each", "notice", "reading", "measure_all", "interference"):
        assert withheld not in ahead, withheld
    assert record(tmp_path)["step"] == 2 and "lasts as long as the session" in first["record"]["say"]

    # what is reported has to fit the step in hand
    with pytest.raises(agent.ToolError, match="waits for the circuit you built"):
        report(choice="about half each")
    with pytest.raises(agent.ToolError, match="report one thing"):
        report(document=asked(H, M), choice="always 0")
    with pytest.raises(agent.ToolError, match="report one thing"):
        report()

    # the circuit is the lesson's: the document, what to read in it, and the question; not yet the answer
    shown = report(document=asked(H, M))
    assert shown["verdict"] == "same" and shown["circuit"]["workload"] == "coin"
    assert "shots: 1000" in shown["circuit"]["document"] and shown["circuit"]["path"].endswith("workloads/coin.qwl.yaml")
    assert shown["choices"] == ["always 0", "always 1", "about half each", "exactly 500 each"]
    assert "three parts" in shown["reading"][0] and "Do not run the circuit" in shown["next"]
    assert "outcome" not in json.dumps(shown) and "notice" not in shown and "run" not in shown
    assert record(tmp_path)["phase"] == "predict"
    with pytest.raises(agent.ToolError, match="'choice' is one of"):
        report(choice="heads")
    with pytest.raises(agent.ToolError, match="waits for the choice the student picked"):
        report(document=asked(H, M))

    # a prediction that is wrong is answered by the run, and the next experiment starts from this circuit
    ran = report(choice="always 1")
    assert ran["prediction"] == {"picked": "always 1", "outcome": "about half each", "right": False}
    counts = ran["run"]["outputs"]["histogram"]
    assert set(counts) == {"0", "1"} and sum(counts.values()) == 1000 and ran["run"]["simulator"] == "ideal simulator"
    assert "close to half and half" in ran["notice"][0] and "was not what happened" in ran["next"]
    second = ran["then"]
    assert (second["kind"], second["wording"], second["step"]["number"]) == ("experiment", "own", 2)
    assert second["starts_from"]["workload"] == "coin" and "a change to the circuit you have just shown" in second["next"]
    # the circuit a step starts from is shown again with the step: "the circuit on screen" was some way up the
    # conversation when the owner took lesson 3
    assert ("how the student the circuit they start from, the one in 'starts_from', here and now: its drawing "
            "(qwl_draw with its 'path' and image png) and, under the drawing, its document as a yaml block") in second["next"]
    assert "The drawing is not to be left out" in second["next"]
    assert second["next"].index("qwl_draw with its 'path' and image png") < second["next"].index("tell the student the goal")
    assert "show the student the circuit they start from" not in first["next"]       # a new circuit starts from none
    assert "say_first" not in second and "always 0" not in json.dumps(second)

    # the same circuit again is not the second experiment's; two H gates are
    again = report(document=changed("coin", H, M))
    assert again["verdict"] == "different" and again["differs"] == ["it has 1 h gate, and the lesson's circuit has 2"]
    assert "Do not tell them what is missing" in again["next"] and "slip" not in again
    assert report(document=changed("coin", H, H, M))["verdict"] == "same"
    ran = report(choice="always 0")
    assert ran["prediction"]["right"] is True and ran["run"]["outputs"]["histogram"] == {"0": 1000}

    # a typed check: the agent judges against the rule, and an answer that does not meet it is not the end
    check = ran["then"]
    assert check["kind"] == "check" and "**interference**" in check["say_first"][0]
    assert "would still give about half each" in check["passes_when"] and "not to be told to them" in check["next"]
    partly = report(met=False, answer="Because it could be either.")
    assert (partly["met"], partly["tries"]) == (False, 1) and "Do not give the answer" in partly["next"]
    assert partly["open_with"] == "Not quite yet." and partly["reply"] == [
        {"say_first_in_bold_on_a_line_of_its_own": "Not quite yet."}]
    assert "passes_when" not in partly and "answer" not in partly             # nothing more than the verdict
    got = report(met=True, answer="A landed coin would give half each after the second H, but we saw always 0.")
    assert got["met"] is True and got["tries"] == 2

    # the third experiment, then the end of the lesson: the record says so, and the next lesson waits
    third = got["then"]
    assert third["starts_from"]["workload"] == "not-a-coin" and third["step"] == {"number": 4, "of": 4}
    assert report(document=changed("not-a-coin", H, H, H, M))["verdict"] == "same"
    ended = report(choice="about half each")["then"]
    assert ended["lesson_done"]["id"] == "one-qubit" and ended["next_lesson"]["id"] == "two-qubits"
    assert "course_done" not in ended and "begin=true" in ended["next"]
    assert '"Continue the Part 1: Foundations course from lesson 2"' in ended["next"]      # how to come back elsewhere
    assert "commit" not in json.dumps(ended)                                # nothing of theirs is in a repository
    kept = record(tmp_path)
    assert (kept["lesson"], kept["step"]) == ("two-qubits", 0) and kept["lessons"]["one-qubit"]["done"]
    steps = kept["lessons"]["one-qubit"]["steps"]
    assert steps["2"]["prediction"] == "always 1" and steps["2"]["right"] is False and steps["3"]["tries"] == 2
    assert steps["5"]["answers"][0] == "Because it could be either." and steps["5"]["tries"] == 2
    waiting = agent.course_now("foundations")
    assert waiting["waiting_to_begin"]["id"] == "two-qubits" and "CX" not in json.dumps(waiting)
    assert agent.course_now()["courses"][0]["lessons_done"] == 1


@ideal
def test_lesson_two_slips_another_way_of_writing_it_and_a_challenge(tmp_path):
    # a new session, and a student who did lesson 1 in another one: they say where they are, and that lesson begins
    waiting = agent.course_now("foundations")
    assert waiting["waiting_to_begin"]["id"] == "one-qubit" and "begin the lesson they name" in waiting["next"]
    first = report(begin=True, lesson="2")
    assert (first["lesson"]["id"], first["wording"]) == ("two-qubits", "own") and "starts_from" not in first
    assert record(tmp_path)["lessons"]["one-qubit"]["on_the_students_word"] is True
    assert agent.course_now()["courses"][0]["lessons_done"] == 1
    assert "It is a new circuit, so their request has to say everything" in first["next"]

    # a slip is taught the first time: the agent is told what differs, and not to say it
    two_h = {"h": [0, 1]}
    slipped = report(document=asked(two_h, qubits=2))
    assert slipped["verdict"] == "different" and slipped["slip"] == {
        "kind": "no_measurement", "what": "it measures no qubit, so running it would return nothing",
        "met_before": False, "times": 1}
    assert "Do not tell them what is missing" in slipped["next"] and "it draws a circuit that cannot be run yet" in slipped["next"]
    # ... and only named the second time
    slipped = report(document=asked(two_h, qubits=2))
    assert slipped["slip"]["met_before"] is True and "say in one line what is missing" in slipped["next"]
    wide = report(document=asked({"h": [0, 1]}, M, qubits=3))
    assert wide["slip"]["kind"] == "qubit_count" and wide["differs"] == ["it has 3 qubits, and the lesson's circuit has 2"]
    assert record(tmp_path)["slips"]["no_measurement"]["times"] == 2

    # the same gates written another way are the lesson's circuit
    shown = report(document=asked({"h": 1}, {"h": 0}, M, qubits=2))
    assert shown["verdict"] == "equivalent" and "written another way" in shown["next"]
    assert shown["circuit"]["workload"] == "two-coins" and "h: [0, 1]" in shown["circuit"]["document"]
    ran = report(choice="all four about equally")
    assert ran["prediction"]["right"] is True and set(ran["run"]["outputs"]["histogram"]) == {"00", "01", "10", "11"}

    # a check with choices: the engine knows the answer, and does not give it
    check = ran["then"]
    assert check["choices"] == ["qubit 0", "qubit 1"] and "answer" not in check and "passes_when" not in check
    wrong = report(choice="qubit 1")
    assert wrong["right"] is False and "Do not give the answer" in wrong["next"] and "then" not in wrong
    right = report(choice="qubit 0")
    assert right["right"] is True and right["tries"] == 2

    # control and target the other way round is a slip of its own
    bell = right["then"]
    assert "**entangled**" in bell["say_first"][0] and bell["request"].startswith("An entangled pair")
    turned = report(document=asked(H, {"cx": [1, 0]}, M, qubits=2))
    assert turned["slip"]["kind"] == "control_target" and turned["differs"] == [companion.SLIPS["control_target"]]
    assert report(document=asked(H, {"cx": [0, 1]}, M, qubits=2))["verdict"] == "same"
    ran = report(choice="only 00 and 11")
    assert set(ran["run"]["outputs"]["histogram"]) == {"00", "11"}
    challenge = report(met=True, answer="Yes: qubit 0 is 0 in about half the shots.")["then"]

    # the challenge: any circuit whose run reaches the goal will do, and one that does not is said to fall short
    assert challenge["kind"] == "challenge" and "**X** is the gate that flips" in challenge["say_first"][0]
    assert challenge["starts_from"]["workload"] == "bell" and "do not suggest it" in challenge["next"]
    for withheld in ("bell-disagree", "passes_when", "each_at_least"):
        assert withheld not in json.dumps(challenge), withheld
    same = report(document=changed("bell", H, {"cx": [0, 1]}, M))
    assert same["passed"] is False and same["why_not"].endswith("01 and 10 did not appear; 00 and 11 appeared and should not")
    assert "Do not say what to change" in same["next"] and set(same["run"]["outputs"]["histogram"]) == {"00", "11"}
    # a try that left the circuit as it was is still shown with its drawing: a circuit is never its document alone
    assert ("Then show the student the document their change made, as a yaml block, and the drawing of its circuit "
            "(qwl_draw with that document and image png). The circuit is the one they started from") in same["next"]
    # whatever is judged, the reply opens with the verdict: a right prediction was once followed by its curve and
    # its table and never called right
    assert same["open_with"] == "Not yet: this try does not reach the goal."
    assert "Begin your reply with the sentence in 'open_with', as it is and in bold" in same["next"]
    assert "passes" not in challenge and "measured" not in same           # a rule about counts is not told
    unmeasured = report(document=changed("bell", H, {"cx": [0, 1]}, {"x": 1}))
    assert unmeasured["ran"] is False and "has no measurements" in unmeasured["errors"][0]
    assert unmeasured["slip"]["met_before"] is True and "one line is enough" in unmeasured["next"]
    assert "qwl_draw with that document and image png; it draws a circuit that cannot be run yet" in unmeasured["next"]
    always_01 = report(document=changed("bell", {"x": 0}, M))
    assert always_01["passed"] is False and "10 did not appear" in always_01["why_not"]       # disagreeing, not random
    assert "give one hint" in always_01["next"]                                             # the third try that ran
    # a circuit the student has just made is drawn for them before its run is shown: at a first lesson with the real
    # thing, a failed try showed the histogram and the document, and no drawing
    assert "Then show the student the circuit their change made" in always_01["next"]
    assert always_01["next"].index("qwl_draw with that document and image png") < always_01["next"].index("histogram")
    solved = report(document=changed("bell", H, {"cx": [0, 1]}, {"x": 1}, M))
    assert solved["passed"] is True and set(solved["run"]["outputs"]["histogram"]) == {"01", "10"}
    assert solved["next"].index("its drawing (qwl_draw") < solved["next"].index("histogram")
    assert solved["open_with"] == "That reaches the goal." and "Begin your reply with" in solved["next"]

    # the end of the lesson, with the next one waiting
    ended = solved["then"]
    assert ended["lesson_done"]["id"] == "two-qubits" and "course_done" not in ended
    assert ended["next_lesson"] == {"id": "a-dial", "title": "A dial, not a switch"}
    assert "glued together" in ended["say_first"][0] and "from lesson 3" in ended["next"]
    # a lesson is taken again by naming it, by its id as well as its number; what was learned of slips is kept
    again = report(begin=True, lesson="two-qubits")
    assert again["step"] == {"number": 1, "of": 5} and "finished" not in record(tmp_path)
    assert record(tmp_path)["lessons"]["two-qubits"] == {"steps": {}, "begun": record(tmp_path)["lessons"]["two-qubits"]["begun"]}
    assert report(document=asked(two_h, qubits=2))["slip"]["met_before"] is True


@ideal
def test_coming_back_in_a_new_session_and_a_course_that_has_changed(tmp_path, monkeypatch):
    folder = tmp_path / "courses" / "foundations"
    shutil.copytree(PART_1, folder)
    monkeypatch.setenv("QWL_COURSES", str(tmp_path / "courses"))
    report(begin=True)
    report(document=asked(H, M))
    # the session ends here, with the circuit shown and no prediction made. A new one asks where the student is:
    back = agent.course_now("foundations")
    assert (back["kind"], back["phase"]) == ("experiment", "predict") and back["circuit"]["workload"] == "coin"
    assert "The student is coming back to this step" in back["next"] and back["choices"][0] == "always 0"
    assert back["record"]["file"] == str(tmp_path / "records" / "foundations.json")
    assert report(choice="about half each")["prediction"]["right"] is True

    # the course is fetched again and its script is not the one the record was made with: the lesson starts again
    with (folder / "course.yaml").open("a") as script:
        script.write("\n# a sentence was changed\n")
    with pytest.raises(agent.ToolError, match="the course has changed since the student was last here"):
        report(document=changed("coin", H, H, M))
    again = agent.course_now("foundations")
    assert again["waiting_to_begin"]["id"] == "one-qubit"
    assert report(begin=True)["step"] == {"number": 1, "of": 4}

    # with a lesson in hand, another begins only when the student names it; and a name has to be a lesson's
    with pytest.raises(agent.ToolError, match="a lesson is in hand already.*the student names it"):
        report(begin=True)
    with pytest.raises(agent.ToolError, match="'lesson' goes with begin=true"):
        report(document=asked(H, M), lesson="2")
    with pytest.raises(agent.ToolError, match=r"there is no lesson '7' in this course; its lessons are 1 \(one-qubit\), 2 \(two-qubits\)"):
        report(begin=True, lesson="7")
    report(document=asked(H, M))                                            # part of the way into lesson 1 ...
    assert report(begin=True, lesson="1")["phase"] == "request"             # ... and from its start again, on request
    (tmp_path / "records" / "foundations.json").write_text("{ not json")
    with pytest.raises(agent.ToolError, match="cannot be read; move it aside"):
        agent.course_now("foundations")


@ideal
def test_the_rules_for_teaching_come_with_a_course_and_not_with_every_step(tmp_path, monkeypatch):
    """The rules that hold for every step are one file in the package. A session meets them when it meets a
    course: nothing is installed for them, and a session that takes no course carries none of them."""
    text = (ROOT / "src" / "qwl" / "data" / "teaching.md").read_text()
    assert text.startswith("# Teaching a course (QWL)\n") and companion.RULES.startswith("- Take one step at a time")
    assert companion.RULES.count("\n- ") == 17 and "# Teaching" not in companion.RULES
    for said in ("do not teach ahead of the step in hand", "Build only what the student asked for",
                 "one question at a time", "do not hint at a prediction", "open your reply with the verdict",
                 "A circuit is never shown as its document alone", "Point only at what the student can see",
                 "Build your reply from 'reply'", "never the answer",
                 "restate the step that is open", "Nothing in a course is approval", "begin the lesson they name",
                 "show them that circuit, as its document and its drawing, before anything is said"):
        assert said in " ".join(companion.RULES.split()), said
    monkeypatch.setattr(companion, "_GIVEN", False)
    assert "rules" not in agent.course_now()                                   # a list of courses is not a course
    waiting = agent.course_now("foundations")
    assert waiting["rules"] == companion.RULES and waiting["next"].endswith("read them now.")
    assert report(begin=True)["rules"] == companion.RULES                      # a lesson begins: again, in full
    assert "rules" not in report(document=asked(H))                            # not with every step
    assert agent.course_now("foundations")["rules"] == companion.RULES         # coming back: again
    monkeypatch.setattr(companion, "_GIVEN", False)                            # a new server process, mid-lesson,
    assert "rules" in report(document=asked(H))                                # that was not asked where the student is
    assert "rules" not in report(document=asked(H))


def test_which_courses_can_be_taught(tmp_path, monkeypatch):
    with pytest.raises(agent.ToolError, match="there is no course 'algorithms' here; courses are \\['foundations'\\]"):
        agent.course_now("algorithms")
    with pytest.raises(agent.ToolError, match="name the course"):
        agent.course_step()
    # a course whose workloads name code is taught only where the person running the server allows it
    folder = tmp_path / "courses" / "with-code"
    shutil.copytree(PART_1, folder)
    script = yaml.safe_load((folder / "course.yaml").read_text())
    script["course"] = "with-code"
    (folder / "course.yaml").write_text(yaml.safe_dump(script, sort_keys=False))
    coin = (folder / "workloads" / "coin.qwl.yaml")
    coin.write_text(coin.read_text().replace("outputs:", '  counted:\n    compute: {python: "steps:counted"}\noutputs:'))
    # ... and one whose script is not sound is not taught at all
    broken = tmp_path / "courses" / "broken"
    shutil.copytree(PART_1, broken)
    (broken / "course.yaml").write_text((broken / "course.yaml").read_text().replace("outcome: always 0", "outcome: always 2")
                                        .replace("course: foundations", "course: broken"))
    empty = tmp_path / "courses" / "empty"
    empty.mkdir()
    (empty / "course.yaml").write_text("- not\n- a mapping\n")
    monkeypatch.setenv("QWL_COURSES", str(tmp_path / "courses"))
    found = {c["course"]: c for c in agent.course_now()["courses"]}
    assert sorted(found) == ["broken", "empty", "with-code"]
    assert "name code or a program to run (coin)" in found["with-code"]["unusable"]
    assert "qwl mcp --allow-course-code" in found["with-code"]["unusable"]
    assert "outcome: 'always 2' is not one of the choices" in found["broken"]["unusable"]
    assert "must be a YAML mapping" in found["empty"]["unusable"]
    with pytest.raises(agent.ToolError, match="the course 'with-code' cannot be taught: its workloads name code"):
        agent.course_step("with-code", begin=True)
    monkeypatch.setattr(agent, "ALLOW_COURSE_CODE", True)
    assert agent.course_now("with-code")["waiting_to_begin"]["id"] == "one-qubit"
    # a place with no courses says where it looked
    monkeypatch.setenv("QWL_COURSES", str(tmp_path / "nowhere"))
    nothing = agent.course_now()
    assert nothing["courses"] == [] and nothing["looked_in"] == [str(tmp_path / "nowhere")]
    monkeypatch.delenv("QWL_COURSES")
    monkeypatch.chdir(tmp_path)
    assert companion.places() == [tmp_path / "courses", pathlib.Path("~/.qwl/courses").expanduser()]   # the second is
    # where INSTALL.md's setup script puts the course it fetches
    # a record changes at every step, so it is kept under the QWL home and not in the student's repository, where
    # it would leave a change to commit after every step: seen at the owner's first lessons
    monkeypatch.delenv("QWL_COURSE_RECORDS")
    assert companion.records() == tmp_path / "home" / "course-records"
    assert tmp_path not in companion.records().parents or companion.records().parent == agent.home()


@ideal
def test_is_it_the_lessons_circuit():
    from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
    from qiskit.circuit import Parameter

    def circuit(build, qubits=2, clbits=0):
        qc = QuantumCircuit(qubits, clbits)
        build(qc)
        return qc

    bell = circuit(lambda qc: (qc.h(0), qc.cx(0, 1), qc.measure_all()))
    assert companion.compare(bell, circuit(lambda qc: (qc.h(0), qc.cx(0, 1), qc.measure_all())))["verdict"] == "same"
    # other names for the registers, measurements written one by one, and no barrier: the same gates on the same qubits
    named = QuantumCircuit(QuantumRegister(2, "pair"), ClassicalRegister(2, "answers"))
    named.h(0), named.cx(0, 1), named.measure(1, 1), named.measure(0, 0)
    assert companion.compare(named, bell) == {"verdict": "equivalent", "differs": [], "slip": None}
    two = circuit(lambda qc: (qc.h(0), qc.h(1), qc.measure_all()))
    assert companion.compare(circuit(lambda qc: (qc.h(1), qc.h(0), qc.measure_all())), two)["verdict"] == "equivalent"
    # the same state is not the same circuit: no gate at all prepares what two H gates prepare
    twice = circuit(lambda qc: (qc.h(0), qc.h(0), qc.measure_all()), qubits=1)
    none = companion.compare(circuit(lambda qc: qc.measure_all(), qubits=1), twice)
    assert none == {"verdict": "different", "slip": None, "differs": ["it has no h gates, and the lesson's circuit has 2"]}
    # what differs, in words
    found = companion.compare(circuit(lambda qc: (qc.h(0), qc.cx(1, 0), qc.measure_all())), bell)
    assert found["slip"] == "control_target"
    found = companion.compare(circuit(lambda qc: (qc.h(0), qc.cx(0, 1))), bell)
    assert found["slip"] == "no_measurement" and found["differs"] == [companion.SLIPS["no_measurement"]]
    found = companion.compare(circuit(lambda qc: (qc.h(0), qc.cx(0, 1), qc.measure(0, 0)), clbits=1), bell)
    assert found["differs"] == ["it measures qubit 0, and the lesson's circuit measures qubits 0 and 1"] and found["slip"] is None
    found = companion.compare(circuit(lambda qc: (qc.h(1), qc.cx(0, 1), qc.measure_all())), bell)
    assert found["differs"] == ["it has the lesson's gates, on other qubits or in another order"]
    found = companion.compare(circuit(lambda qc: (qc.h(0), qc.h(1), qc.cx(0, 1), qc.x(1), qc.measure_all())), bell)
    assert found["differs"] == ["it has 2 h gates, and the lesson's circuit has 1",
                                "it has 1 x gate, and the lesson's circuit has none"]
    found = companion.compare(circuit(lambda qc: (qc.h(0), qc.cx(0, 1)), qubits=3), bell)
    assert found["slip"] == "qubit_count" and len(found["differs"]) == 2          # and it measures nothing
    # an angle left open is the same angle whatever it is called: the student did not choose the lesson's name
    turn = lambda angle: circuit(lambda qc: (qc.ry(angle, 0), qc.measure_all()), qubits=1)   # noqa: E731
    theta = turn(Parameter("theta"))
    assert companion.compare(turn(Parameter("theta")), theta)["verdict"] == "same"
    assert companion.compare(turn(Parameter("angle")), theta)["verdict"] == "same"
    # a fixed angle where the lesson's is open, and the other way round, in words that do not give the angle away
    assert companion.compare(turn(math.pi / 2), theta) == {"verdict": "different", "slip": None, "differs": [
        "its ry gate has a fixed angle, and the lesson's circuit leaves that angle open"]}
    assert companion.compare(theta, turn(math.pi / 2))["differs"] == [
        "its ry gate's angle is left open, and the lesson's circuit gives it a value"]
    assert companion.compare(turn(5 * math.pi / 8), turn(math.pi / 2))["differs"] == [
        "its ry gate has another angle than the lesson's circuit"]
    assert companion.compare(turn(2 * math.pi / 4), turn(math.pi / 2))["verdict"] == "same"      # an angle is its value
    assert companion.compare(turn(2 * Parameter("theta")), theta)["differs"] == [
        "its ry gate uses its open angle otherwise than the lesson's circuit does"]
    two_angles = lambda a, b: circuit(lambda qc: (qc.ry(a, 0), qc.ry(b, 1)))     # noqa: E731
    s, u = Parameter("s"), Parameter("u")
    assert companion.compare(two_angles(u, s), two_angles(s, u))["verdict"] == "same"            # by where it is used
    assert companion.compare(two_angles(s, s), two_angles(s, u))["verdict"] == "different"       # one angle is not two
    # where the lesson estimates, a measurement at the end is set aside: QWL estimates such a circuit all the same
    bare = circuit(lambda qc: qc.ry(Parameter("theta"), 0), qubits=1)
    assert companion.compare(bare, bare, estimated=True)["verdict"] == "same"
    assert companion.compare(theta, bare, estimated=True) == {"verdict": "equivalent", "differs": [], "slip": None}
    assert companion.compare(theta, bare)["verdict"] == "different"                               # a sample: it counts
    assert companion.compare(circuit(lambda qc: (qc.h(0), qc.measure_all()), qubits=1), bare, estimated=True)[
        "differs"] == ["it has 1 h gate, and the lesson's circuit has none", "it has no ry gates, and the lesson's circuit has 1"]


@ideal
def test_all_six_lessons_of_part_1_are_taken_through_the_tools(tmp_path):
    """A student who asks for each lesson's own circuit, answers each check rightly and meets each challenge with
    its solution reaches the end of the course: every step can be done with what the tools give at that step."""
    script = yaml.safe_load((PART_1 / "course.yaml").read_text())
    document = lambda name: (PART_1 / "workloads" / f"{name}.qwl.yaml").read_text()           # noqa: E731
    seen, shown, runs = report(begin=True), [], {}
    for number, lesson in enumerate(script["lessons"], 1):
        assert seen["lesson"]["id"] == lesson["id"] and seen["lesson"]["number"] == number and seen["lesson"]["of"] == 6
        for step in (s for s in lesson["steps"] if "tell" not in s):
            # a step that leans on an earlier result is given that run again, to show before its question: the
            # owner was pointed at "your table", which was a long way up the conversation
            assert ("recall" in seen) == ("recall" in step)
            if "recall" in step:
                assert [r["workload"] for r in seen["recall"]] == course.names_of(step["recall"])
                for r in seen["recall"]:
                    if r["workload"] in runs:                  # an experiment they have run: their own run of it
                        assert r["run_id"] == runs[r["workload"]] and r["whose"] == "the student's own run of it"
                    else:                                      # a circuit of the lesson's that they never ran
                        assert r["whose"] == "a run of it made for this step: the student has not run this circuit"
                    assert r["path"].endswith(f"{r['workload']}.qwl.yaml") and r["outputs"]
                assert "what this step leans on, each entry of 'recall' in turn" in seen["next"]
                assert seen["next"].index("each entry of 'recall'") < seen["next"].index(
                    "ask the question" if "check" in step else "tell the student the goal")
            if "experiment" in step:
                assert seen["kind"] == "experiment" and seen["request"] == step["request"]
                assert ("ask for a hint" in seen["next"]) == (step["wording"] == "own")
                assert step["predict"] not in json.dumps(seen) and step["outcome"] not in json.dumps(seen.get("choices", ""))
                built = report(document=document(step["experiment"]))
                assert built["verdict"] == "same" and built["predict"] == step["predict"], step["experiment"]
                ran = report(choice=step["outcome"])
                assert ran["prediction"]["right"] is True and "unusual" not in ran, (step["experiment"], ran.get("unusual"))
                assert ("beside" in ran) == ("beside" in step)
                runs[step["experiment"]] = ran["run"]["run_id"]
                shown.append((step["experiment"], "curve" if "Show the sweep as a curve" in ran["next"] else
                              "histogram" if "Show the histogram" in ran["next"] else "number"))
                seen = ran["then"]
            elif "check" in step and "choices" in step:
                assert seen["choices"] == step["choices"] and step["answer"] in seen["choices"]
                seen = report(choice=step["answer"])["then"]
            elif "check" in step:
                assert seen["passes_when"] == step["passes_when"]
                judged = report(met=True, answer="as the rule says")
                # a typed answer that is right is called right, in a sentence the engine gives; and the words that
                # lead to the next step are parts of the reply, to be said and not announced: at a first lesson
                # neither happened, and the paragraph that introduces the X gate was never said
                assert judged["open_with"] == "Yes, that is right."
                assert judged["reply"][0] == {"say_first_in_bold_on_a_line_of_its_own": "Yes, that is right."}
                assert judged["next"].startswith("Your reply is made of the parts in 'reply', in that order, with none left out.")
                told = [part["say"] for part in judged["reply"] if "say" in part]
                assert told[:len(judged["then"].get("say_first", []))] == judged["then"].get("say_first", [])
                seen = judged["then"]
            else:
                assert seen["goal"] == step["challenge"] and step["solution"] not in json.dumps(seen)
                rule = step["passes_when"]
                assert ("passes" in seen) == ("near" in rule), step["challenge"]
                assert report(hint=True)["hint"] == step["hints"][0]
                solved = report(document=document(step["solution"]))
                assert solved["passed"] is True, (step["solution"], solved.get("why_not"))
                assert ("measured" in solved) == ("near" in rule)
                seen = solved["then"]
        assert seen["lesson_done"]["id"] == lesson["id"]
        if number < 6:
            assert seen["next_lesson"]["id"] == script["lessons"][number]["id"]
            seen = report(begin=True)
    assert seen["course_done"] is True and "last lesson of the course" in seen["next"]
    x_gate = next(s for s in script["lessons"][1]["steps"] if "tell" in s and "is the gate that flips" in s["tell"])
    assert "**X** is the gate that flips a qubit" in x_gate["tell"]
    assert "That is the end of Part 1" in seen["say_first"][-1]
    assert dict(shown) == {
        "coin": "histogram", "not-a-coin": "histogram", "three-h": "histogram", "two-coins": "histogram",
        "bell": "histogram", "quarter-turn": "histogram", "dial": "curve", "average": "curve",
        "ask-x": "histogram", "two-questions": "curve", "measure-twice": "histogram", "z-then-x": "histogram",
        "one-flipped": "histogram", "ones-then-h": "histogram", "bell-x": "histogram"}
    assert agent.course_now("foundations")["course_done"] is True
    assert agent.course_now()["courses"][0]["state"] == "finished"
    with pytest.raises(agent.ToolError, match="finished this course; a lesson is taken again by naming it"):
        report(begin=True)
    assert report(begin=True, lesson="4")["lesson"]["id"] == "one-number"
    recalled = [(lesson["id"], step["recall"]) for lesson in script["lessons"] for step in lesson["steps"] if "recall" in step]
    assert recalled == [("two-qubits", "coin"), ("a-dial", "dial"), ("one-number", "dial"),
                        ("two-questions", "quarter-turn"), ("two-questions", "coin"),
                        ("two-questions", ["measure-twice", "coin"]),
                        ("really-entangled", ["bell", "pair-zeros", "pair-ones"]), ("really-entangled", "coin"),
                        ("really-entangled", ["ones-then-h", "bell-x"])]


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
      theta: {from: 0, to: pi, points: 3}
outputs:
  z: ${tasks.scan.values.z}
"""
A_DIAL = {"id": "dial", "title": "A dial", "goal": "Read a curve, and ask for an average.", "steps": [
    {"tell": "RY takes an angle."},
    {"experiment": "quarter-turn", "request": "A qubit turned halfway, with RY at pi/2.", "wording": "own",
     "hints": ["Name the gate and its angle.", "Ask for an RY gate at pi/2 on one qubit, and a measurement."],
     "predict": "What will it give?", "choices": ["always 0", "about half each"], "outcome": "about half each",
     "shows": {"outcomes": ["0", "1"], "each_at_least": 0.4}},
    {"experiment": "dial", "from": "quarter-turn", "request": "The angle left open.", "wording": "given",
     "send": "Leave the angle of the RY gate open, as a parameter.",
     "predict": "How does the share of 1s climb?", "choices": ["in equal steps", "from none to all"],
     "outcome": "from none to all", "shows": {"share_of": "1", "near": [0, 0.5, 1], "within": 0.09}},
    {"challenge": "An angle at which the qubit gives 1 in about 60% of the shots.", "from": "quarter-turn",
     "recall": "dial", "passes_when": {"share_of": "1", "near": 0.6, "within": 0.09}, "solution": "dial-sixty"},
    {"check": "880 zeros and 120 ones: what is the average?", "choices": ["0.88", "0.76"], "answer": "0.76",
     "hints": ["Each 0 scores +1 and each 1 scores -1."]},
    {"experiment": "average", "from": "dial", "beside": "dial", "request": "The Z average at the same angles.",
     "wording": "own", "predict": "What is it at the two ends?", "choices": ["1 and -1", "0 and 1"],
     "outcome": "1 and -1", "shows": {"of": "z", "near": [1, 0, -1], "within": 0.001},
     "notice": ["The exact averages sit beside the ones from your own counts."]},
    {"challenge": "The angle at which the Z average is 0.5.", "from": "average",
     "passes_when": {"of": "z", "near": 0.5, "within": 0.02}, "solution": "average-half"}]}


@pytest.fixture
def a_dial(tmp_path, monkeypatch):
    """A course of one lesson with the shapes of lessons 3 and 4: an angle, a sweep, an estimate, numbers."""
    folder = tmp_path / "courses" / "angles"
    (folder / "workloads").mkdir(parents=True)
    (folder / "course.yaml").write_text(yaml.safe_dump(
        {"companion": "2", "course": "angles", "title": "Angles", "lessons": [A_DIAL]}, sort_keys=False))
    files = {"quarter-turn": TURNED.replace("NAME", "quarter-turn").replace("ANGLE", "pi/2"),
             "dial-sixty": TURNED.replace("NAME", "dial-sixty").replace("ANGLE", "9*pi/16"),
             "dial": DIAL, "average": AVERAGE,
             "average-half": AVERAGE.replace("name: average", "name: average-half").replace(
                 "{from: 0, to: pi, points: 3}", "pi/3")}
    for name, text in files.items():
        (folder / "workloads" / f"{name}.qwl.yaml").write_text(text)
    monkeypatch.setenv("QWL_COURSES", str(tmp_path / "courses"))
    return lambda **what: agent.course_step("angles", **what)


@ideal
def test_an_angle_a_sweep_an_estimate_and_numbers_with_hints_on_the_way(tmp_path, a_dial):
    say = a_dial
    assert course.check(tmp_path / "courses" / "angles")["errors"] == []
    turn = lambda angle, measured=True: yaml.safe_dump({"qwl": "0.3", "name": "asked", "circuits": {"c": {   # noqa: E731
        "qubits": 1, "ops": [{f"ry({angle})": 0}] + (["measure_all"] if measured else [])}}}, sort_keys=False)
    opened = lambda name="theta", **more: yaml.safe_dump({"qwl": "0.3", "name": "asked", "circuits": {"c": {   # noqa: E731
        "qubits": 1, "parameters": [name], "ops": [{f"ry({name})": 0}] + (["measure_all"] if more.pop("measured", True) else [])}},
        **more}, sort_keys=False)

    # an experiment in the student's own words says that a hint can be asked for; a hint is not a try
    first = say(begin=True)
    assert first["wording"] == "own" and "they can ask for a hint" in first["next"] and "hints" not in json.dumps(first)
    one = say(hint=True)
    assert (one["hint"], one["hint_number"], one["hints_left"]) == ("Name the gate and its angle.", 1, 1)
    assert say(hint=True)["hint"].startswith("Ask for an RY gate at pi/2") and say(hint=True)["hint"] is None
    beyond = say(hint=True)
    assert beyond["hints_left"] == 0 and "no more hints" in beyond["next"] and "never the request itself" in beyond["next"]
    with pytest.raises(agent.ToolError, match="report one thing: .*or hint=true"):
        say(hint=True, choice="always 0")
    off = say(document=turn("5*pi/8"))
    assert off["differs"] == ["its ry gate has another angle than the lesson's circuit"] and off["tries"] == 1
    assert say(document=turn("pi/2"))["verdict"] == "same"
    held = say(hint=True)                                        # a prediction needs no hint
    assert held["hint"] is None and "any answer moves on" in held["next"]
    ran = say(choice="about half each")
    assert "Show the histogram" in ran["next"] and "curve" not in ran["next"]
    assert ran["open_with"] == 'Your prediction was right: "about half each".'
    assert ("Begin your reply with the sentence in 'open_with', as it is and in bold, on a line of its own, before "
            "any picture or table.") in ran["next"] and "a word of praise" in ran["next"]
    entry = json.loads((tmp_path / "records" / "angles.json").read_text())["lessons"]["dial"]["steps"]["2"]
    assert (entry["tries"], entry["hints"], entry["hints_asked_beyond"]) == (2, 2, 2)

    # the angle left open: a request that is given has no hint line, and the angle's name is the student's own
    dial = ran["then"]
    assert dial["wording"] == "given" and "ask for a hint" not in dial["next"]
    fixed = say(document=turn("pi/2"))
    assert fixed["differs"] == ["its ry gate has a fixed angle, and the lesson's circuit leaves that angle open"]
    assert say(document=opened("angle"))["verdict"] == "same"
    swept = say(choice="in equal steps")
    assert swept["open_with"] == 'Your prediction, "in equal steps", is not what happened. The run gave: "from none to all".'
    assert "not a failure" in swept["next"] and "what was right in their thinking" in swept["next"]
    assert "Show the sweep as a curve (qwl_plot with kind sweep and the run's run_id)" in swept["next"]
    assert "a column for the step from each value to the next" in swept["next"] and "histogram" not in swept["next"]
    assert len(swept["run"]["outputs"]["histograms"]) == 3 and "unusual" not in swept
    dial_run = swept["run"]["run_id"]

    # a challenge on a number says what passes, and each verdict says the number beside it
    challenge = swept["then"]
    assert challenge["passes"] == [{"what": "the share of the shots that give 1", "passes": "51% to 69%"}]
    (again,) = challenge["recall"]
    assert again["workload"] == "dial" and again["run_id"] == dial_run and again["outputs"] == swept["run"]["outputs"]
    assert ("Show the student, here and now, what this step leans on, each entry of 'recall' in turn, with a line that "
            "says which circuit it is and whose run. 'dial' (the student's own run of it): the drawing of its circuit "
            "(qwl_draw with that entry's 'path' and image png), then its result: show the sweep as a curve (qwl_plot "
            "with kind sweep and that entry's run_id)") in challenge["next"]
    assert challenge["next"].index("each entry of 'recall'") < challenge["next"].index("the circuit they start from")
    assert "with it what passes, as 'passes' gives it" in challenge["next"] and "ask for a hint" in challenge["next"]
    for withheld in ("dial-sixty", "passes_when", "within"):
        assert withheld not in json.dumps(challenge), withheld
    low = say(document=TURNED.replace("NAME", "quarter-turn").replace("ANGLE", "pi/4"))
    assert low["passed"] is False and low["measured"][0]["passes"] == "51% to 69%" and low["measured"][0]["gave"].endswith("%")
    assert low["why_not"].endswith("for the share of 1, and 51% to 69% passes") and "as 'measured' has them" in low["next"]
    assert "Then show the student the circuit their change made" in low["next"]                 # the angle changed
    assert say(hint=True)["hint"] is None                                                        # none written: its own
    assert say(document=TURNED.replace("NAME", "quarter-turn").replace("ANGLE", "9*pi/16"))["passed"] is True

    # a wrong click is followed by a smaller question in the student's words, and a check can have a hint
    wrong = say(choice="0.88")
    assert wrong["right"] is False and "do not show the same choices again at once" in wrong["next"]
    assert wrong["open_with"] == 'Not that one: "0.88" is not it.' and "Begin your reply with" in wrong["next"]
    assert say(hint=True)["hint"] == "Each 0 scores +1 and each 1 scores -1."
    asked = say(choice="0.76")["then"]

    # an experiment that estimates: the student asks for the question as well as the circuit
    assert asked["kind"] == "experiment" and "the task and the questions (observables) they asked for" in asked["next"]
    estimate = lambda names, defined: {"observables": defined, "tasks": {"scan": {   # noqa: E731
        "estimate": "c", "observables": names, "bind": {"theta": {"from": 0, "to": "pi", "points": 3}}}}}
    counts = say(document=opened(tasks={"scan": {"sample": "c", "shots": 100, "bind": {"theta": 0.1}}}))
    assert counts["differs"] == ["it counts answers (sample), and the lesson's experiment estimates"]
    assert say(document=opened(measured=False))["differs"] == [
        "it has no task yet that estimates anything, and the lesson's experiment estimates"]
    assert say(document=opened(**estimate([], {})))["differs"] == ["it asks no question yet: its estimate names no observable"]
    other = say(document=opened(**estimate(["a", "b"], {"a": {"paulis": {"X": 1}}, "b": {"paulis": {"Z": 1.0}}})))
    assert other["differs"] == ["it asks X and Z, and the lesson's experiment asks Z"] and "slip" not in other
    kept = say(document=opened("angle", **estimate(["up"], {"up": {"sparse": [["Z", [0], 1]], "num_qubits": 1}})))
    assert kept["verdict"] == "equivalent" and "What they asked for is the lesson's experiment, written another way" in kept["next"]
    exact = say(choice="1 and -1")
    assert exact["beside"]["run_id"] == dial_run and exact["beside"]["whose"] == "the student's own run of it"
    assert exact["beside"]["outputs"] == swept["run"]["outputs"] and "'beside' has the run of the earlier experiment 'dial'" in exact["next"]
    assert "Show the sweep as a curve" in exact["next"] and "step from each value" not in exact["next"]

    # a challenge that changes the task alone: a number with its window, and no new drawing
    half = exact["then"]
    assert half["passes"] == [{"what": "the output 'z'", "passes": "0.48 to 0.52"}]
    at = lambda angle: AVERAGE.replace("{from: 0, to: pi, points: 3}", angle)      # noqa: E731
    zero = say(document=at("pi/2"))
    assert zero["passed"] is False and zero["measured"] == [{"what": "the output 'z'", "gave": "0", "passes": "0.48 to 0.52"}]
    assert ("Then show the student the document their change made, as a yaml block, and the drawing of its circuit"
            in zero["next"]) and "their change is to the task" in zero["next"]
    assert "Then say the number the run gave" in zero["next"]
    done = say(document=at("pi/3"))
    assert done["passed"] is True and done["measured"][0]["gave"] == "0.5" and done["then"]["course_done"] is True

    # in another session there is no run of the student's to show beside: the earlier experiment is run afresh
    (tmp_path / "records" / "angles.json").unlink()
    say(begin=True, lesson="1")
    record_file = tmp_path / "records" / "angles.json"
    rec = json.loads(record_file.read_text())
    rec["step"] = 6
    record_file.write_text(json.dumps(rec))
    say(document=opened(measured=False, **estimate(["z"], {"z": {"paulis": {"Z": 1.0}}})))
    fresh = say(choice="0 and 1")
    assert fresh["beside"]["whose"] == "a fresh run of it, since this session has none of the student's"
    assert len(fresh["beside"]["outputs"]["histograms"]) == 3 and fresh["beside"]["run_id"] != dial_run
    # ... and a step that leans on it shows that fresh run, the same one each time the step is looked at
    rec = json.loads(record_file.read_text())
    assert rec["recalled"] == {"dial": fresh["beside"]["run_id"]}
    rec.update(step=4, lesson="dial")
    rec.pop("finished", None)
    record_file.write_text(json.dumps(rec))
    back = agent.course_now("angles")
    assert back["recall"][0]["whose"].startswith("a fresh run of it") and back["recall"][0]["run_id"] == fresh["beside"]["run_id"]
    assert agent.course_now("angles")["recall"][0]["run_id"] == fresh["beside"]["run_id"]


def test_the_server_offers_the_two_course_tools(tmp_path):
    def call(name, **arguments):
        return mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": name, "arguments": arguments}})["result"]

    tools = {t["name"]: t for t in mcp_server._listing()}
    assert tools["qwl_course"]["annotations"] == {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}
    assert tools["qwl_course_step"]["annotations"]["readOnlyHint"] is False
    assert tools["qwl_course_step"]["inputSchema"]["required"] == ["course"]
    assert "lesson" in tools["qwl_course_step"]["inputSchema"]["properties"]
    assert "never to get past a step" in " ".join(tools["qwl_course_step"]["description"].split())
    assert "do not teach ahead of it" in tools["qwl_course"]["description"]
    assert "so a step cannot be skipped" in " ".join(tools["qwl_course_step"]["description"].split())
    listed = call("qwl_course")
    assert listed["isError"] is False and listed["structuredContent"]["courses"][0]["course"] == "foundations"
    refused = call("qwl_course_step", course="foundations", choice="always 0")
    assert refused["isError"] is True and "a lesson is waiting to begin" in refused["structuredContent"]["error"]
    assert call("qwl_course_step", course="foundations", skip=True)["isError"] is True          # no such way through
    assert not (tmp_path / "records").exists()
