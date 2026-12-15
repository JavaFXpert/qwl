"""Courses for the companion: a course's folder, read and checked.

A course is a folder: ``course.yaml``, the script, and ``workloads/``, the QWL documents the script names.
The script is lessons made of steps of four kinds (tell, experiment, check, challenge), in words written for
the companion (design/course-companion.md; courses/README.md describes the format).

This module reads a folder and checks it: the script is well formed, every workload validates, and what the
script says a run shows is what the ideal simulator gives. Teaching from a course (the tools that hand out
one step at a time and keep a student's place) is ``companion.py``.

The engine knows nothing of any course. Nothing here contacts IBM, and nothing is left behind: the check runs
its simulations with a QWL home of its own, which it removes. A course whose workloads name code or a program to
run is checked only when told to (``allow_code``), because checking a course runs its workloads.
"""

from __future__ import annotations

import contextlib
import copy
import math
import os
import pathlib
import shutil
import tempfile

import jsonschema
import yaml

from .loader import QwlError, _Loader, load

FORMAT = "2"                                # format 1 with more in it: numbers, lists of rules, hints, beside
SCRIPT = "course.yaml"
SEED = 7                                    # the check's simulations repeat: the same seed every time
_NAME = {"type": "string", "pattern": "^[a-z0-9][a-z0-9_-]*$"}
_TEXT = {"type": "string", "minLength": 1}
_TEXTS = {"type": "array", "items": _TEXT, "minItems": 1}
_CHOICES = {"type": "array", "items": _TEXT, "minItems": 2, "maxItems": 4, "uniqueItems": True}
_BITS = {"type": "string", "pattern": "^[01]+$"}

# What a run's counts must show: exactly these outcomes, each in at least this share of the shots.
COUNTS_RULE = {
    "type": "object", "additionalProperties": False, "required": ["outcomes"],
    "properties": {
        "of": {**_NAME, "description": "The output that holds the counts; needed when the workload has several."},
        "outcomes": {"type": "array", "items": _BITS, "minItems": 1, "uniqueItems": True,
                     "description": "The outcomes that appear: these and no others."},
        "each_at_least": {"type": "number", "exclusiveMinimum": 0, "maximum": 1,
                          "description": "The share of the shots each of them has at least."},
    },
}
# What a run's number must be: near this, or for a sweep near each of these, and no further off than 'within'.
NUMBER_RULE = {
    "type": "object", "additionalProperties": False, "required": ["near", "within"],
    "properties": {
        "of": {**_NAME, "description": "The output that holds the number; needed when the workload has several."},
        "share_of": {**_BITS, "description": "For an output that is counts, or a sweep's list of counts: the outcome "
                                             "whose share of the shots is the number."},
        "near": {"oneOf": [{"type": "number"}, {"type": "array", "items": {"type": "number"}, "minItems": 1}],
                 "description": "The number the output is near, or the list of numbers, one for each value of a sweep."},
        "within": {"type": "number", "exclusiveMinimum": 0, "description": "How far from it still passes."},
    },
}
_ONE_RULE = {"oneOf": [COUNTS_RULE, NUMBER_RULE]}
# What a step says of a run: one rule, or a list of rules that all hold.
RULE = {"oneOf": [COUNTS_RULE, NUMBER_RULE, {"type": "array", "items": _ONE_RULE, "minItems": 1}]}
_HINTS = {**_TEXTS, "description": "Smaller steps, each smaller than the last, handed out one at a time when the "
                                   "student asks for a hint."}
_RECALL = {"oneOf": [_NAME, {"type": "array", "items": _NAME, "minItems": 1, "uniqueItems": True}],
           "description": "What this step leans on: a workload, or a list of them, whose circuit and run are shown to "
                          "the student with the step. An earlier experiment's is the student's own run of it, shown "
                          "again, since they may have to scroll far to find it; any other is run for the step."}

_TELL = {"type": "object", "additionalProperties": False, "required": ["tell"],
         "properties": {"tell": {**_TEXT, "description": "An idea, in the words the student is shown."}}}
_EXPERIMENT = {
    "type": "object", "additionalProperties": False,
    "required": ["experiment", "request", "wording", "predict", "choices", "outcome", "shows"],
    "properties": {
        "experiment": {**_NAME, "description": "The workload the experiment builds: a file of workloads/."},
        "request": {**_TEXT, "description": "The goal the student is told, in concepts."},
        "wording": {"enum": ["given", "own"],
                    "description": "given: the student sends 'send' as written. own: they word the request."},
        "send": {**_TEXT, "description": "With wording: given, the request to send."},
        "from": {**_NAME, "description": "The workload it starts from: the request is then a change to that "
                                         "circuit. Without it the circuit is new."},
        "reading": {**_TEXTS, "description": "Said when the circuit is shown, before it is run."},
        "hints": _HINTS,
        "recall": _RECALL,
        "beside": {**_NAME, "description": "An earlier experiment whose run is given again with this one's, to "
                                           "compare the two."},
        "predict": {**_TEXT, "description": "Asked once the circuit is shown and before it is run."},
        "choices": _CHOICES,
        "outcome": {**_TEXT, "description": "The choice the simulator gives."},
        "shows": {**RULE, "description": "What the run shows, which makes 'outcome' the right choice."},
        "notice": {**_TEXTS, "description": "Said after the run."},
    },
    "if": {"properties": {"wording": {"const": "given"}}}, "then": {"required": ["send"]},
}
_CHECK = {
    "type": "object", "additionalProperties": False, "required": ["check"],
    "properties": {
        "check": {**_TEXT, "description": "The question."},
        "choices": _CHOICES,
        "answer": {**_TEXT, "description": "With choices: the right one."},
        "passes_when": {**_TEXT, "description": "Without choices: what a passing answer has to contain."},
        "hints": _HINTS,
        "recall": _RECALL,
    },
    "oneOf": [{"required": ["choices", "answer"], "not": {"required": ["passes_when"]}},
              {"required": ["passes_when"], "not": {"anyOf": [{"required": ["choices"]}, {"required": ["answer"]}]}}],
}
_CHALLENGE = {
    "type": "object", "additionalProperties": False, "required": ["challenge", "passes_when", "solution"],
    "properties": {
        "challenge": {**_TEXT, "description": "The result to reach, as the student is told it."},
        "from": {**_NAME, "description": "The workload whose circuit the student starts from."},
        "hints": _HINTS,
        "recall": _RECALL,
        "passes_when": {**RULE, "description": "What a run has to show to pass."},
        "solution": {**_NAME, "description": "A workload that passes, for the check of the course."},
    },
}
KINDS = {"tell": _TELL, "experiment": _EXPERIMENT, "check": _CHECK, "challenge": _CHALLENGE}

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "urn:qwl:schema:companion:2",
    "title": "A course for the QWL companion, format 2",
    "type": "object", "additionalProperties": False,
    "required": ["companion", "course", "title", "lessons"],
    "properties": {
        "companion": {"const": FORMAT, "description": "The format this script is written in."},
        "course": _NAME,
        "title": _TEXT,
        "needs": {"enum": ["simulator"], "description": "What the course runs on. Format 2: simulators only."},
        "lessons": {
            "type": "array", "minItems": 1,
            "items": {
                "type": "object", "additionalProperties": False, "required": ["id", "title", "goal", "steps"],
                "properties": {
                    "id": _NAME,
                    "title": _TEXT,
                    "after": {**_NAME, "description": "The lesson that comes before this one."},
                    "goal": {**_TEXT, "description": "What the student can do when the lesson is done."},
                    "new_words": {"type": "array", "items": _TEXT},
                    "steps": {"type": "array", "minItems": 1, "items": {"oneOf": list(KINDS.values())}},
                    "asides": {"type": "array",
                               "description": "Material to draw on when a question calls for it: one name each.",
                               "items": {"type": "object", "minProperties": 1, "maxProperties": 1,
                                         "additionalProperties": _TEXT}},
                },
            },
        },
    },
}


def export() -> dict:
    """A standalone copy of the script's schema, for editors and other tools."""
    return copy.deepcopy(SCHEMA)


# ----------------------------------------------------------------- reading
def read(folder) -> dict:
    """-> {"folder", "script", "workloads": {name: path}}. Raises QwlError where there is no course to read."""
    folder = pathlib.Path(folder).expanduser()
    file = folder / SCRIPT
    if not folder.is_dir():
        raise QwlError(f"{folder}: no such folder; a course is a folder with {SCRIPT} and workloads/")
    try:
        text = file.read_text(encoding="utf-8")
    except OSError:
        raise QwlError(f"{folder}: no {SCRIPT} here; a course is a folder with {SCRIPT} and workloads/") from None
    try:
        script = yaml.load(text, Loader=_Loader)
    except yaml.YAMLError as e:
        raise QwlError(f"{file}: not valid YAML: {e}") from None
    if not isinstance(script, dict):
        raise QwlError(f"{file}: a course's script must be a YAML mapping")
    if "companion" in script and str(script["companion"]) == "1":
        raise QwlError(f"{file}: this script is written in format '1' of the companion, which this QWL no longer "
                       f"reads. Format {FORMAT} is format 1 with more in it: write companion: \"{FORMAT}\"")
    if "companion" in script and str(script["companion"]) != FORMAT:
        raise QwlError(f"{file}: this script is written in format {script['companion']!r} of the companion, and "
                       f"this QWL reads format {FORMAT!r}; a newer QWL is needed for it")
    workloads = {p.name[:-len(".qwl.yaml")]: p for p in sorted((folder / "workloads").glob("*.qwl.yaml"))}
    return {"folder": folder, "script": script, "workloads": workloads}


def kind(step) -> str:
    """Which of the four kinds a step is ('' when it is none or several)."""
    found = [k for k in KINDS if isinstance(step, dict) and k in step]
    return found[0] if len(found) == 1 else ""


def _at(lesson, number, step=None) -> str:
    """Where a step is, in words: 'lesson two-qubits, step 2 (experiment two-coins)'."""
    k = kind(step) if step else ""
    what = f" ({k} {step[k]})" if k == "experiment" else f" ({k})" if k else ""
    return f"lesson {lesson}, step {number}{what}"


def _loose():
    """The schema with any mapping allowed as a step: the steps are then checked one by one, each against its own
    kind, so that a step's fault is told once and in its own terms."""
    schema = export()
    schema["properties"]["lessons"]["items"]["properties"]["steps"]["items"] = {"type": "object"}
    return schema


def _found(schema, value) -> list:
    """-> [(path, error)] in the order of the document."""
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(value),
                    key=lambda e: list(map(str, e.absolute_path)))
    return [(".".join(str(p) for p in e.absolute_path), e) for e in errors]


_RULE_AT = {"experiment": "shows", "challenge": "passes_when"}       # where a step of each kind says what a run shows


def _kind_schema(k):
    """A kind's schema with its rule allowed to be anything: the rule is checked by ``rule_problems``."""
    schema = copy.deepcopy(KINDS[k])
    if k in _RULE_AT:
        schema["properties"][_RULE_AT[k]] = {}
    return schema


def rule_problems(rule) -> list:
    """What is wrong with a rule for what a run shows, each in words: [] when it is well formed."""
    if isinstance(rule, list):
        if not rule:
            return ["a list of rules has at least one rule"]
        if any(isinstance(one, list) for one in rule):
            return ["a list of rules holds rules, not lists"]
        return [f"rule {i}: {m}" for i, one in enumerate(rule, 1) for m in rule_problems(one)]
    if not isinstance(rule, dict):
        return ["a rule is a mapping: {outcomes, each_at_least} for counts, or {near, within} for a number"]
    numbers, counts = {"near", "within", "share_of"} & set(rule), {"outcomes", "each_at_least"} & set(rule)
    if numbers and counts:
        return [f"a rule is about counts ({', '.join(sorted(counts))}) or about a number "
                f"({', '.join(sorted(numbers))}), not both; give two rules in a list"]
    out = [(f"{path}: " if path else "") + e.message for path, e in _found(NUMBER_RULE if numbers else COUNTS_RULE, rule)]
    if numbers and not out and "share_of" in rule:
        near = rule["near"] if isinstance(rule["near"], list) else [rule["near"]]
        if any(not 0 <= v <= 1 for v in near):
            out.append("near: a share of the shots is between 0 and 1")
    return out


def names_of(value) -> list:
    """A key that takes one name or a list of names, as a list."""
    return [] if value is None else list(value) if isinstance(value, list) else [value]


def script_problems(script, workloads=()) -> list:
    """Everything wrong with a script that can be told without running anything; -> [(where, message)]."""
    out = [(path or "(script)", e.message) for path, e in _found(_loose(), script)]
    if out:
        return out
    for lesson in script["lessons"]:
        for n, step in enumerate(lesson["steps"], 1):
            k = kind(step)
            if not k:
                out.append((_at(lesson["id"], n), f"a step is one of {', '.join(KINDS)}; this one has "
                            + ("more than one of them" if any(key in step for key in KINDS) else "none of them")))
                continue
            if k in _RULE_AT and _RULE_AT[k] in step:
                out += [(_at(lesson["id"], n, step) + f".{_RULE_AT[k]}", m) for m in rule_problems(step[_RULE_AT[k]])]
            for path, e in _found(_kind_schema(k), step):
                message = e.message
                if e.validator == "oneOf":
                    message = ("a check has either 'choices' with 'answer' (a clickable question) or 'passes_when' "
                               "(a typed answer), not both and not neither")
                elif e.validator == "required" and "'send'" in message:
                    message = "with wording: given, 'send' is the request the student sends as written"
                out.append((_at(lesson["id"], n, step) + (f".{path}" if path else ""), message))
    if out:
        return out
    seen, run_before = [], []
    for lesson in script["lessons"]:
        name = lesson["id"]
        if name in seen:
            out.append((f"lesson {name}", "two lessons have this id"))
        if "after" in lesson and lesson["after"] not in seen:
            out.append((f"lesson {name}", f"after: '{lesson['after']}' is not a lesson that comes before this one"))
        seen.append(name)
        for n, step in enumerate(lesson["steps"], 1):
            at, k = _at(name, n, step), kind(step)
            for recalled in names_of(step.get("recall")):
                if recalled not in workloads:
                    out.append((at, f"recall: there is no workloads/{recalled}.qwl.yaml"))
            for key in {"experiment": ("experiment", "from"), "challenge": ("from", "solution")}.get(k, ()):
                if key in step and step[key] not in workloads:
                    out.append((at, f"{key}: there is no workloads/{step[key]}.qwl.yaml"))
            if k == "experiment":
                if step["outcome"] not in step["choices"]:
                    out.append((at, f"outcome: '{step['outcome']}' is not one of the choices"))
                if step["wording"] == "own" and "send" in step:
                    out.append((at, "send goes with wording: given; with wording: own the student words the request"))
                if step.get("from") == step["experiment"]:
                    out.append((at, "from names the experiment's own workload; it is the one the student starts from"))
                if "beside" in step and step["beside"] not in run_before:
                    out.append((at, f"beside: '{step['beside']}' is not an experiment that comes before this one"))
                run_before.append(step["experiment"])
            if k == "check" and "answer" in step and step["answer"] not in step["choices"]:
                out.append((at, f"answer: '{step['answer']}' is not one of the choices"))
            if k == "challenge" and step.get("from") == step["solution"]:
                out.append((at, "the solution is the workload the challenge starts from, so there is nothing to do"))
    return out


# ----------------------------------------------------------------- how a lesson reads
MOST_WORDS = 130       # said before one step, in one go: more than this is a wall of text in a conversation


def reading_notes(script) -> list:
    """What a script's words do that a student trips on, for an author to look at: [(where, note)]. A step whose
    words name another lesson while the step shows nothing of it, and a step with a long lead-in. These are notes
    and not errors: both were found by a student taking the lessons, and neither can be judged without one."""
    import re

    out = []
    for lesson in script["lessons"]:
        told = []
        for n, step in enumerate(lesson["steps"], 1):
            k = kind(step)
            if k == "tell":
                told.append(step["tell"])
                continue
            own = [str(step[key]) for key in ("request", "send", "check", "challenge", "predict") if key in step]
            said = " ".join(told + own + list(step.get("hints", [])))
            if re.search(r"\blessons? \d", said, re.I) and not any(key in step for key in ("recall", "from", "beside")):
                out.append((_at(lesson["id"], n, step), "its words name another lesson, and the step shows nothing "
                            "of it: a student may have taken that lesson days ago. Show what the step leans on "
                            "(recall), or say it here"))
            lead = sum(len(re.findall(r"\S+", text)) for text in told)
            if lead > MOST_WORDS:
                out.append((_at(lesson["id"], n, step), f"{lead} words are said before this step, in one go; past "
                            f"{MOST_WORDS} a student stops reading. Say less, or let an experiment say it"))
            told = []
    return out


# ----------------------------------------------------------------- what a run shows
def holds(rule, outputs) -> str | None:
    """Whether a run's outputs show what ``rule`` says: None when they do, otherwise why not, in words. A list of
    rules holds when every one of them does."""
    if isinstance(rule, list):
        return "; ".join(why for why in (holds(one, outputs) for one in rule) if why) or None
    if "near" in rule:
        return _near(rule, outputs)
    names = [n for n, v in outputs.items() if _is_counts(v)]
    name = rule.get("of")
    if name is None:
        if len(names) != 1:
            return (f"the run has {len(names)} outputs that are counts ({', '.join(names) or 'none'}); "
                    "the rule has to name one with 'of'" if names else "the run has no output that is counts")
        name = names[0]
    elif name not in outputs or not _is_counts(outputs[name]):
        return f"the run has no output '{name}' that is counts"
    counts = {k.replace(" ", ""): v for k, v in outputs[name].items() if v}
    shots = sum(counts.values())
    wanted, came = set(rule["outcomes"]), set(counts)
    told = ", ".join(f"{k} in {counts[k]} of {shots} shots" for k in sorted(counts))
    if came != wanted:
        missing, extra = sorted(wanted - came), sorted(came - wanted)
        return ("the run gave " + told + ": " + "; ".join(
            ([f"{' and '.join(missing)} did not appear"] if missing else [])
            + ([f"{' and '.join(extra)} appeared and should not"] if extra else [])))
    least = rule.get("each_at_least")
    if least is not None:
        short = [k for k in sorted(counts) if counts[k] < least * shots]
        if short:
            return f"the run gave {told}: {' and '.join(short)} came up in less than {least:.0%} of the shots"
    return None


def _is_counts(value) -> bool:
    return (isinstance(value, dict) and bool(value)
            and all(isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) for k, v in value.items()))


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_sweep(value, of) -> bool:
    return isinstance(value, list) and bool(value) and all(of(v) for v in value)


def _say(value, share) -> str:
    """A number as a student is told it: a share of the shots as a percentage, any other number as it is."""
    if share:
        return f"{100 * value:.1f}".rstrip("0").rstrip(".") + "%"
    return "0" if abs(value) < 5e-13 else f"{value:.4g}"


def window(rule, at=None) -> str:
    """The numbers that pass a rule with ``near``, in words: '55% to 65%', '0.48 to 0.52'. For a sweep, ``at`` is
    the point (from 0)."""
    near = rule["near"][at or 0] if isinstance(rule["near"], list) else rule["near"]
    share = "share_of" in rule
    low, high = near - rule["within"], near + rule["within"]
    if share:
        low, high = max(low, 0.0), min(high, 1.0)
    return f"{_say(low, share)} to {_say(high, share)}"


def measured(rule, outputs):
    """What a run gave for a rule with ``near``: -> (the number, or for a sweep the list of numbers, what it is in
    words, None), or (None, None, why there is no such number)."""
    share = rule.get("share_of")
    one = _is_counts if share else _is_number
    names = [n for n, v in outputs.items() if one(v) or _is_sweep(v, one)]
    kind_of = "counts" if share else "a number"
    name = rule.get("of")
    if name is None:
        if len(names) != 1:
            return None, None, (f"the run has {len(names)} outputs that are {kind_of} ({', '.join(names)}); the rule "
                                "has to name one with 'of'" if names else f"the run has no output that is {kind_of}")
        name = names[0]
    elif name not in names:
        return None, None, f"the run has no output '{name}' that is {kind_of}"
    value = outputs[name]
    if not share:
        return value, f"'{name}'", None

    def portion(counts):
        counts = {k.replace(" ", ""): v for k, v in counts.items()}
        if any(len(k) != len(share) for k in counts):
            raise ValueError
        return counts.get(share, 0) / (sum(counts.values()) or 1)

    try:
        return ([portion(c) for c in value] if isinstance(value, list) else portion(value),
                f"the share of {share}", None)
    except ValueError:
        return None, None, f"share_of: '{share}' has another number of bits than the outcomes of '{name}'"


def _near(rule, outputs) -> str | None:
    value, what, why = measured(rule, outputs)
    if why:
        return why
    near, within, share = rule["near"], rule["within"], "share_of" in rule
    if isinstance(near, list) != isinstance(value, list):
        return (f"the run gave {len(value)} numbers for {what}, a sweep, and the rule is about one number"
                if isinstance(value, list) else
                f"the run gave one number for {what}, and the rule is about a sweep of {len(near)}")
    if not isinstance(near, list):
        if abs(value - near) <= within + 1e-12:
            return None
        return f"the run gave {_say(value, share)} for {what}, and {window(rule)} passes"
    if len(near) != len(value):
        return f"the run gave {len(value)} numbers for {what}, and the rule is about a sweep of {len(near)}"
    off = [i for i, (v, n) in enumerate(zip(value, near)) if abs(v - n) > within + 1e-12]
    if not off:
        return None
    told = [f"{_say(value[i], share)} at point {i}, where {window(rule, i)} passes" for i in off[:3]]
    return (f"the run gave, for {what}, " + "; ".join(told)
            + (f"; and {len(off) - 3} more points are off" if len(off) > 3 else ""))


def scatter(rule, outputs):
    """For a rule about a share of the shots: -> (the largest scatter a share has by chance at the rule's numbers,
    the shots), or None where the rule is not about a share. A share p from n shots scatters by about
    sqrt(p(1-p)/n), so a rule whose ``within`` is under three times that fails now and then by chance alone."""
    if "share_of" not in rule:
        return None
    name = rule.get("of") or next((n for n, v in outputs.items() if _is_counts(v) or _is_sweep(v, _is_counts)), None)
    counts = outputs.get(name)
    counts = counts[0] if isinstance(counts, list) and counts else counts
    if not _is_counts(counts):
        return None
    shots = sum(counts.values())
    near = rule["near"] if isinstance(rule["near"], list) else [rule["near"]]
    return max(math.sqrt(max(p * (1 - p), 0) / shots) for p in near), shots


CODE = ("python", "compute", "launch")       # the keys under which a workload names code or a program to run
OUTSIDE = ("invoke",)                       # ... and under which it calls a service at IBM


def _names(doc, keys) -> bool:
    """Whether a document has one of ``keys`` anywhere in it."""
    if isinstance(doc, dict):
        return any(k in keys or _names(v, keys) for k, v in doc.items())
    return isinstance(doc, list) and any(_names(v, keys) for v in doc)


def _runs_code(doc) -> bool:
    """Whether a workload names code or a program to run: a `compute` or `launch` task, or anything built by
    Python. Checking or teaching such a workload runs that code on this machine."""
    return _names(doc, CODE)


# ----------------------------------------------------------------- the check of a course
@contextlib.contextmanager
def _own_home():
    """A QWL home for the check's simulations alone, removed afterwards: a check leaves no runs behind."""
    kept, folder = os.environ.get("QWL_HOME"), tempfile.mkdtemp(prefix="qwl-course-")
    os.environ["QWL_HOME"] = folder
    try:
        yield
    finally:
        if kept is None:
            os.environ.pop("QWL_HOME", None)
        else:
            os.environ["QWL_HOME"] = kept
        shutil.rmtree(folder, ignore_errors=True)


def check(folder, seed=SEED, timeout_seconds=300, allow_code=False) -> dict:
    """Check a course's folder against the ideal simulator. -> {"valid", "errors": [{"where", "message"}],
    "notes", ...}. Contacts nobody, and leaves nothing behind.

    Checking a course runs its workloads. One that names code or a program to run is therefore not run, and
    the course is not valid, unless ``allow_code``: that is for whoever has read the code. The workloads are
    read for this before any of them is validated, since validating a workload imports the code it names."""
    from . import agent

    course = read(folder)
    script, workloads = course["script"], course["workloads"]
    errors = [{"where": w, "message": m} for w, m in script_problems(script, workloads)]
    out = {"valid": False, "errors": errors, "notes": [], "folder": str(course["folder"])}
    if errors:
        return out
    out.update(course=script["course"], title=script["title"], format=FORMAT, seed=seed,
               lessons=[{"id": lesson["id"], "title": lesson["title"], "steps": len(lesson["steps"]),
                         **{k + "s": sum(kind(s) == k for s in lesson["steps"]) for k in KINDS}}
                        for lesson in script["lessons"]])
    E = lambda where, message: errors.append({"where": where, "message": message})   # noqa: E731
    used = [s[key] for lesson in script["lessons"] for s in lesson["steps"]
            for key in ("experiment", "from", "solution") if key in s and kind(s) in ("experiment", "challenge")]
    shown = [name for lesson in script["lessons"] for s in lesson["steps"] for name in names_of(s.get("recall"))]
    used = list(dict.fromkeys(used + shown))
    out["workloads"] = used
    for name in sorted(set(workloads) - set(used)):
        out["notes"].append(f"workloads/{name}.qwl.yaml is not named by any step")
    out["notes"] += [f"{where}: {note}" for where, note in reading_notes(script)]
    circuits, outputs, runs_code = {}, {}, []
    for name in used:                           # read, not run: what would checking this course run?
        try:
            doc = yaml.load(workloads[name].read_text(encoding="utf-8"), Loader=_Loader)
        except (OSError, yaml.YAMLError):
            continue                            # validating it says what is wrong with it
        if _names(doc, OUTSIDE):
            E(f"workloads/{workloads[name].name}", "it calls a service at IBM (invoke); a course's workloads "
              "run on this machine only")
        elif _runs_code(doc):
            runs_code.append(name)
            if not allow_code:
                E(f"workloads/{workloads[name].name}", "it names code or a program to run (compute, launch or "
                  "python), and checking a course runs its workloads. Read that code first; then check the course "
                  "with --allow-code")
    out.update(runs_code=runs_code, ran=False)
    if errors:
        return out                              # nothing has been run
    out["ran"] = True
    with _own_home():
        for name in used:
            file = workloads[name]
            told = agent.validate(path=str(file))
            if not told["valid"]:
                for e in told["errors"]:
                    E(f"workloads/{file.name}", (f"{e['where']}: " if e.get("where") else "") + e["message"])
                continue
            if told.get("uses_qpu"):
                E(f"workloads/{file.name}", "it names an IBM backend; a course's workloads name no machine")
                continue
            circuits[name] = {c: d["sha256"] for c, d in told["circuit_details"].items()}

        def run(name):
            if name not in outputs and name in circuits:
                ran = agent.simulate(path=str(workloads[name]), seed=seed, timeout_seconds=timeout_seconds)
                outputs[name] = ran.get("outputs") if ran.get("ok") else None
                if outputs[name] is None:
                    E(f"workloads/{workloads[name].name}", "it does not run on the ideal simulator: "
                      + str(ran.get("error") or ran.get("errors") or ran)[:300])
            return outputs.get(name)

        def asks_otherwise(start, name):
            """Whether an experiment that estimates asks other questions than the workload it starts from: the
            change a student makes is then to what is asked, and the circuit can stay as it is."""
            from . import agent, companion

            mine, theirs = (load(agent._source(None, str(workloads[n]))) for n in (name, start))
            return companion._verb(mine) == "estimate" and companion._asks_otherwise(theirs, mine) is not None

        def narrow(at, rule, ran):
            """Note a rule about a share whose window chance alone can miss."""
            for one in rule if isinstance(rule, list) else [rule]:
                found = scatter(one, ran) if ran is not None and "near" in one else None
                if found and one["within"] < 3 * found[0] - 1e-12:
                    out["notes"].append(
                        f"{at}: within: {one['within']:g} is less than three times the scatter of a share from "
                        f"{found[1]} shots ({3 * found[0]:.3f}), so a right answer would fail now and then by chance")

        for lesson in script["lessons"]:
            for n, step in enumerate(lesson["steps"], 1):
                at, k = _at(lesson["id"], n, step), kind(step)
                for name in names_of(step.get("recall")):          # what a step shows has to run
                    run(name)
                if k == "experiment":
                    name, start = step["experiment"], step.get("from")
                    if start and circuits.get(start) and circuits.get(start) == circuits.get(name) \
                            and not asks_otherwise(start, name):
                        E(at, f"from: {start} has the same circuit as {name}, so there is nothing to change")
                    ran = run(name)
                    why = holds(step["shows"], ran) if ran is not None else None
                    if why:
                        E(at, f"the run does not show the outcome '{step['outcome']}': {why}")
                    narrow(at, step["shows"], ran)
                elif k == "challenge":
                    name, start = step["solution"], step.get("from")
                    ran = run(name)
                    why = holds(step["passes_when"], ran) if ran is not None else None
                    if why:
                        E(at, f"the solution, {name}, does not pass: {why}")
                    narrow(at, step["passes_when"], ran)
                    if start:
                        ran = run(start)
                        if ran is not None and holds(step["passes_when"], ran) is None:
                            E(at, f"{start}, the circuit the challenge starts from, already passes: there is "
                                  "nothing for the student to do")
    for name in runs_code:
        out["notes"].append(f"workloads/{name}.qwl.yaml names code or a program to run, which this check ran "
                            "(--allow-code); a companion teaches such a course only where the person who set it up "
                            "allows it")
    out["valid"] = not errors
    return out
