"""The course companion: a student's place in a course, and one step at a time.

``now`` says where a student is and what the step in hand is. ``step`` takes what happened in that step (the
circuit built from the student's request, the choice they picked, whether a typed answer met its rule), judges
it, keeps the record, and gives the next step when the one in hand is done. They are the tools ``qwl_course`` and
``qwl_course_step`` (design/course-companion.md).

Three things hold throughout:

* **Nothing ahead of the step in hand is given.** An experiment's goal is given; its circuit, its question and
  its answer are not, until the circuit the student asked for is the lesson's. A check's answer is never given.
* **The engine judges what can be judged without an opinion**: whether a circuit is the lesson's (and, where the
  lesson estimates, whether the questions asked are the lesson's), which choice was right, whether a run shows
  what a challenge asks for. A typed answer is the agent's to judge, against the script's rule.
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
    return _reported(document, path)[0]


def _reported(document=None, path=None) -> tuple:
    """-> (the one circuit of a document, built, with its tasks left out of account; the document as written)."""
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
    return _module(alone)._circuit(next(iter(alone.circuits))), surface


def _open(param) -> list:
    """The parameters an angle leaves open, by name: none for an angle that has a value."""
    return sorted(getattr(param, "parameters", ()), key=lambda q: q.name)


def _plain(qc):
    """A circuit with what does not matter to its meaning taken away: the names of its registers, its barriers,
    and what its parameters are called (each is given a number by where it is first used, so an angle left open
    is the same angle whatever the student called it)."""
    from qiskit import QuantumCircuit

    if qc.parameters:
        order = []
        for inst in qc.data:
            order += [q for param in inst.operation.params for q in _open(param) if q not in order]
        order += [q for q in sorted(qc.parameters, key=lambda q: q.name) if q not in order]
        qc = qc.assign_parameters({q: 0.12345 + 0.6180339887 * k for k, q in enumerate(order)})
    out = QuantumCircuit(qc.num_qubits, qc.num_clbits)
    for inst in qc.data:
        if inst.operation.name != "barrier":
            out.append(inst.operation, [qc.find_bit(q).index for q in inst.qubits],
                       [qc.find_bit(c).index for c in inst.clbits])
    return out


def _angle(param) -> str:
    try:
        return f"{float(param):.9g}"            # an angle is its value, however it was written
    except (TypeError, ValueError):
        return str(param)


def _operations(qc) -> list:
    return [(i.operation.name, tuple(map(_angle, i.operation.params)), tuple(qc.find_bit(q).index for q in i.qubits),
             tuple(qc.find_bit(c).index for c in i.clbits)) for i in qc.data]


def _angles(mine, lessons, a, b):
    """Where two circuits have the same gates on the same qubits in the same order and differ in an angle: what
    differs, in words that do not give the lesson's angle away. None where that is not the difference."""
    shape = lambda qc: [(name, qubits, clbits) for name, _, qubits, clbits in _operations(qc)]      # noqa: E731
    if shape(a) != shape(b):
        return None
    gates = lambda qc: [i for i in qc.data if i.operation.name != "barrier"]                       # noqa: E731
    for (name, plain_mine, *_), (_, plain_lessons, *_), one, other in zip(_operations(a), _operations(b),
                                                                         gates(mine), gates(lessons)):
        if plain_mine == plain_lessons:
            continue
        left = [bool(_open(x)) for x in one.operation.params]
        right = [bool(_open(x)) for x in other.operation.params]
        if left != right:
            return (f"its {name} gate has a fixed angle, and the lesson's circuit leaves that angle open"
                    if any(right) and not any(left) else
                    f"its {name} gate's angle is left open, and the lesson's circuit gives it a value")
        return (f"its {name} gate uses its open angle otherwise than the lesson's circuit does" if any(left)
                else f"its {name} gate has another angle than the lesson's circuit")
    return None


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


def compare(mine, lessons, estimated=False) -> dict:
    """Is the circuit a student asked for the lesson's? -> {"verdict": same | equivalent | different, "differs":
    [what differs, in words], "slip": a kind of ``SLIPS`` or None}.

    *Equivalent* is the same gates on the same qubits, written differently: in another order where the order
    does not matter, or with registers named otherwise. The same state is not enough: no gate at all prepares
    the state two H gates do.

    ``estimated``: the lesson's task estimates. A measurement at the end of either circuit is then set aside,
    since an estimate of a circuit that still has one gives the same values; a circuit that differs only in
    that is equivalent."""
    kept = False
    if estimated:
        bare, lessons = mine.remove_final_measurements(inplace=False), lessons.remove_final_measurements(inplace=False)
        kept, mine = len(bare.data) != len(mine.data), bare
    a, b = _plain(mine), _plain(lessons)
    if _operations(a) == _operations(b):
        return {"verdict": "equivalent" if kept else "same", "differs": [], "slip": None}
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
        angle = _angles(mine, lessons, a, b)
        if angle:
            differs.append(angle)
        elif a.num_clbits == b.num_clbits and _plain(_turned(a)) == b:
            slip = slip or "control_target"
            differs.append(SLIPS["control_target"])
        else:
            differs.append("it has the lesson's gates, on other qubits or in another order")
    return {"verdict": "different", "differs": differs, "slip": slip}


# ----------------------------------------------------------------- the questions a task asks
def _verb(surface) -> str | None:
    """What a document's tasks do with its circuit: 'estimate', 'sample', or None where it has neither."""
    tasks = surface.get("tasks") if isinstance(surface, dict) else None
    verbs = {verb for task in (tasks.values() if isinstance(tasks, dict) else ()) if isinstance(task, dict)
             for verb in ("estimate", "sample") if verb in task}
    return "estimate" if "estimate" in verbs else "sample" if verbs else None


def _question(spec):
    """An observable as what it is, whatever it is called: its Pauli terms, summed and in order. One written as
    a file or built by Python is itself."""
    from qiskit.quantum_info import SparsePauliOp

    try:
        if isinstance(spec, dict) and isinstance(spec.get("paulis"), dict):
            op = SparsePauliOp.from_list([(str(k), complex(v)) for k, v in spec["paulis"].items()])
        elif isinstance(spec, dict) and "sparse" in spec:
            op = SparsePauliOp.from_sparse_list([(str(a), list(b), complex(c)) for a, b, c in spec["sparse"]],
                                                num_qubits=int(spec["num_qubits"]))
        else:
            return json.dumps(spec, sort_keys=True, default=str)
        op = op.simplify()
        return tuple(sorted((label, round(c.real, 9), round(c.imag, 9)) for label, c in op.to_list()))
    except Exception:                               # not an observable QWL would build: it is told apart as written
        return json.dumps(spec, sort_keys=True, default=str)


def _called(question) -> str:
    """A question in a word: 'Z', 'ZZ', or what it is where it is more than one Pauli with weight 1."""
    if isinstance(question, tuple) and len(question) == 1 and question[0][1:] == (1.0, 0.0):
        return question[0][0]
    return "a sum of Pauli terms" if isinstance(question, tuple) else "an observable of its own"


def _questions(surface) -> list:
    """The questions a document's estimate asks: what each observable it names is, in the order asked."""
    tasks = surface.get("tasks") if isinstance(surface, dict) else None
    defined = surface.get("observables") if isinstance(surface, dict) else None
    out = []
    for task in (tasks.values() if isinstance(tasks, dict) else ()):
        names = task.get("observables") if isinstance(task, dict) and "estimate" in task else None
        for name in names if isinstance(names, list) else ():
            if isinstance(defined, dict) and name in defined:
                out.append(_question(defined[name]))
    return out


def _listed(names) -> str:
    names = sorted(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _asks_otherwise(mine, lessons):
    """Where the lesson's experiment estimates: how what the student's document asks differs from it, in words,
    or None where it asks the lesson's questions."""
    if _verb(mine) != "estimate":
        return ("it counts answers (sample), and the lesson's experiment estimates" if _verb(mine) == "sample"
                else "it has no task yet that estimates anything, and the lesson's experiment estimates")
    asked, wanted = _questions(mine), _questions(lessons)
    if not asked:
        return "it asks no question yet: its estimate names no observable"
    if set(asked) != set(wanted):
        return (f"it asks {_listed({_called(q) for q in asked})}, and the lesson's experiment asks "
                f"{_listed({_called(q) for q in wanted})}")
    return None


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
# An experiment whose task estimates: what the student asks for is the circuit and the question put to it.
_BUILD_ASKED = ("Build only what they ask for, as a whole QWL document: the circuit, and the task and the questions "
                "(observables) they asked for, and nothing they did not ask for. Do not validate it, repair it or "
                "run it. Call qwl_course_step with it as 'document'; you are told whether it is the lesson's "
                "experiment: its circuit, and the questions it asks.")
# A step that starts from a circuit shows it again: the student last saw it some way up the conversation, or in
# an earlier lesson, and "the circuit on screen" was not on their screen.
_SHOW_START = ("show the student the circuit they start from, the one in 'starts_from', here and now: its drawing "
               "(qwl_draw with its 'path' and image png) and, under the drawing, its document as a yaml block, with "
               "a line that says which circuit it is. The drawing is not to be left out: a document alone is hard "
               "to picture, and they may last have seen this circuit some way up the conversation, or in an earlier "
               "lesson. Then ")
_HINT = (" If they do not know how to ask, they can ask for a hint: tell them so. When they do, call "
         "qwl_course_step with hint=true.")


def _estimates(read, name) -> bool:
    """Whether a lesson's workload estimates: the student then asks for the question as well as the circuit."""
    from . import agent

    return _verb(load(agent._source(None, str(read["workloads"][name])))) == "estimate"


def _windows(rule) -> list:
    """What passes a challenge whose rule is about a number, for the student to be told: each with what the
    number is. A rule about counts is not told, and neither is a sweep's."""
    out = []
    for one in rule if isinstance(rule, list) else [rule]:
        if "near" in one and not isinstance(one["near"], list):
            what = (f"the share of the shots that give {one['share_of']}" if "share_of" in one
                    else f"the output '{one['of']}'" if "of" in one else "the number the run gives")
            out.append({"what": what, "passes": course.window(one)})
    return out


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
        build = _BUILD_ASKED if _estimates(read, step["experiment"]) else _BUILD
        opening += _recalled(read, rec, step, out)
        if start:
            out["starts_from"] = _workload(read, start)
        if step["wording"] == "given":
            out["send"] = step["send"]
            out["next"] = (opening + (_SHOW_START if start else "")
                           + "tell the student the goal in 'request', and give them the request in 'send' to "
                           "send to you as it is written. "
                           + ("It is a change to the circuit you have just shown: make only that change and keep "
                              "everything else in it. " if start else "") + build)
        elif start:
            out["next"] = (opening + _SHOW_START
                           + "tell the student the goal in 'request' and ask them to ask you for it in their "
                           "own words. Their request is a change to the circuit you have just shown: make only the "
                           "change they ask for and keep everything else in it. "
                           + build + _HINT)
        else:
            out["next"] = (opening + "tell the student the goal in 'request' and ask them to ask you for the circuit "
                           "in their own words. It is a new circuit, so their request has to say everything: tell "
                           "them so. " + build + _HINT)
    elif k == "check" and "choices" in step:
        out.update(question=step["check"], choices=step["choices"])
        opening += _recalled(read, rec, step, out)
        out["next"] = (opening + "ask the question as a clickable question with exactly these choices, and wait. Call "
                       "qwl_course_step with the one they pick as 'choice'. You are not told the answer: do not "
                       "say which you think it is.")
    elif k == "check":
        out.update(question=step["check"], passes_when=step["passes_when"])
        opening += _recalled(read, rec, step, out)
        out["next"] = (opening + "ask the question, and wait for the student's own words. 'passes_when' is for you "
                       "and is not to be told to them: it says what a passing answer has to contain. Judge their "
                       "answer against it. Call qwl_course_step with met=true if it meets the rule, met=false if "
                       "not, and their words as 'answer'.")
    else:
        out.update(goal=step["challenge"])
        opening += _recalled(read, rec, step, out)
        if "from" in step:
            out["starts_from"] = _workload(read, step["from"])
        passes = _windows(step["passes_when"])
        if passes:
            out["passes"] = passes
        out["next"] = (opening + (_SHOW_START if "from" in step else "") + "tell the student the goal in 'goal'"
                       + (", and with it what passes, as 'passes' gives it, so that a result is plainly inside it or "
                          "not. " if passes else ". ")
                       + "They work out what to ask for; do not suggest it. "
                       + ("Their request is a change to the document you have just shown: make only that change, "
                          "keeping the rest of the document, its task included. "
                          if "from" in step else "Build what they ask for as a whole QWL document. ")
                       + "Call qwl_course_step with the whole document as 'document': it is run for you, and you are "
                         "told whether the run reaches the goal." + _HINT.replace("how to ask", "where to start"))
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


# ----------------------------------------------------------------- the parts of a reply, in order
# An instruction in prose gets summed up. At a first lesson with the real thing a typed answer was not called
# right, and the paragraph that introduces the X gate was announced ("next comes a short lesson on the X gate")
# and never said. So each answer also carries its reply as a list of parts, in order, with the lesson's own
# words in it: 'next' says how to do each part, and 'reply' is what may not be left out.
_ORDER = ("Your reply is made of the parts in 'reply', in that order, with none left out. A part with 'say' is said "
          "to the student in its own words, all of it: never announced ('next comes...'), summed up or skipped. "
          "Write nothing to the student before those parts. How to do each part: ")


def _step_parts(shown) -> list:
    """The parts of presenting a step (or the end of a lesson), in the order they are given to the student."""
    parts = [{"say": text} for text in shown.get("say_first", [])]
    if "lesson_done" in shown:
        return parts + [{"tell": "that the lesson is done and what they can now do, and what 'next' says of going on"}]
    for entry in shown.get("recall", []):
        parts.append({"show": f"the circuit '{entry['workload']}' and its run, from 'recall': its drawing, then its "
                              "result"})
    if "starts_from" in shown:
        parts.append({"show": f"the circuit '{shown['starts_from']['workload']}' that the step starts from: its "
                              "drawing, then its document"})
    k = shown.get("kind")
    if k == "experiment" and shown.get("phase") == "predict":
        parts.append({"show": "the circuit in 'circuit': its document and its drawing"})
        parts += [{"say": text} for text in shown.get("reading", [])]
        parts.append({"ask_as_a_clickable_question": shown["predict"], "choices": shown["choices"]})
    elif k == "experiment":
        parts.append({"say": shown["request"], "as": "the goal"})
        parts.append({"say": shown["send"], "as": "the request for them to send, exactly as written"}
                     if shown.get("wording") == "given" else
                     {"ask": "them to ask you for it in their own words, and say that they can ask for a hint"})
    elif k == "check" and "choices" in shown:
        parts.append({"ask_as_a_clickable_question": shown["question"], "choices": shown["choices"]})
    elif k == "check":
        parts.append({"ask": shown["question"], "then": "wait for their own words"})
    elif k == "challenge":
        parts.append({"say": shown["goal"], "as": "the challenge"})
        if "passes" in shown:
            parts.append({"say": "what passes, as 'passes' gives it"})
        parts.append({"ask": "what change to make, and say that they can ask for a hint"})
    return parts


def _ordered(out) -> dict:
    """Give an answer its reply as parts in order: the verdict, this step's result and what the lesson says of
    it, then the step that follows. An answer with nothing of the kind is left as it is."""
    parts = []
    if "open_with" in out:
        parts.append({"say_first_in_bold_on_a_line_of_its_own": out["open_with"]})
    if "hint" in out and out["hint"]:
        parts.append({"say": out["hint"], "as": "the hint"})
    if "run" in out:
        parts.append({"show": "this step's run, as 'next' says" + (", with the earlier run in 'beside'"
                                                                    if "beside" in out else "")})
    if "measured" in out:
        parts.append({"say": "each number the run gave beside what passes, as 'measured' has them"})
    parts += [{"say": text} for text in out.get("notice", [])]
    following = out.get("then") or (out if "kind" in out or "lesson_done" in out else None)
    if following:
        parts += _step_parts(following)
    if parts and "next" in out:
        out["reply"] = parts
        out["next"] = _ORDER + out["next"]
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
    return _with_rules(_ordered(out), always=True)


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


def step(name, begin=False, document=None, choice=None, met=None, answer=None, lesson=None, hint=False) -> dict:
    """Report what happened in the step in hand, and be told what follows. One of: ``begin`` (start the lesson
    that is waiting, or with ``lesson`` the lesson the student names, from its start), ``document`` (the circuit
    built from the student's request, or for a challenge the whole document to run), ``choice`` (the one they
    picked), ``met`` (whether their typed answer met the rule), ``hint`` (the student asked for one)."""
    found = _the(name)
    read, rec = found["read"], _load_record(name)
    given = [k for k, there in (("begin", bool(begin)), ("document", document is not None),
                                ("choice", choice is not None), ("met", met is not None), ("hint", bool(hint)))
             if there]
    if len(given) != 1:
        raise Refused("report one thing: begin=true, or 'document', or 'choice', or 'met' (with 'answer'), or "
                      "hint=true")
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
    if hint:
        return _with_rules(_ordered(_hinted(rec, current, k)))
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
    return _with_rules(_ordered(out))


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
    return _with_rules(_ordered(out), always=True)


def _hinted(rec, current, k) -> dict:
    """The student asked for a hint: the next of the step's own, or leave to give a smaller step. Asking is not
    a try, and the record keeps how many were taken."""
    if k == "experiment" and rec.get("phase") == "predict":
        return {"hint": None, "next": "A prediction needs no hint: any answer moves on, and the run is the answer. "
                                      "Say so, and ask the question again."}
    entry = _entry(rec)
    written, taken = current.get("hints", []), entry.get("hints", 0)
    if taken < len(written):
        entry["hints"] = taken + 1
        _save_record(rec)
        return {"hint": written[taken], "hint_number": taken + 1, "hints_left": len(written) - taken - 1,
                "next": "Give the student the hint in 'hint', in its words, and wait for them to "
                        + ("answer" if k == "check" else "ask") + " again. Add nothing that goes further than it."}
    entry["hints_asked_beyond"] = entry.get("hints_asked_beyond", 0) + 1
    _save_record(rec)
    return {"hint": None, "hints_left": 0,
            "next": ("The lesson has no " + ("more hints" if written else "hints") + " for this step. Give one "
                     "smaller step of your own toward it, as a question where you can, and wait. "
                     + {"experiment": "It is never the request itself.",
                        "check": "It is never the answer.",
                        "challenge": "It is never the change to make."}[k])}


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
        mine, written = _reported(document=document)
    except QwlError as e:
        _save_record(rec)
        return {"verdict": "not built", "errors": e.problems, "tries": entry["tries"],
                "next": "QWL cannot build this circuit, and 'errors' says why. Tell the student what it says, in "
                        "plain words, and let them ask again. Do not repair it for them."}
    lessons, lessons_written = _reported(path=str(read["workloads"][current["experiment"]]))
    estimated = _verb(lessons_written) == "estimate"
    found = compare(mine, lessons, estimated=estimated)
    asks = _asks_otherwise(written, lessons_written) if estimated else None
    if asks:                                    # the circuit may be right; what is asked of it is not yet
        found = {"verdict": "different", "differs": found["differs"] + [asks], "slip": found["slip"]}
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
    out["next"] = (("What they asked for is the lesson's experiment" if estimated
                    else "The circuit they asked for is the lesson's")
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


# Whatever of the student's is judged, the reply opens with the verdict: at a first lesson with the real thing a
# right prediction was followed by its curve and its table, and never called right.
_OPEN = ("Begin your reply with the sentence in 'open_with', as it is and in bold, on a line of its own, before any "
         "picture or table. ")
_SHOW_RUN = "Show the histogram (qwl_plot with kind histogram and the run's run_id) with its table of counts. "


def _show(outputs, run="the run's") -> str:
    """How to show a run, by what it gave: counts as a histogram, a sweep as a curve, a number as itself.
    ``run`` says whose run_id the pictures are drawn from."""
    swept = [v for v in outputs.values() if isinstance(v, list) and v]
    said = []
    if any(course._is_counts(v) for v in outputs.values()):
        said.append(_SHOW_RUN.replace("the run's", run))
    if swept:
        said.append(f"Show the sweep as a curve (qwl_plot with kind sweep and {run} run_id), with a table under "
                    "it that has a row for each value swept"
                    + (" and a column for the step from each value to the next. "
                       if any(course._is_sweep(v, course._is_counts) for v in swept) else ". "))
    if any(course._is_number(v) for v in outputs.values()):
        said.append("Say the number the run gave ('outputs'), rounded as a person would say it"
                    + (", in a small table. " if sum(course._is_number(v) for v in outputs.values()) > 1 else ". "))
    return "".join(said) or _SHOW_RUN.replace("the run's", run)


def _earlier(read, rec, name) -> dict:
    """The run of an earlier experiment, to show beside a new one or again with a step that leans on it: the
    student's own, from the record, or where this session has none of theirs (they came back by naming the
    lesson) a fresh run of that workload, which the record then keeps so that it is the one shown each time."""
    from . import agent

    def kept(run_id):
        try:
            return json.loads((pathlib.Path(agent._locate(run_id)[1]) / "outputs.json").read_text())
        except (agent.ToolError, OSError, ValueError):
            return None                         # the run is gone from this machine: run it again

    for lesson in read["script"]["lessons"]:
        for n, one in enumerate(lesson["steps"], 1):
            run_id = (rec["lessons"].get(lesson["id"], {}).get("steps", {}).get(str(n), {}).get("run_id")
                      if course.kind(one) == "experiment" and one["experiment"] == name else None)
            outputs = kept(run_id) if run_id else None
            if outputs is not None:
                return {"experiment": name, "run_id": run_id, "outputs": outputs,
                        "whose": "the student's own run of it"}
    taken = any(course.kind(one) == "experiment" and one["experiment"] == name
                for lesson in read["script"]["lessons"] for one in lesson["steps"])
    fresh = ("a fresh run of it, since this session has none of the student's" if taken
             else "a run of it made for this step: the student has not run this circuit")
    run_id = rec.get("recalled", {}).get(name)
    outputs = kept(run_id) if run_id else None
    if outputs is None:
        ran = _run(path=str(read["workloads"][name]))
        run_id, outputs = ran["run_id"], ran["outputs"]
        rec.setdefault("recalled", {})[name] = run_id
        _save_record(rec)
    return {"experiment": name, "run_id": run_id, "outputs": outputs, "whose": fresh}


def _recalled(read, rec, step, out) -> str:
    """A step that leans on earlier circuits and results shows them, there and then: the instruction for it,
    with each of them in ``out['recall']``. '' for a step that recalls nothing."""
    names = course.names_of(step.get("recall"))
    if not names:
        return ""
    out["recall"], each = [], []
    for name in names:
        found = {"workload": name, "path": str(read["workloads"][name]), **_earlier(read, rec, name)}
        found.pop("experiment", None)
        out["recall"].append(found)
        result = _show(found["outputs"], run="that entry's")
        drawn = ("its circuit is the one in 'starts_from', which you show next; here, "
                 if name == step.get("from") else
                 "the drawing of its circuit (qwl_draw with that entry's 'path' and image png), then ")
        each.append(f"'{name}' ({found['whose']}): {drawn}its result: {result[0].lower()}{result[1:]}")
    return ("show the student, here and now, what this step leans on, each entry of 'recall' in turn, with a line "
            "that says which circuit it is and whose run. " + " ".join(each)
            + "None of it is to be left out: they would have to scroll a long way to find it, or have never seen "
              "it. Then ")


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
    if "beside" in current:
        out["beside"] = _earlier(read, rec, current["beside"])
    if not unusual:
        out["open_with"] = (f"Your prediction was right: \"{choice}\"." if right else
                            f"Your prediction, \"{choice}\", is not what happened. The run gave: "
                            f"\"{current['outcome']}\".")
    then = _advance(read, rec)
    out["then"] = then
    out["next"] = (("" if unusual else _OPEN) + _show(ran["outputs"])
                   + (f"'beside' has the run of the earlier experiment '{current['beside']}', "
                      f"{out['beside']['whose']}: say whose it is, and show the two together, as 'notice' speaks of "
                      "them (numbers you work out from it can be drawn beside a curve, as 'series' of qwl_plot). "
                      if "beside" in current else "")
                   + ("This run came out unusually ('unusual'): say so, and that another run would differ. " if unusual
                      else "Their prediction was right, and they have been told so first: you may add a word of "
                           "praise, and nothing that plays it down. " if right
                      else "Their prediction was not what happened, and they have been told so first, plainly. That "
                           "is what a prediction is for, not a failure: once the run is shown, say what was right "
                           "in their thinking, and let the run be the answer. ")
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
        return {"right": False, "tries": entry["tries"], "open_with": f"Not that one: \"{choice}\" is not it.",
                "next": _OPEN + "Do not give the answer, and do not show the same choices again at once. "
                        "Point them back to what the lesson showed that settles it, ask one smaller question that "
                        "leads toward the answer, and wait for their own words. When what they say is one of the "
                        "choices, report it as 'choice'."}
    out = {"right": True, "tries": entry["tries"]}
    out["then"] = _advance(read, rec)
    out["open_with"] = f"That is right: \"{choice}\"."
    out["next"] = _OPEN + "Then say why it is right, in a line. Then go on with 'then'."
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
            return {"met": False, "tries": entry["tries"], "open_with": "Not quite, so here it is plainly.",
                    "next": _OPEN + "They have tried several times. Explain the answer plainly now, with the run "
                            "that shows it, and ask them to say it back in their own words. When they have, report "
                            "met=true."}
        return {"met": False, "tries": entry["tries"], "open_with": "Not quite yet.",
                "next": _OPEN + "Then say "
                        "what is right in their answer. Then ask one smaller question that leads toward what is "
                        "missing, and wait. Do not give the answer. Judge their next answer as before."}
    if entry["tries"] > PATIENCE:
        entry["explained"] = True
    out = {"met": True, "tries": entry["tries"], "open_with": "Yes, that is right."}
    out["then"] = _advance(read, rec)
    out["next"] = _OPEN + "Then put their answer together in a sentence. Then go on with 'then'."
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
    gave = _gave(current["passes_when"], ran["outputs"])
    if gave:
        out["measured"] = gave
    built = _SHOW_BUILT
    if "from" in current:                       # a change to the task alone leaves nothing new to draw
        try:
            same = compare(_one_circuit(document=document),
                           _one_circuit(path=str(read["workloads"][current["from"]])))["verdict"] != "different"
        except (QwlError, Refused):
            same = False
        if same:
            built = ("First show the student the document their change made, as a yaml block, and the drawing of its "
                     "circuit (qwl_draw with that document and image png). The circuit is the one they started "
                     "from: say so, and that their change is to the task. ")
    shown = _show(ran["outputs"])
    shown = built + "Then s" + shown[1:] + ("Say each number the run gave beside what passes, as 'measured' has "
                                            "them. " if gave else "")
    out["open_with"] = "That reaches the goal." if why is None else "Not yet: this try does not reach the goal."
    shown = _OPEN + "Then s" + shown[len("First s"):]            # the verdict comes before the circuit
    if why:
        _save_record(rec)
        out["why_not"] = why
        out["next"] = (shown + "It does not reach the goal, and 'why_not' says how. Say what the run shows, and let "
                       "them try again. "
                       + ("They have tried several times: give one hint, a smaller step and not the answer."
                          if entry["tries"] >= PATIENCE else "Do not say what to change."))
        return out
    out["then"] = _advance(read, rec)
    out["next"] = shown + "It reaches the goal: say why their change did it. Then go on with 'then'."
    return out


def _gave(rule, outputs) -> list:
    """For a challenge whose rule is about a number: what the run gave beside what passes, as a student is told
    them. Nothing for a rule about counts, or about a sweep."""
    out = []
    for one in rule if isinstance(rule, list) else [rule]:
        if "near" not in one or isinstance(one["near"], list):
            continue
        value, _, why = course.measured(one, outputs)
        if why is None and not isinstance(value, list):
            out.append({"what": _windows(one)[0]["what"], "gave": course._say(value, "share_of" in one),
                        "passes": course.window(one)})
    return out
