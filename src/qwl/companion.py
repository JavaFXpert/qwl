"""The course companion: a student's place in a course, and one step at a time.

``now`` says where a student is and what the step in hand is. ``step`` takes what happened in that step (the
circuit built from the student's request, the choice they picked, whether a typed answer met its rule), judges
it, keeps the record, and gives the next step when the one in hand is done. They are the tools ``qwl_course`` and
``qwl_course_step`` (design/course-companion.md).

Three things hold throughout:

* **Nothing ahead of the step in hand is given.** An experiment's goal is given; its circuit, its question and
  its answer are not, until the circuit the student asked for is the lesson's. A check's answer is never given.
* **The engine judges what can be judged without an opinion**: whether a circuit is the lesson's, which choice
  was right, whether a run shows what a challenge asks for. A typed answer is the agent's to judge, against the
  script's rule.
* **The place is kept in a file**, the record, on the session's machine and outside any repository, written
  at every change, so a server that restarts in the middle of a step comes back to that step. Across sessions a
  student comes back by lesson: they say which lesson they are on, and it begins.

Nothing here contacts IBM. A run is a simulation on this machine.
"""

from __future__ import annotations

import collections
import datetime
import hashlib
import json
import os
import pathlib
import zlib

from . import course
from .loader import QwlError, load

RECORD = "1"
ALLOW_CODE = False          # set by `qwl mcp --allow-course-code`: teach a course whose workloads name code
PATIENCE = 3                # after this many tries that did not get there, the agent may say more

# Differences between the circuit a student asked for and the lesson's that are taught once, then only named.
SLIPS = {
    "no_measurement": "it measures no qubit, so running it would return nothing",
    "qubit_count": "it has another number of qubits",
    "control_target": "a two-qubit gate has its control and its target the other way round",
}


class Refused(Exception):
    """What was reported does not fit the step in hand, or there is no such course. Said as it is."""


_TEACHING = (pathlib.Path(__file__).parent / "data" / "teaching.md").read_text(encoding="utf-8")
RULES = "- " + _TEACHING.split("\n- ", 1)[1].rstrip()          # the bullets, without the heading and the note
_GIVEN = False                                                  # whether this server process has given them yet


def _with_rules(out, always=False) -> dict:
    """The rules that hold for every step: with the first answer about a course that this process gives, and with
    every answer that begins a lesson or brings a student back, since a session can have lost them by then."""
    global _GIVEN
    if (always or not _GIVEN) and "next" in out and "courses" not in out:
        _GIVEN = True
        out["rules"] = RULES
        out["next"] += " The 'rules' hold for every step of a course: read them now."
    return out


# ----------------------------------------------------------------- where courses and records are
def places() -> list:
    """The folders courses are looked for in: QWL_COURSES (several, as PATH is written), or the 'courses' folder
    where the server runs and ~/.qwl/courses. Each is a course's folder or holds courses' folders."""
    given = os.environ.get("QWL_COURSES")
    if given:
        return [pathlib.Path(p).expanduser() for p in given.split(os.pathsep) if p]
    return [pathlib.Path.cwd() / "courses", pathlib.Path("~/.qwl/courses").expanduser()]


def records() -> pathlib.Path:
    """Where students' records are kept: QWL_COURSE_RECORDS, or 'course-records' under the QWL home, on the
    session's machine and outside any repository. A record changes at every step, so one kept in a repository
    leaves a change to commit after every step of a lesson."""
    from . import agent

    given = os.environ.get("QWL_COURSE_RECORDS")
    return pathlib.Path(given).expanduser() if given else agent.home() / "course-records"


def courses() -> dict:
    """Every course in reach, by name: {"folder", "title", "lessons"} for one that can be taught, or
    {"folder", "unusable": why} for one that cannot. The first found of a name is the one."""
    out = {}
    for place in places():
        folders = [place] if (place / course.SCRIPT).is_file() else sorted(
            p for p in (place.iterdir() if place.is_dir() else ()) if (p / course.SCRIPT).is_file())
        for folder in folders:
            try:
                read = course.read(folder)
            except QwlError as e:
                out.setdefault(folder.name, {"folder": str(folder), "unusable": str(e)})
                continue
            script, name = read["script"], read["script"].get("course") or folder.name
            if name in out:
                continue
            problems = course.script_problems(script, read["workloads"])
            if problems:
                out[name] = {"folder": str(folder), "unusable": "its script is not sound (" + "; ".join(
                    f"{w}: {m}" for w, m in problems[:3]) + "). 'qwl course check' on its folder says all of it"}
                continue
            code = _with_code(read)
            if code and not ALLOW_CODE:
                out[name] = {"folder": str(folder), "unusable": (
                    f"its workloads name code or a program to run ({', '.join(code)}), and teaching it runs that "
                    "code on this machine. Whoever runs the QWL server allows it, having read the code: "
                    "qwl mcp --allow-course-code")}
                continue
            out[name] = {"folder": str(folder), "title": script["title"], "read": read,
                         "lessons": [{"id": x["id"], "title": x["title"]} for x in script["lessons"]]}
    return out


def _with_code(read) -> list:
    """The workloads of a course that name code, a program, or a service at IBM (read, not run)."""
    import yaml

    from .loader import _Loader

    found = []
    for name, file in read["workloads"].items():
        try:
            doc = yaml.load(file.read_text(encoding="utf-8"), Loader=_Loader)
        except (OSError, yaml.YAMLError):
            continue
        if course._names(doc, course.CODE + course.OUTSIDE):
            found.append(name)
    return found


def _the(name) -> dict:
    found = courses()
    if name not in found:
        raise Refused(f"there is no course '{name}' here; courses are {sorted(found) or 'none'} "
                      f"(looked in {', '.join(str(p) for p in places())})")
    if "unusable" in found[name]:
        raise Refused(f"the course '{name}' cannot be taught: {found[name]['unusable']}")
    return found[name]


# ----------------------------------------------------------------- the record
def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _record_file(name) -> pathlib.Path:
    return records() / f"{name}.json"


def _script_hash(read) -> str:
    return hashlib.sha256((read["folder"] / course.SCRIPT).read_bytes()).hexdigest()[:16]


def _load_record(name):
    file = _record_file(name)
    if not file.is_file():
        return None
    try:
        rec = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Refused(f"the record {file} cannot be read; move it aside to start the course again") from None
    if rec.get("record") != RECORD or rec.get("course") != name:
        raise Refused(f"the record {file} is not a record of the course '{name}' that this QWL reads")
    return rec


def _save_record(rec):
    file = _record_file(rec["course"])
    file.parent.mkdir(parents=True, exist_ok=True)
    rec["updated"] = _now()
    tmp = file.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, file)


def _kept(rec) -> dict:
    """Where the record is, and how a student comes back in another session: by naming the lesson."""
    return {"file": str(_record_file(rec["course"])),
            "say": "The student's place is kept on this session's machine, and lasts as long as the session. In "
                   "another session they come back by saying which lesson they are on, and that lesson begins."}


def _lesson(read, lesson_id) -> dict:
    return next(x for x in read["script"]["lessons"] if x["id"] == lesson_id)


def _done(rec, lesson_id) -> dict:
    return rec["lessons"].setdefault(lesson_id, {"steps": {}})


def _entry(rec) -> dict:
    """What the record holds about the step in hand."""
    return _done(rec, rec["lesson"])["steps"].setdefault(str(rec["step"]), {"tries": 0})


# ----------------------------------------------------------------- circuits
def _one_circuit(document=None, path=None):
    """The one circuit of a document, built, with its tasks left out of account: -> QuantumCircuit. Raises
    QwlError with what QWL finds wrong with the circuit, or Refused when the document has not exactly one."""
    from . import agent
    from .cli import _missing, _module
    from .validate import analyze

    surface = load(agent._source(document, path))
    circuits = surface.get("circuits") if isinstance(surface, dict) else None
    if not isinstance(circuits, dict) or len(circuits) != 1:
        raise Refused("the document for a step has exactly one circuit; this one has "
                      f"{len(circuits) if isinstance(circuits, dict) else 'none'}")
    alone = agent.circuits_alone(surface)
    if alone is None:
        kept = {key: surface[key] for key in agent._CIRCUITS_NEED if key in surface}
        raise QwlError(analyze({**kept, "tasks": {"drawn_not_run": {"launch": ["true"]}}}).errors
                       or ["the circuit cannot be built"])
    agent._require(alone, _missing)
    return _module(alone)._circuit(next(iter(alone.circuits)))


def _plain(qc):
    """A circuit with what does not matter to its meaning taken away: the names of its registers, its barriers,
    and which objects its parameters are (each is given a number worked out from its name)."""
    from qiskit import QuantumCircuit

    if qc.parameters:
        qc = qc.assign_parameters({p: 0.1 + (zlib.crc32(p.name.encode()) % 1000) / 1000 for p in qc.parameters})
    out = QuantumCircuit(qc.num_qubits, qc.num_clbits)
    for inst in qc.data:
        if inst.operation.name != "barrier":
            out.append(inst.operation, [qc.find_bit(q).index for q in inst.qubits],
                       [qc.find_bit(c).index for c in inst.clbits])
    return out


def _operations(qc) -> list:
    return [(i.operation.name, tuple(map(str, i.operation.params)), tuple(qc.find_bit(q).index for q in i.qubits),
             tuple(qc.find_bit(c).index for c in i.clbits)) for i in qc.data]


def _measured(qc) -> list:
    return sorted({q for name, _, qubits, _ in _operations(qc) if name == "measure" for q in qubits})


def _turned(qc):
    """The circuit with every two-qubit gate's qubits the other way round."""
    from qiskit import QuantumCircuit

    out = QuantumCircuit(qc.num_qubits, qc.num_clbits)
    for inst in qc.data:
        qubits = [qc.find_bit(q).index for q in inst.qubits]
        out.append(inst.operation, qubits[::-1] if len(qubits) == 2 else qubits,
                   [qc.find_bit(c).index for c in inst.clbits])
    return out


def _qubits(found) -> str:
    return ("no qubit" if not found else f"qubit {found[0]}" if len(found) == 1
            else "qubits " + ", ".join(map(str, found[:-1])) + f" and {found[-1]}")


def compare(mine, lessons) -> dict:
    """Is the circuit a student asked for the lesson's? -> {"verdict": same | equivalent | different, "differs":
    [what differs, in words], "slip": a kind of ``SLIPS`` or None}.

    *Equivalent* is the same gates on the same qubits, written differently: in another order where the order
    does not matter, or with registers named otherwise. The same state is not enough: no gate at all prepares
    the state two H gates do."""
    a, b = _plain(mine), _plain(lessons)
    if _operations(a) == _operations(b):
        return {"verdict": "same", "differs": [], "slip": None}
    if a.num_qubits == b.num_qubits and a.num_clbits == b.num_clbits and a == b:
        return {"verdict": "equivalent", "differs": [], "slip": None}
    differs, slip = [], None
    if a.num_qubits != b.num_qubits:
        slip = "qubit_count"
        differs.append(f"it has {a.num_qubits} qubit{'s' if a.num_qubits != 1 else ''}, and the lesson's circuit has "
                       f"{b.num_qubits}")
    mine_measured, lessons_measured = _measured(a), _measured(b)
    if lessons_measured and not mine_measured:
        slip = slip or "no_measurement"
        differs.append(SLIPS["no_measurement"])
    elif mine_measured != lessons_measured and not (len(mine_measured) == a.num_qubits
                                                    and len(lessons_measured) == b.num_qubits):
        differs.append(f"it measures {_qubits(mine_measured)}, and the lesson's circuit measures "
                       f"{_qubits(lessons_measured)}")
    gates = lambda qc: collections.Counter(name for name, *_ in _operations(qc) if name != "measure")   # noqa: E731
    mine_gates, lessons_gates = gates(a), gates(b)
    if mine_gates != lessons_gates:
        for name in sorted(set(mine_gates) | set(lessons_gates)):
            have, want = mine_gates[name], lessons_gates[name]
            if have != want:
                differs.append(f"it has {have or 'no'} {name} gate{'s' if have != 1 else ''}, and the lesson's "
                               f"circuit has {want or 'none'}")
    elif a.num_qubits == b.num_qubits and mine_measured == lessons_measured:
        if a.num_clbits == b.num_clbits and _plain(_turned(a)) == b:
            slip = slip or "control_target"
            differs.append(SLIPS["control_target"])
        else:
            differs.append("it has the lesson's gates, on other qubits or in another order")
    return {"verdict": "different", "differs": differs, "slip": slip}


# ----------------------------------------------------------------- what the agent is given
def _where(read, rec) -> dict:
    lessons = read["script"]["lessons"]
    lesson = _lesson(read, rec["lesson"])
    numbered = [n for n, s in enumerate(lesson["steps"], 1) if course.kind(s) != "tell"]
    return {"course": read["script"]["course"],
            "lesson": {"id": lesson["id"], "title": lesson["title"], "goal": lesson["goal"],
                       "number": lessons.index(lesson) + 1, "of": len(lessons)},
            "step": {"number": numbered.index(rec["step"]) + 1, "of": len(numbered)}}


def _before(lesson, index) -> list:
    """The tells that lead to a step: said first, in their own words."""
    told, n = [], index - 1
    while n >= 1 and course.kind(lesson["steps"][n - 1]) == "tell":
        told.insert(0, lesson["steps"][n - 1]["tell"])
        n -= 1
    return told


def _workload(read, name) -> dict:
    file = read["workloads"][name]
    return {"workload": name, "path": str(file), "document": file.read_text(encoding="utf-8")}


_BUILD = ("Build only what they ask for, as a QWL document with that one circuit and nothing they did not ask for: "
          "no measurement they did not ask for, no gate they did not name. Do not validate it, repair it or run it. "
          "Call qwl_course_step with it as 'document'; you are told whether it is the lesson's circuit.")


def _present(read, rec, back=False) -> dict:
    """The step in hand, as the agent is given it: what to say and do now, and nothing of what comes after."""
    out = _presented(read, rec, back)
    out["next"] = out["next"][0].upper() + out["next"][1:]
    return out


def _presented(read, rec, back) -> dict:
    lesson = _lesson(read, rec["lesson"])
    step, k = lesson["steps"][rec["step"] - 1], course.kind(lesson["steps"][rec["step"] - 1])
    out = {**_where(read, rec), "kind": k}
    first = _before(lesson, rec["step"])
    if first:
        out["say_first"] = first
    opening = ("The student is coming back to this step: say in a line where they are in the lesson. Then " if back
               else "Say what is in 'say_first', in its words. Then " if first else "")
    if k == "experiment" and rec.get("phase") == "predict":
        out.update(phase="predict", **_asked(read, step))
        out["next"] = opening + _ASK_PREDICTION
    elif k == "experiment":
        out.update(phase="request", request=step["request"], wording=step["wording"])
        start = step.get("from")
        if start:
            out["starts_from"] = _workload(read, start)
        if step["wording"] == "given":
            out["send"] = step["send"]
            out["next"] = (opening + "tell the student the goal in 'request', and give them the request in 'send' to "
                           "send to you as it is written. " + _BUILD)
        elif start:
            out["next"] = (opening + "tell the student the goal in 'request' and ask them to ask you for it in their "
                           "own words. The circuit on screen is the one in 'starts_from', and their request is a "
                           "change to it: make only the change they ask for and keep everything else in it. "
                           + _BUILD)
        else:
            out["next"] = (opening + "tell the student the goal in 'request' and ask them to ask you for the circuit "
                           "in their own words. It is a new circuit, so their request has to say everything: tell "
                           "them so. " + _BUILD)
    elif k == "check" and "choices" in step:
        out.update(question=step["check"], choices=step["choices"])
        out["next"] = (opening + "ask the question as a clickable question with exactly these choices, and wait. Call "
                       "qwl_course_step with the one they pick as 'choice'. You are not told the answer: do not "
                       "say which you think it is.")
    elif k == "check":
        out.update(question=step["check"], passes_when=step["passes_when"])
        out["next"] = (opening + "ask the question, and wait for the student's own words. 'passes_when' is for you "
                       "and is not to be told to them: it says what a passing answer has to contain. Judge their "
                       "answer against it. Call qwl_course_step with met=true if it meets the rule, met=false if "
                       "not, and their words as 'answer'.")
    else:
        out.update(goal=step["challenge"])
        if "from" in step:
            out["starts_from"] = _workload(read, step["from"])
        out["next"] = (opening + "tell the student the goal in 'goal'. They work out what to ask for; do not suggest "
                       "it. " + ("The circuit on screen is the one in 'starts_from', and their request is a change "
                                 "to it: make only that change, keeping the rest of the document, its task included. "
                                 if "from" in step else "Build what they ask for as a whole QWL document. ")
                       + "Call qwl_course_step with the whole document as 'document': it is run for you, and you are "
                         "told whether the run reaches the goal.")
    return out


_ASK_PREDICTION = ("show the student the document in 'circuit' as a yaml block, and its drawing (qwl_draw with "
                   "'path' and image png). Say what is in 'reading'. Then ask 'predict' as a clickable question with "
                   "exactly these choices, and wait. Do not run the circuit, and do not say what you expect. Call "
                   "qwl_course_step with the one they pick as 'choice': the circuit is then run for you.")


def _asked(read, step) -> dict:
    return {"circuit": _workload(read, step["experiment"]), "reading": step.get("reading", []),
            "predict": step["predict"], "choices": step["choices"]}


def _advance(read, rec) -> dict:
    """The step in hand is done: move to the next one that is not a tell, or to the end of the lesson. -> what
    comes then, for the agent."""
    lesson = _lesson(read, rec["lesson"])
    _entry(rec)["done"] = _now()
    following = [n for n in range(rec["step"] + 1, len(lesson["steps"]) + 1)
                 if course.kind(lesson["steps"][n - 1]) != "tell"]
    rec.pop("phase", None)
    if following:
        rec["step"] = following[0]
        _save_record(rec)
        return _present(read, rec)
    closing = _before(lesson, len(lesson["steps"]) + 1)
    lessons = read["script"]["lessons"]
    _done(rec, lesson["id"])["done"] = _now()
    after = lessons[lessons.index(lesson) + 1:]
    rec["lesson"], rec["step"] = (after[0]["id"] if after else None), 0
    if not after:
        rec["finished"] = _now()
    _save_record(rec)
    out = {"lesson_done": {"id": lesson["id"], "title": lesson["title"], "goal": lesson["goal"],
                           "new_words": lesson.get("new_words", [])},
           "record": _kept(rec)}
    if closing:
        out["say_first"] = closing
    if after:
        out["next_lesson"] = {"id": after[0]["id"], "title": after[0]["title"]}
    else:
        out["course_done"] = True
    title = read["script"]["title"]
    out["next"] = (("Say what is in 'say_first', in its words. Then tell " if closing else "Tell ")
                   + "the student that the lesson is done and what they can now do ('goal'), in a line or two. "
                   + (f"Ask whether to go on to the next lesson; when they say yes, call qwl_course_step with "
                      f"begin=true. Tell them too that their place lasts as long as this session, and that in "
                      f"another session they come back by saying where they are: \"Continue the {title} course "
                      f"from lesson {lessons.index(after[0]) + 1}\"." if after
                      else "That was the last lesson of the course: say so. Any lesson can be taken again by asking "
                           "for it."))
    return out


# ----------------------------------------------------------------- the two operations
def now(name=None) -> dict:
    """Where a student is in a course, and the step in hand. Without a name: the courses in reach. Changes
    nothing."""
    if not name:
        listed = []
        for cname, found in sorted(courses().items()):
            row = {"course": cname, "folder": found["folder"]}
            if "unusable" in found:
                row["unusable"] = found["unusable"]
            else:
                rec = _load_record(cname)
                done = [x for x in found["lessons"] if (rec or {}).get("lessons", {}).get(x["id"], {}).get("done")]
                row.update(title=found["title"], lessons=len(found["lessons"]), lessons_done=len(done),
                           state="not begun" if rec is None else "finished" if rec.get("finished") else "in hand")
            listed.append(row)
        return {"courses": listed, "looked_in": [str(p) for p in places()],
                "next": "Call qwl_course with a course's name for where the student is in it." if listed else
                        "There is no course here. A course's folder goes in one of the places in 'looked_in'."}
    found = _the(name)
    read, rec = found["read"], _load_record(name)
    lessons = found["lessons"]
    note = _changed(read, rec) if rec is not None and not rec.get("finished") else None
    if rec is None or (not rec.get("finished") and rec["step"] == 0):
        ahead = lessons[0] if rec is None else next(x for x in lessons if x["id"] == rec["lesson"])
        lesson = _lesson(read, ahead["id"])
        return _with_rules({"course": name, "title": found["title"], "lessons": lessons,
                "waiting_to_begin": {"id": lesson["id"], "title": lesson["title"], "goal": lesson["goal"]},
                **({"record": _kept(rec)} if rec else {}), **({"note": note} if note else {}),
                "next": ("Tell the student what this course is and what its " + ("first" if rec is None else "next")
                         + " lesson is about, in a line or two, and ask whether to begin. When they say yes, call "
                           "qwl_course_step with begin=true. "
                         + ("This session has no place for them yet. If they say they are further on, from another "
                            "session, begin the lesson they name: begin=true with 'lesson', its number or its id. "
                            if rec is None else "")
                         + "You have none of the lesson yet: do not teach it from what you know.")}, always=True)
    if rec.get("finished"):
        return {"course": name, "title": found["title"], "lessons": lessons, "course_done": True,
                "record": _kept(rec), "next": "The student has finished this course. Say so."}
    out = _present(read, rec, back=True)
    out.update(title=found["title"], record=_kept(rec), asides=_lesson(read, rec["lesson"]).get("asides", []))
    if note:
        out["note"] = note
    return _with_rules(out, always=True)


def _changed(read, rec):
    """A course can change between sessions. Where its script is no longer the one the record was made with, the
    lesson in hand starts again; the lessons that are done stay done."""
    if rec.get("script") == _script_hash(read):
        return None
    lessons = [x["id"] for x in read["script"]["lessons"]]
    rec["script"] = _script_hash(read)
    if rec["lesson"] not in lessons:
        left = [x for x in lessons if not rec["lessons"].get(x, {}).get("done")]
        rec["lesson"], rec["step"] = (left[0] if left else None), 0
        if not left:
            rec["finished"] = _now()
    else:
        rec["lessons"][rec["lesson"]] = {"steps": {}}
        rec["step"] = 0
    rec.pop("phase", None)
    return "The course has changed since the student was last here, so the lesson in hand starts again. Say so."


def step(name, begin=False, document=None, choice=None, met=None, answer=None, lesson=None) -> dict:
    """Report what happened in the step in hand, and be told what follows. One of: ``begin`` (start the lesson
    that is waiting, or with ``lesson`` the lesson the student names, from its start), ``document`` (the circuit
    built from the student's request, or for a challenge the whole document to run), ``choice`` (the one they
    picked), ``met`` (whether their typed answer met the rule)."""
    found = _the(name)
    read, rec = found["read"], _load_record(name)
    given = [k for k, there in (("begin", bool(begin)), ("document", document is not None),
                                ("choice", choice is not None), ("met", met is not None)) if there]
    if len(given) != 1:
        raise Refused("report one thing: begin=true, or 'document', or 'choice', or 'met' (with 'answer')")
    if lesson is not None and not begin:
        raise Refused("'lesson' goes with begin=true: it names the lesson to begin")
    if rec is not None and not rec.get("finished") and _changed(read, rec):
        _save_record(rec)
        if not begin:
            raise Refused("the course has changed since the student was last here, so the lesson in hand starts "
                          "again: tell them, and call qwl_course_step with begin=true")
    if begin:
        return _begin(read, rec, name, lesson)
    if rec is None or rec.get("finished") or rec["step"] == 0:
        raise Refused("no step is in hand: " + ("the course is finished" if rec and rec.get("finished") else
                                                "a lesson is waiting to begin; call qwl_course_step with begin=true"))
    lesson = _lesson(read, rec["lesson"])
    current = lesson["steps"][rec["step"] - 1]
    k = course.kind(current)
    if k == "experiment" and rec.get("phase") != "predict":
        out = _requested(read, rec, current, document, given[0])
    elif k == "experiment":
        out = _predicted(read, rec, current, choice, given[0])
    elif k == "check" and "choices" in current:
        out = _chosen(read, rec, current, choice, given[0])
    elif k == "check":
        out = _judged(read, rec, current, met, answer, given[0])
    else:
        out = _attempted(read, rec, current, document, given[0])
    return _with_rules(out)


def _named(read, said) -> dict:
    """The lesson a student named: by its id, or by its number in the course."""
    lessons = read["script"]["lessons"]
    said = str(said).strip()
    for n, lesson in enumerate(lessons, 1):
        if said in (lesson["id"], str(n)):
            return lesson
    raise Refused(f"there is no lesson '{said}' in this course; its lessons are "
                  + ", ".join(f"{n} ({x['id']})" for n, x in enumerate(lessons, 1)))


def _begin(read, rec, name, named=None) -> dict:
    """Begin the lesson that is waiting; or, where the student names one, that lesson from its start, whatever
    the record says: it is how a student comes back in another session, goes back, or takes a lesson again. The
    place is an honest learner's, not a lock."""
    lessons = read["script"]["lessons"]
    if rec is None:
        rec = {"record": RECORD, "course": name, "script": _script_hash(read), "started": _now(),
               "lesson": lessons[0]["id"], "step": 0, "lessons": {}, "slips": {}}
    if named is not None:
        chosen = _named(read, named)
        for earlier in lessons[:lessons.index(chosen)]:         # taken as done, on the student's word
            entry = _done(rec, earlier["id"])
            if not entry.get("done"):
                entry.update(done=_now(), on_the_students_word=True)
        rec["lessons"][chosen["id"]] = {"steps": {}}
        rec["lesson"], rec["step"] = chosen["id"], 0
        rec.pop("finished", None)
        rec.pop("phase", None)
    if rec.get("finished"):
        raise Refused("the student has finished this course; a lesson is taken again by naming it: begin=true "
                      "with 'lesson'")
    if rec["step"] != 0:
        raise Refused("a lesson is in hand already; call qwl_course for the step. To begin another lesson, or "
                      "this one again, the student names it: begin=true with 'lesson'")
    lesson = _lesson(read, rec["lesson"])
    _done(rec, lesson["id"])["begun"] = _now()
    rec["step"] = next(n for n, s in enumerate(lesson["steps"], 1) if course.kind(s) != "tell")
    _save_record(rec)
    out = _present(read, rec)
    out.update(asides=lesson.get("asides", []), record=_kept(rec))
    out["next"] += (" The 'asides' are material you may use when a question of the student's calls for it; they are "
                    "not steps.")
    return _with_rules(out, always=True)


def _expects(what, got):
    if got != what:
        said = {"document": "the circuit you built from the student's request, as 'document'",
                "choice": "the choice the student picked, as 'choice'",
                "met": "whether the student's answer met the rule, as 'met', with their words as 'answer'"}
        raise Refused(f"the step in hand waits for {said[what]}, not '{got}'. Call qwl_course for the step.")


def _slipped(rec, kind) -> dict:
    """Note a slip, and say whether the student has met it before."""
    seen = rec["slips"].setdefault(kind, {"first": _now(), "times": 0})
    seen["times"] += 1
    return {"kind": kind, "what": SLIPS[kind], "met_before": seen["times"] > 1, "times": seen["times"]}


def _requested(read, rec, current, document, got) -> dict:
    """An experiment, waiting for the circuit: is what the student asked for the lesson's?"""
    _expects("document", got)
    entry = _entry(rec)
    entry["tries"] += 1
    try:
        mine = _one_circuit(document=document)
    except QwlError as e:
        _save_record(rec)
        return {"verdict": "not built", "errors": e.problems, "tries": entry["tries"],
                "next": "QWL cannot build this circuit, and 'errors' says why. Tell the student what it says, in "
                        "plain words, and let them ask again. Do not repair it for them."}
    found = compare(mine, _one_circuit(path=str(read["workloads"][current["experiment"]])))
    if found["verdict"] == "different":
        out = {"verdict": "different", "differs": found["differs"], "tries": entry["tries"]}
        show = ("Show the student what their request built: the circuit of the document you sent, as a yaml block, "
                "and its drawing (qwl_draw with that document and image png; it draws a circuit that cannot be run "
                "yet). ")
        if found["slip"]:
            out["slip"] = _slipped(rec, found["slip"])
        if found["slip"] and out["slip"]["met_before"]:
            out["next"] = (show + "They have met this before: say in one line what is missing ('slip'), and offer "
                           "to put it right. If they say yes, build it so and report the document again.")
        elif entry["tries"] > PATIENCE:
            out["next"] = (show + "They have tried several times. Say plainly what 'differs' says, and let them ask "
                           "once more with that in mind.")
        else:
            out["next"] = (show + "It is not the lesson's circuit yet, and 'differs' says how, for you. Do not tell "
                           "them what is missing. Ask one question that lets them find it, and wait; when they ask "
                           "again, build that and report the document.")
        _save_record(rec)
        return out
    rec["phase"] = "predict"
    _save_record(rec)
    out = {"verdict": found["verdict"], **_asked(read, current)}
    out["next"] = ("The circuit they asked for is the lesson's"
                   + (". " if found["verdict"] == "same" else
                      ", written another way: tell them theirs is right, and that the lesson writes it as shown. ")
                   + _ASK_PREDICTION[0].upper() + _ASK_PREDICTION[1:])
    return out


def _run(document=None, path=None) -> dict:
    from . import agent

    ran = agent.simulate(document=document, path=path)
    if not ran.get("ok"):
        raise QwlError([f"{e['where']}: {e['message']}" if e.get("where") else e["message"]
                        for e in ran.get("errors", [])] or [str(ran)[:300]])
    return ran


_SHOW_RUN = "Show the histogram (qwl_plot with kind histogram and the run's run_id) with its table of counts. "
# A circuit a student has just made is shown to them, as its document and its drawing, before anything is said of it.
_SHOW_BUILT = ("First show the student the circuit their change made: the document you sent, as a yaml block, and its "
               "drawing (qwl_draw with that document and image png). ")


def _predicted(read, rec, current, choice, got) -> dict:
    """An experiment, with its circuit shown: the student has predicted, so the circuit is run."""
    _expects("choice", got)
    if choice not in current["choices"]:
        raise Refused(f"'choice' is one of {current['choices']}, as the student picked it")
    ran = _run(path=str(read["workloads"][current["experiment"]]))
    right = choice == current["outcome"]
    unusual = course.holds(current["shows"], ran["outputs"])
    entry = _entry(rec)
    entry.update(prediction=choice, right=right, run_id=ran["run_id"])
    out = {"prediction": {"picked": choice, "outcome": current["outcome"], "right": right},
           "run": {"run_id": ran["run_id"], "outputs": ran["outputs"], "simulator": ran["simulator"]},
           "notice": current.get("notice", [])}
    if unusual:
        out["unusual"] = unusual
    then = _advance(read, rec)
    out["then"] = then
    out["next"] = (_SHOW_RUN
                   + ("This run came out unusually ('unusual'): say so, and that another run would differ. " if unusual
                      else "Their prediction was what happened: say so. " if right
                      else "Their prediction was not what happened. That is what a prediction is for: say what they "
                           "got right in it, and let the run be the answer. ")
                   + "Say what is in 'notice', in its words. Then go on with 'then'.")
    return out


def _chosen(read, rec, current, choice, got) -> dict:
    """A check with choices: the engine knows the answer."""
    _expects("choice", got)
    if choice not in current["choices"]:
        raise Refused(f"'choice' is one of {current['choices']}, as the student picked it")
    entry = _entry(rec)
    entry["tries"] += 1
    if choice != current["answer"]:
        _save_record(rec)
        return {"right": False, "tries": entry["tries"],
                "next": "That is not it. Do not give the answer. Point them back to what the lesson showed that "
                        "settles it, and ask the question again."}
    out = {"right": True, "tries": entry["tries"]}
    out["then"] = _advance(read, rec)
    out["next"] = "That is right: say so, in a line, with why. Then go on with 'then'."
    return out


def _judged(read, rec, current, met, answer, got) -> dict:
    """A check with a typed answer: the agent has judged it against the rule."""
    _expects("met", got)
    entry = _entry(rec)
    entry["tries"] += 1
    if answer:
        entry.setdefault("answers", []).append(str(answer)[:500])
    if not met:
        _save_record(rec)
        if entry["tries"] >= PATIENCE:
            return {"met": False, "tries": entry["tries"],
                    "next": "They have tried several times. Explain the answer plainly now, with the run that shows "
                            "it, and ask them to say it back in their own words. When they have, report met=true."}
        return {"met": False, "tries": entry["tries"],
                "next": "Say what is right in their answer. Then ask one smaller question that leads toward what is "
                        "missing, and wait. Do not give the answer. Judge their next answer as before."}
    if entry["tries"] > PATIENCE:
        entry["explained"] = True
    out = {"met": True, "tries": entry["tries"]}
    out["then"] = _advance(read, rec)
    out["next"] = "Say that they have it, and put their answer together in a sentence. Then go on with 'then'."
    return out


def _attempted(read, rec, current, document, got) -> dict:
    """A challenge: the student's circuit is run, and the run is judged."""
    _expects("document", got)
    entry = _entry(rec)
    entry["tries"] += 1
    try:
        ran = _run(document=document)
    except QwlError as e:
        out = {"ran": False, "errors": e.problems, "tries": entry["tries"]}
        try:
            mine = _one_circuit(document=document)
            if not _measured(_plain(mine)):
                out["slip"] = _slipped(rec, "no_measurement")
        except (QwlError, Refused):
            pass
        _save_record(rec)
        out["next"] = ("First show the student the circuit their change made: the document you sent, as a yaml "
                       "block, and its drawing (qwl_draw with that document and image png; it draws a circuit that "
                       "cannot be run yet). QWL cannot run this, and 'errors' says why. Tell the student what it "
                       "says, in plain words, and let them ask again."
                       + (" They have met this before: one line is enough."
                          if out.get("slip", {}).get("met_before") else ""))
        return out
    why = course.holds(current["passes_when"], ran["outputs"])
    out = {"passed": why is None, "tries": entry["tries"],
           "run": {"run_id": ran["run_id"], "outputs": ran["outputs"], "simulator": ran["simulator"]}}
    entry["run_id"] = ran["run_id"]
    if why:
        _save_record(rec)
        out["why_not"] = why
        out["next"] = (_SHOW_BUILT + "Then s" + _SHOW_RUN[1:] + "It does not reach the goal, and 'why_not' says "
                       "how. Say what the run shows, and let them try again. "
                       + ("They have tried several times: give one hint, a smaller step and not the answer."
                          if entry["tries"] >= PATIENCE else "Do not say what to change."))
        return out
    out["then"] = _advance(read, rec)
    out["next"] = (_SHOW_BUILT + "Then s" + _SHOW_RUN[1:] + "It reaches the goal: say so, and why their change did "
                   "it. Then go on with 'then'.")
    return out
