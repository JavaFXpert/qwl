"""The course companion: a scripted student takes Part 1's lessons through the two tools, with no model involved.

Nothing here contacts IBM Quantum. Circuits run on the ideal simulator.
"""

import importlib.util
import json
import pathlib
import shutil

import pytest
import yaml

from qwl import agent, companion, mcp_server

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
    """A lesson's workload with its circuit's operations replaced: a change to the circuit on screen."""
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
    assert [(c["course"], c["state"], c["lessons"]) for c in listed] == [("foundations", "not begun", 2)]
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
    assert second["starts_from"]["workload"] == "coin" and "a change to it" in second["next"]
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
    assert partly == {"met": False, "tries": 1, "next": partly["next"]} and "Do not give the answer" in partly["next"]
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
    # a circuit the student has just made is drawn for them before its run is shown: at a first lesson with the real
    # thing, a failed try showed the histogram and the document, and no drawing
    assert same["next"].startswith("First show the student the circuit their change made")
    assert same["next"].index("qwl_draw with that document and image png") < same["next"].index("histogram")
    unmeasured = report(document=changed("bell", H, {"cx": [0, 1]}, {"x": 1}))
    assert unmeasured["ran"] is False and "has no measurements" in unmeasured["errors"][0]
    assert unmeasured["slip"]["met_before"] is True and "one line is enough" in unmeasured["next"]
    assert "qwl_draw with that document and image png; it draws a circuit that cannot be run yet" in unmeasured["next"]
    always_01 = report(document=changed("bell", {"x": 0}, M))
    assert always_01["passed"] is False and "10 did not appear" in always_01["why_not"]       # disagreeing, not random
    assert "give one hint" in always_01["next"]                                             # the third try that ran
    solved = report(document=changed("bell", H, {"cx": [0, 1]}, {"x": 1}, M))
    assert solved["passed"] is True and set(solved["run"]["outputs"]["histogram"]) == {"01", "10"}
    assert solved["next"].index("its drawing (qwl_draw") < solved["next"].index("histogram")

    # the end of the course
    ended = solved["then"]
    assert ended["lesson_done"]["id"] == "two-qubits" and ended["course_done"] is True and "next_lesson" not in ended
    assert "glued together" in ended["say_first"][0] and "last lesson of the course" in ended["next"]
    assert agent.course_now("foundations")["course_done"] is True
    assert agent.course_now()["courses"][0]["state"] == "finished"
    with pytest.raises(agent.ToolError, match="finished this course; a lesson is taken again by naming it"):
        report(begin=True)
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
    assert back["next"].startswith("The student is coming back to this step") and back["choices"][0] == "always 0"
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
    assert companion.RULES.count("\n- ") == 11 and "# Teaching" not in companion.RULES
    for said in ("do not teach ahead of the step in hand", "Build only what the student asked for",
                 "one question at a time", "A prediction has no wrong answer", "never the answer",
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
    # a parameter is the same parameter by its name, whichever object it is
    turn = lambda name: circuit(lambda qc: (qc.ry(Parameter(name), 0), qc.measure_all()), qubits=1)   # noqa: E731
    assert companion.compare(turn("theta"), turn("theta"))["verdict"] == "same"
    assert companion.compare(turn("phi"), turn("theta"))["verdict"] == "different"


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
