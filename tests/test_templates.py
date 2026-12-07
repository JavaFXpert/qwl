"""Approval templates, part 1: the template file, its checks, and the plan with its code. Nothing is approved
and nothing is submitted here; nothing contacts IBM (conftest blocks the network)."""

import datetime
import json
import pathlib

import pytest

from qwl import cli, templates
from qwl.loader import QwlError

EXAMPLES = pathlib.Path(__file__).resolve().parent.parent / "examples"

WORKLOAD = """
qwl: "0.3"
name: rabi
inputs:
  rounds: 2
  angle: 0.5
  shots: 100
  basis: x
circuits:
  turn:
    qubits: 1
    parameters: [theta]
    ops:
      - for: ${inputs.rounds}
        do:
          - ry(theta): 0
      - measure_all
tasks:
  scan:
    sample: turn
    bind: {theta: "${inputs.angle}"}
    shots: "${inputs.shots}"
outputs:
  histogram: ${tasks.scan.counts}
"""


def ahead(days):
    return (datetime.datetime.now(datetime.timezone.utc).date() + datetime.timedelta(days=days)).isoformat()


def template(**change):
    t = {"qwl_template": "1", "name": "rabi-service", "workload": "rabi.qwl.yaml",
         "inputs": {"rounds": {"one_of": [1, 2, 3]}, "angle": {"type": "number", "min": 0, "max": 3.2},
                    "shots": {"type": "integer", "min": 100, "max": 4000}},
         "backends": ["ibm_kingston", "ibm_fez"],
         "budget": {"per_run_seconds": 20, "per_day_seconds": 600}, "expires": ahead(30)}
    t.update(change)
    return t


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "rabi.qwl.yaml").write_text(WORKLOAD)
    return tmp_path


def planned(folder, **change):
    path = folder / "rabi.template.yaml"
    path.write_text(json.dumps(template(**change)))       # JSON is YAML
    return templates.plan(path)


def test_a_template_plan_sorts_the_inputs_builds_every_combination_and_gives_a_code(folder):
    found = planned(folder)
    assert found["valid"], found["errors"]
    kinds = {i["name"]: i["kind"] for i in found["inputs"]}
    assert kinds == {"rounds": "structural", "angle": "run", "shots": "run"}
    assert found["fixed"] == ["basis"] and found["combinations"] == 3 and len(found["circuits"]) == 3
    assert len({json.dumps(c, sort_keys=True) for c in found["circuits"].values()}) == 3     # three circuits
    assert found["largest"]["circuit"] == "turn" and found["largest"]["qubits"] == 1
    assert len(found["code"]) == 12 and planned(folder)["code"] == found["code"]       # the same, planned again


def test_the_code_covers_the_template_and_the_circuits_and_not_the_templated_values(folder):
    first = planned(folder)["code"]
    assert planned(folder, budget={"per_run_seconds": 30, "per_day_seconds": 600})["code"] != first
    assert planned(folder, backends=["ibm_kingston"])["code"] != first
    assert planned(folder, expires=ahead(31))["code"] != first
    (folder / "rabi.qwl.yaml").write_text(WORKLOAD.replace("angle: 0.5", "angle: 1.5"))     # a templated value
    assert planned(folder)["code"] == first
    (folder / "rabi.qwl.yaml").write_text(WORKLOAD.replace("basis: x", "basis: z"))         # a fixed one
    assert planned(folder)["code"] != first
    (folder / "rabi.qwl.yaml").write_text(WORKLOAD.replace("- measure_all", "- x: 0\n      - measure_all"))
    assert planned(folder)["code"] != first                                                # another circuit


@pytest.mark.parametrize("change, said", [
    ({"inputs": {"rounds": {"type": "integer", "min": 1, "max": 100}}},
     "give 100 combinations, each with circuits of its own; at most 64"),
    ({"inputs": {"rounds": {"type": "number", "min": 1, "max": 3}}},
     "inputs.rounds: it changes the circuits (it is used outside the tasks), so it needs a finite list of values"),
    ({"inputs": {"depth": {"one_of": [1, 2]}}}, "inputs.depth: the workload has no input named 'depth'"),
    ({"inputs": {"shots": {"type": "integer", "min": 200, "max": 400}}},
     "inputs.shots: the workload's own value 100 is outside the rule"),
    ({"backends": ["ibm_kingston", "least_busy"]}, "least_busy is not accepted"),
    ({"expires": ahead(91)}, "is more than 90 days ahead"),
    ({"expires": ahead(-1)}, "has passed"),
    ({"budget": {"per_run_seconds": 700, "per_day_seconds": 600}}, "per_run_seconds is more than per_day_seconds"),
])
def test_a_template_that_cannot_be_kept_gets_no_code(folder, change, said):
    found = planned(folder, **change)
    assert not found["valid"] and "code" not in found
    assert any(said in e for e in found["errors"]), found["errors"]


def test_a_template_file_is_checked_against_its_schema(folder):
    with pytest.raises(QwlError, match="budget: 'per_day_seconds' is a required property"):
        planned(folder, budget={"per_run_seconds": 5})
    with pytest.raises(QwlError, match="'expires' is a required property"):
        path = folder / "t.yaml"
        path.write_text(json.dumps({k: v for k, v in template().items() if k != "expires"}))
        templates.plan(path)


def test_a_template_is_for_runs_on_an_ibm_backend_started_from_here(folder):
    (folder / "rabi.qwl.yaml").write_text(WORKLOAD + "runtime: {type: managed_workflow}\n")
    assert any("runtime is managed_workflow" in e for e in planned(folder)["errors"])


def test_qwl_template_plan_shows_the_plan_and_approves_nothing(folder, capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    path = folder / "rabi.template.yaml"
    path.write_text(f"""qwl_template: "1"
name: rabi-service
workload: rabi.qwl.yaml
inputs:
  rounds: {{one_of: [1, 2]}}
  shots: {{type: integer, min: 100, max: 4000}}
backends: [ibm_kingston]
budget: {{per_run_seconds: 20, per_day_seconds: 600, per_day_runs: 50}}
expires: {ahead(10)}
""")
    assert cli.main(["template", "plan", str(path)]) == 0
    out = capsys.readouterr().out
    assert "rounds       one of 1, 2  (changes the circuits: each value is built and approved" in out
    assert "20 QPU seconds a run, 600 a UTC day, at most 50 runs a day" in out
    assert "2 combination(s)" in out and "template code: " in out and "Nothing is approved by planning" in out
    assert not (tmp_path / "home").exists()                       # nothing is registered
    assert cli.main(["template", "plan", str(path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True


# ------------------------------------------------------------- part 2: approving, listing, revoking, expiring
@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def person(monkeypatch):
    """Someone at a terminal, for the tests that approve a template from Python."""
    monkeypatch.setattr(templates, "at_terminal", lambda: True)


def written(folder):
    path = folder / "rabi.template.yaml"
    path.write_text(json.dumps(template()))
    return path


def test_approving_a_template_takes_a_person_at_a_terminal(folder, home, capsys, monkeypatch):
    path = written(folder)
    assert cli.main(["template", "approve", str(path)]) == 1                # a script: no terminal
    assert "takes a person at a terminal" in capsys.readouterr().err and not home.exists()
    with pytest.raises(QwlError, match="takes a person at a terminal"):     # nor from Python
        templates.approve(path, templates.plan(path)["code"])
    monkeypatch.setattr(templates, "at_terminal", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "yes")             # not the code
    assert cli.main(["template", "approve", str(path)]) == 1
    assert "not approved: what was typed is not this template's code" in capsys.readouterr().err
    assert templates.listed() == []
    code = templates.plan(path)["code"]
    monkeypatch.setattr("builtins.input", lambda prompt: code)
    assert cli.main(["template", "approve", str(path)]) == 0
    out = capsys.readouterr().out
    assert "template code: " + code in out and f"approved: template {code} (rabi-service)" in out
    (listed,) = templates.listed()
    assert listed["code"] == code and listed["state"] == "active"
    assert cli.main(["template", "approve", str(path)]) == 1                # once is enough
    assert "already approved and active" in capsys.readouterr().err


def test_an_approved_template_keeps_the_circuits_of_every_combination(folder, home, person):
    import hashlib

    path = written(folder)
    record = templates.approve(path, templates.plan(path)["code"])
    folder_of = home / "templates" / record["code"]
    assert len(record["combinations"]) == 3 and (folder_of / "template.yaml").read_text() == path.read_text()
    for combination in record["combinations"].values():
        saved = folder_of / combination["file"]
        assert hashlib.sha256(saved.read_bytes()).hexdigest() == combination["sha256"]
    assert record["inputs"]["rounds"]["kind"] == "structural" and record["fixed"] == ["basis"]
    assert [line["event"] for line in templates.show(record["code"])["ledger"]] == ["approved"]


def test_a_template_ends_when_revoked_or_expired(folder, home, person, capsys, monkeypatch):
    path = written(folder)
    code = templates.plan(path)["code"]
    templates.approve(path, code)
    assert cli.main(["template", "revoke", code]) == 0
    assert "is revoked: nothing more is submitted under it" in capsys.readouterr().out
    shown = templates.show(code)
    assert shown["state"] == "revoked" and [x["event"] for x in shown["ledger"]] == ["approved", "revoked"]
    assert cli.main(["template", "revoke", code]) == 1                       # not undone, and not twice
    record = templates.approve(path, code)                                   # approving again registers it afresh
    assert templates.show(code)["state"] == "active" and len(templates.listed()) == 1
    later = datetime.date.fromisoformat(record["expires"]) + datetime.timedelta(days=1)
    monkeypatch.setattr(templates, "_today", lambda: later)
    assert templates.listed()[0]["state"] == "expired"
    with pytest.raises(QwlError, match="no template with the code 'abcdef123456'"):
        templates.show("abcdef123456")


# ------------------------------------------------------------------------ part 3: a run under a template
from qwl import agent                                     # noqa: E402
from qwl.loader import load, parse_sets                   # noqa: E402
from qwl.validate import analyze                          # noqa: E402


class Starts:
    """Stands in for agent.start: what it was handed is kept, and nothing is submitted."""

    def __init__(self, fails=None):
        self.calls, self.fails = [], fails

    def __call__(self, a, circuits, code, template=None):
        if self.fails:
            raise RuntimeError(self.fails)
        self.calls.append({"a": a, "circuits": circuits, "code": code, "template": template})
        return {"run_id": f"run-{len(self.calls)}", "status": "waiting"}


def run_of(folder, backend="ibm_kingston", **sets):
    given = parse_sets([f"{k}={v}" for k, v in sets.items()])
    return analyze(load(folder / "rabi.qwl.yaml", sets=given, backend=backend)), dict(given)


@pytest.fixture
def approved(folder, home, person):
    path = written(folder)
    return templates.approve(path, templates.plan(path)["code"])


def test_a_run_under_a_template_is_handed_its_approved_circuits_and_held_to_the_budget(folder, approved, home):
    code, starts = approved["code"], Starts()
    a, given = run_of(folder, rounds=3, shots=500, angle=1.2)
    assert templates.submit(code, a, given, starts)["run_id"] == "run-1"
    (call,) = starts.calls
    combination = approved["combinations"][templates.key({"rounds": 3})]
    assert call["code"] == code and call["circuits"]["sha256"] == combination["sha256"]
    assert call["circuits"]["file"].endswith(combination["file"]) and call["circuits"]["digests"] == combination["circuits"]
    assert call["a"].doc["target"]["max_execution_time"] == 20                     # the per-run budget, on the job
    assert call["template"]["reserved_seconds"] == 20 and call["template"]["inputs"] == given
    events = [line["event"] for line in templates.show(code)["ledger"]]
    assert events == ["approved", "reserved", "started"]
    assert templates.spent(home / "templates" / code) == {"day": templates._today().isoformat(), "runs": 1,
                                                          "seconds": 20}


@pytest.mark.parametrize("sets, check, said", [
    ({"basis": "z"}, 4, "input 'basis' is fixed by the template"),
    ({"shots": 5}, 4, "input 'shots' = 5 is outside its rule"),
    ({"rounds": 4}, 4, "input 'rounds' = 4 is outside its rule"),
])
def test_a_run_outside_the_template_is_refused_before_anything_is_sent(folder, approved, sets, check, said):
    starts = Starts()
    a, given = run_of(folder, **sets)
    with pytest.raises(templates.Refused, match=f"check {check}") as refused:
        templates.submit(approved["code"], a, given, starts)
    assert said in str(refused.value) and starts.calls == []
    assert templates.show(approved["code"])["ledger"][-1]["event"] == "refused"


def test_each_check_of_a_template_run(folder, approved, home, monkeypatch):
    code, starts = approved["code"], Starts()
    a, given = run_of(folder, backend="ibm_torino")
    with pytest.raises(templates.Refused, match="check 3.*the template allows ibm_kingston, ibm_fez"):
        templates.submit(code, a, given, starts)
    (folder / "rabi.qwl.yaml").write_text(WORKLOAD.replace("angle: 0.5", "angle: 9.0"))   # templated: same code
    a, given = run_of(folder)
    with pytest.raises(templates.Refused, match="check 4.*input 'angle' would be 9.0"):
        templates.submit(code, a, given, starts)
    (folder / "rabi.qwl.yaml").write_text(WORKLOAD.replace("basis: x", "basis: z"))       # fixed: not covered
    a, given = run_of(folder)
    with pytest.raises(templates.Refused, match="check 2.*not the one the template covers"):
        templates.submit(code, a, given, starts)
    (folder / "rabi.qwl.yaml").write_text(WORKLOAD)
    saved = home / "templates" / code / approved["combinations"][templates.key({"rounds": 2})]["file"]
    saved.write_bytes(saved.read_bytes() + b"x")
    a, given = run_of(folder)
    with pytest.raises(templates.Refused, match="check 5.*not the ones that were approved"):
        templates.submit(code, a, given, starts)
    templates.revoke(code)
    with pytest.raises(templates.Refused, match=f"check 1.*template {code} is revoked"):
        templates.submit(code, a, given, starts)
    assert starts.calls == []
    checks = [line.get("check") for line in templates.show(code)["ledger"] if line["event"] == "refused"]
    assert checks == [3, 4, 2, 5, 1]



def test_a_template_may_allow_any_machine_and_its_code_says_so(folder):
    listed = planned(folder)
    found = planned(folder, backends="any")
    assert found["valid"], found["errors"]
    assert found["backends"] == "any"
    assert found["code"] != listed["code"] and planned(folder, backends="any")["code"] == found["code"]
    assert found["circuits"] == listed["circuits"]                 # the same circuits: none is built for a machine
    with pytest.raises(QwlError, match="backends"):
        planned(folder, backends="all")


@pytest.fixture
def any_machine(folder, home, person):
    path = folder / "rabi.template.yaml"
    path.write_text(json.dumps(template(backends="any")))
    return templates.approve(path, templates.plan(path)["code"])


def test_a_run_under_any_machine_names_the_one_it_uses(folder, any_machine, home):
    code, starts = any_machine["code"], Starts()
    for machine in ("ibm_torino", "ibm_marrakesh"):                # machines no list named
        a, given = run_of(folder, backend=machine, shots=500)
        templates.submit(code, a, given, starts)
    assert [c["a"].doc["target"]["backend"] for c in starts.calls] == ["ibm_torino", "ibm_marrakesh"]
    for machine in ("least_busy", templates.NOMINAL):              # not machines
        a, given = run_of(folder, backend=machine)
        with pytest.raises(templates.Refused, match="check 3.*names the one it uses"):
            templates.submit(code, a, given, starts)
    a = analyze(load(folder / "rabi.qwl.yaml", simulator="aer"))   # no machine at all
    with pytest.raises(templates.Refused, match="check 3"):
        templates.submit(code, a, {}, starts)
    with pytest.raises(QwlError, match="allows any machine the account can use: name the one"):
        templates.workload_of(code, {}, None)
    assert len(starts.calls) == 2
    assert [line.get("backend") for line in templates.show(code)["ledger"] if line["event"] == "started"] \
        == ["ibm_torino", "ibm_marrakesh"]


def test_qwl_template_list_says_any_machine(any_machine, capsys):
    assert cli.main(["template", "list"]) == 0
    assert "on any machine the account can use" in capsys.readouterr().out

@pytest.mark.parametrize("text", [
    WORKLOAD.replace('shots: "${inputs.shots}"', "shots: 100000"),          # a fixed value, past the rule for it
    WORKLOAD.replace("outputs:", "outputs:\n  extra: ${inputs.shots}"),     # any other change to the document
])
def test_a_run_is_refused_unless_its_document_is_the_templates_workload(folder, approved, home, text):
    """Found while adding the MCP side: the checks covered the template's own workload file, not the document of
    the run, so another document, with 100000 shots written into its task, was submitted with approved circuits."""
    (folder / "other").mkdir()
    (folder / "other" / "rabi.qwl.yaml").write_text(text)
    starts = Starts()
    a = analyze(load(folder / "other" / "rabi.qwl.yaml", backend="ibm_kingston"))
    with pytest.raises(templates.Refused, match="check 2.*not the template's workload"):
        templates.submit(approved["code"], a, {}, starts)
    assert starts.calls == [] and templates.show(approved["code"])["ledger"][-1]["check"] == 2
    a, given = run_of(folder, shots=500)                           # the template's own workload is still taken
    templates.submit(approved["code"], a, given, starts)
    assert len(starts.calls) == 1


INVOKING = WORKLOAD.replace("outputs:", "  solve:\n    invoke: kipu-quantum/iskay-quantum-optimizer\n"
                                       "    args: {problem: {}, problem_type: binary, backend_name: x}\noutputs:")


def test_a_workload_that_calls_an_ibm_function_cannot_run_under_a_template(folder, home, person, monkeypatch):
    """Found while starting part 6: an invoke task was not counted as QPU work, so a template for a workload with
    one was approved and its run, Function call included, was submitted. The Function's QPU time is outside the
    per-job cap and the ledger."""
    (folder / "rabi.qwl.yaml").write_text(INVOKING)
    path = written(folder)
    found = templates.plan(path)
    assert not found["valid"] and "code" not in found
    assert [e for e in found["errors"] if "invoke" in e] == [
        ("tasks.solve: an invoke task calls an IBM Function, which uses QPU time that a template can neither cap "
         "nor count; a workload with one cannot be run under a template")]
    with monkeypatch.context() as before:                    # a template approved before the plan said so
        before.setattr(templates, "uncovered", lambda a: [])
        record = templates.approve(path, templates.plan(path)["code"])
    a, given = run_of(folder)
    starts = Starts()
    with pytest.raises(templates.Refused, match="check 6.*task solve calls an IBM Function"):
        templates.submit(record["code"], a, given, starts)
    assert starts.calls == []


def test_the_jobs_of_a_run_share_its_budget(folder, home, person):
    (folder / "rabi.qwl.yaml").write_text(WORKLOAD.replace("outputs:", "  again:\n    sample: turn\n"
                                                           "    bind: {theta: 0.1}\n    shots: 10\noutputs:"))
    path = written(folder)
    found = templates.plan(path)
    assert found["jobs"] == 2 and found["per_job"] == 10
    record = templates.approve(path, found["code"])
    a, given = run_of(folder)
    starts = Starts()
    templates.submit(record["code"], a, given, starts)
    (run,) = starts.calls
    assert run["a"].doc["target"]["max_execution_time"] == 10 and run["a"].job_limit == 2
    assert run["template"]["reserved_seconds"] == 20


LOOPS = """
qwl: "0.3"
name: loops
inputs:
  rounds: 2
  shots: 100
target: {mode: session, max_time: 1h}
circuits:
  turn:
    qubits: 1
    parameters: [theta]
    ops:
      - ry(theta): 0
      - measure_all
observables:
  z: {paulis: {Z: 1.0}}
tasks:
  outer:
    repeat:
      look: {sample: turn, bind: {theta: 0.3}, shots: "${inputs.shots}"}
      best:
        minimize: z
        circuit: turn
        initial: [0.1]
        optimizer: {method: COBYLA, max_iterations: 5}
    max_iterations: ${inputs.rounds}
outputs:
  energy: ${tasks.best.value}
"""


def loops_template(folder, **change):
    (folder / "loops.qwl.yaml").write_text(change.pop("text", LOOPS))
    t = template(workload="loops.qwl.yaml", inputs={"rounds": {"type": "integer", "min": 1, "max": 4},
                                                     "shots": {"type": "integer", "min": 10, "max": 1000}},
                 budget={"per_run_seconds": 240, "per_day_seconds": 2400})
    t.update(change)
    path = folder / "loops.template.yaml"
    path.write_text(json.dumps(t))
    return path


def test_loops_and_sessions_are_held_to_the_worst_case_of_their_bounds(folder, home, person):
    path = loops_template(folder)
    found = templates.plan(path)
    assert found["valid"], found["errors"]
    assert found["jobs"] == 4 * (1 + 5) and found["per_job"] == 10 and found["mode"] == "session"
    record = templates.approve(path, found["code"])
    given = parse_sets(["rounds=2"])
    a = analyze(load(folder / "loops.qwl.yaml", sets=given, backend="ibm_kingston"))
    starts = Starts()
    templates.submit(record["code"], a, dict(given), starts)
    (run,) = starts.calls
    target = run["a"].doc["target"]                          # this run's own bound: 2 rounds of 1 + 5 jobs
    assert run["a"].job_limit == 12 and target["max_execution_time"] == 20 and target["max_time"] == 240


@pytest.mark.parametrize("change, said", [
    (lambda text: text.replace("optimizer: {method: COBYLA, max_iterations: 5}", "optimizer: {method: COBYLA}"),
     "tasks.best: a minimize under a template needs optimizer.max_iterations"),
    (lambda text: text.replace("max_iterations: ${inputs.rounds}", "max_iterations: ${tasks.look.counts}"),
     "tasks.outer: a repeat under a template needs max_iterations as a number or an input"),
])
def test_a_loop_without_a_bound_cannot_run_under_a_template(folder, home, change, said):
    found = templates.plan(loops_template(folder, text=change(LOOPS)))
    assert not found["valid"] and any(e.startswith(said) for e in found["errors"])


def test_a_budget_too_small_for_every_job_to_get_a_second_is_refused(folder):
    path = loops_template(folder, budget={"per_run_seconds": 20, "per_day_seconds": 2400})
    found = templates.plan(path)
    assert not found["valid"] and any("a run can submit up to 24 jobs, and per_run_seconds 20 leaves each less "
                                      "than a second" in e for e in found["errors"])


def test_the_script_of_a_template_run_submits_no_more_jobs_than_it_was_held_to(folder, tmp_path, monkeypatch):
    import importlib.util

    from qwl.codegen import generate

    if importlib.util.find_spec("qiskit_ibm_runtime") is None or importlib.util.find_spec("scipy") is None:
        pytest.skip("qiskit-ibm-runtime and scipy not installed")
    loops_template(folder)
    a = analyze(load(folder / "loops.qwl.yaml", backend="ibm_kingston"))
    templates.hold_to(a, 240, 20, 12)
    text = generate(a)
    assert "JOB_LIMIT = 12" in text and "    _one_more_job('look')" in text
    assert "(_one_more_job('best'), _Metered('best', estimator.run(" in text
    assert "lambda job_id: _Metered('best', _service().job(job_id), _loop)" in text
    script = tmp_path / "loops_script.py"
    script.write_text(text)
    spec = importlib.util.spec_from_file_location("loops_script", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.STATE_DIR = tmp_path / "state"
    mod.STATE_DIR.mkdir()
    events = mod.STATE_DIR / "events.jsonl"
    events.write_text("".join(json.dumps({"event": "job_submitted", "job_id": f"j{n}"}) + "\n" for n in range(11)))
    mod._one_more_job("best")                                          # the twelfth
    events.write_text(events.read_text() + json.dumps({"event": "job_submitted", "job_id": "j11"}) + "\n")
    with pytest.raises(RuntimeError, match="task best: not submitted: this run has submitted 12 job"):
        mod._one_more_job("best")
    events.write_text("")
    (mod.STATE_DIR / "template-stopped").write_text("its approval template abc is revoked, so no further job ...")
    with pytest.raises(RuntimeError, match="task best: not submitted: its approval template abc is revoked"):
        mod._one_more_job("best")
    monkeypatch.setattr(mod.time, "sleep", lambda seconds: None)
    job = mod._Metered("best", Charged(seconds=1.5))
    assert job.result() == "the result" and mod._job_id(job) == "job-1"
    assert usage_events(mod)[-1] == {"task": "best", "job_id": "job-1", "status": "completed", "seconds": 1.5}
    plain = analyze(load(folder / "loops.qwl.yaml", backend="ibm_kingston"))
    assert "JOB_LIMIT" not in generate(plain) and "_one_more_job" not in generate(plain)   # only under a template


def test_the_days_budget_is_reserved_and_held(folder, home, person):
    path = folder / "rabi.template.yaml"
    path.write_text(json.dumps(template(budget={"per_run_seconds": 20, "per_day_seconds": 50, "per_day_runs": 5})))
    code = templates.approve(path, templates.plan(path)["code"])["code"]
    with pytest.raises(RuntimeError):                                    # a start that fails gives its seconds back
        templates.submit(code, *run_of(folder, angle=0.1), Starts(fails="no account"))
    assert templates.spent(home / "templates" / code)["seconds"] == 0
    starts = Starts()
    for _ in range(2):
        templates.submit(code, *run_of(folder), starts)
    with pytest.raises(templates.Refused, match="check 7.*40 of 50 QPU seconds"):
        templates.submit(code, *run_of(folder), starts)
    assert len(starts.calls) == 2 and templates.spent(home / "templates" / code)["seconds"] == 40


def test_runs_at_once_cannot_overshoot_the_day_together(folder, home, person):
    import threading

    path = folder / "rabi.template.yaml"
    path.write_text(json.dumps(template(budget={"per_run_seconds": 20, "per_day_seconds": 20})))
    record = templates.approve(path, templates.plan(path)["code"])
    folder_of, outcomes = home / "templates" / record["code"], []

    def take():
        try:
            outcomes.append(templates.reserve(folder_of, record, 20))
        except templates.Refused:
            outcomes.append("refused")

    workers = [threading.Thread(target=take) for _ in range(8)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    assert outcomes.count("refused") == 7


def test_qwl_submit_takes_a_template_instead_of_an_approval_code(folder, approved, capsys, monkeypatch):
    starts = Starts()
    monkeypatch.setattr(agent, "start", starts)
    workload = str(folder / "rabi.qwl.yaml")
    base = ["submit", workload, "--backend", "ibm_fez", "--template", approved["code"], "--json"]
    assert cli.main(base + ["--set", "shots=500"]) == 0
    assert json.loads(capsys.readouterr().out)["run_id"] == "run-1"
    assert cli.main(base + ["--approve", "0" * 12]) == 1
    assert "an approval code or a template, not both" in capsys.readouterr().err
    assert cli.main(base + ["--set", "shots=99999"]) == 1
    assert "not submitted (check 4)" in capsys.readouterr().err and len(starts.calls) == 1
    assert cli.main(base + ["--requester", "app"]) == 0                     # who asked, as a service says it
    capsys.readouterr()
    assert starts.calls[-1]["template"]["requester"] == "app"
    assert templates.show(approved["code"])["ledger"][-1]["requester"] == "app"
    assert cli.main(["submit", workload, "--backend", "ibm_fez", "--approve", "0" * 12, "--requester", "app"]) == 1
    assert "given with --template" in capsys.readouterr().err and len(starts.calls) == 2


def test_the_script_of_a_template_run_gets_the_approved_circuits_and_the_cap(folder, approved, home, monkeypatch):
    """Through agent.start as it is: only starting the script is recorded instead of done."""
    import hashlib
    import importlib.util
    import pathlib

    if importlib.util.find_spec("qiskit_ibm_runtime") is None:
        pytest.skip("qiskit-ibm-runtime not installed")
    started = []
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "stand-in-key-for-this-test")
    monkeypatch.setattr(agent, "_launch", lambda run_dir, record, extra: started.append((run_dir, record)) or
                        record.update(pid=None) or (run_dir / "run.json").write_text(json.dumps(record)))
    monkeypatch.setattr(agent, "_settle", lambda pid: None)
    a, given = run_of(folder, rounds=1, shots=300)
    templates.submit(approved["code"], a, given, agent.start)
    (run_dir, record), = started
    combination = approved["combinations"][templates.key({"rounds": 1})]
    kept = pathlib.Path(record["circuits"]["file"])
    assert hashlib.sha256(kept.read_bytes()).hexdigest() == combination["sha256"] == record["circuits"]["sha256"]
    assert record["template"]["code"] == approved["code"] and record["approval_code"] == approved["code"]
    script = (run_dir / "build" / "workload.py").read_text()
    assert "'max_execution_time': 20" in script and "stand-in-key" not in json.dumps(record)


# ----------------------------------------------- part 4: what IBM charged, and settling the ledger with it
def script_of(folder, tmp_path, backend="ibm_kingston"):
    """The generated script of the workload, as a module with a state directory of its own."""
    import importlib.util

    from qwl.codegen import generate

    a, _ = run_of(folder, backend=backend)
    path = tmp_path / f"script_{backend or 'ideal'}.py"
    path.write_text(generate(a))
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.STATE_DIR = tmp_path / f"state_{backend or 'ideal'}"
    return mod, path.read_text()


class Charged:
    """A job at a stand-in for IBM, whose usage IBM is still calculating for the first look."""

    def __init__(self, seconds=7.5, fails=False):
        self.seconds, self.fails, self.looks = seconds, fails, 0

    def job_id(self):
        return "job-1"

    def result(self):
        if self.fails:
            raise RuntimeError("the job failed at IBM")
        return "the result"

    def metrics(self):
        self.looks += 1
        if self.looks < 2:
            return {"usage": {"status": "pending", "qpu_charge_time_seconds": 0}}
        return {"usage": {"status": "completed", "qpu_charge_time_seconds": self.seconds}}


def usage_events(mod):
    path = mod.STATE_DIR / "events.jsonl"
    lines = [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
    return [{k: e[k] for k in ("task", "job_id", "status", "seconds")} for e in lines if e["event"] == "job_usage"]


def test_the_script_records_what_ibm_charged_once_a_jobs_result_is_in(folder, tmp_path, monkeypatch):
    import importlib.util

    if importlib.util.find_spec("qiskit_ibm_runtime") is None:
        pytest.skip("qiskit-ibm-runtime not installed")
    mod, text = script_of(folder, tmp_path)
    assert "result = _used('scan', job, lambda: _result('scan', job), _loop)" in text
    monkeypatch.setattr(mod.time, "sleep", lambda seconds: None)
    assert mod._used("scan", Charged(), Charged().result) == "the result"
    assert usage_events(mod) == [{"task": "scan", "job_id": "job-1", "status": "completed", "seconds": 7.5}]

    failing = Charged(seconds=3.0, fails=True)                   # a job that failed at IBM may still have used time
    with pytest.raises(RuntimeError):
        mod._used("scan", failing, failing.result)
    assert usage_events(mod)[-1]["seconds"] == 3.0

    queued = Charged()                                            # --detach and the job is still queued: nothing to say

    def wait():
        raise mod._Waiting("scan", queued)

    with pytest.raises(mod._Waiting):
        mod._used("scan", queued, wait)
    assert len(usage_events(mod)) == 2 and queued.looks == 0

    monkeypatch.setattr(mod, "USAGE_WAIT", 0)                    # IBM had not finished: no figure, never a zero
    mod._used("scan", Charged(), Charged().result)
    assert usage_events(mod)[-1] == {"task": "scan", "job_id": "job-1", "status": "pending", "seconds": None}


class HeldSession:
    """A session at a stand-in for IBM: open while its jobs run, then closed, with IBM's figure a look later."""

    def __init__(self, sid="s-1", seconds=291.0):
        self.session_id, self.seconds, self.looks, self.closed = sid, seconds, 0, False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True

    def details(self):
        self.looks += 1
        if not self.closed or self.looks < 2:
            return {"state": "active", "usage_time": None}
        return {"state": "closed", "mode": "dedicated", "usage_time": self.seconds, "usage": {"value": 4.84}}


def session_script(tmp_path, monkeypatch, held):
    """The generated script of a workload in mode: session, with Session standing in for IBM's."""
    import importlib.util

    import qiskit_ibm_runtime

    from qwl.codegen import generate

    a = analyze(load(EXAMPLES / "05-vqe.qwl.yaml", backend="ibm_kingston"))
    path = tmp_path / "script_session.py"
    path.write_text(generate(a))
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.STATE_DIR = tmp_path / "state_session"
    monkeypatch.setattr(mod, "_backend", lambda: "ibm_kingston")
    monkeypatch.setattr(mod.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(qiskit_ibm_runtime, "Session", lambda backend, max_time=None: held)
    return mod


def session_events(mod):
    path = mod.STATE_DIR / "events.jsonl"
    lines = [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
    return [{k: e.get(k) for k in ("session_id", "seconds", "resource_units")} for e in lines
            if e["event"] == "session_usage"]


def test_a_session_records_what_ibm_charged_for_it_once_it_has_closed(tmp_path, monkeypatch):
    import importlib.util

    if importlib.util.find_spec("qiskit_ibm_runtime") is None:
        pytest.skip("qiskit-ibm-runtime not installed")
    held = HeldSession()
    mod = session_script(tmp_path, monkeypatch, held)
    with mod._mode() as mode:
        assert mode is held
    assert session_events(mod) == [{"session_id": "s-1", "seconds": 291.0, "resource_units": 4.84}]

    failing = HeldSession(sid="s-2", seconds=40.0)            # a run that fails still used the session's time
    mod = session_script(tmp_path, monkeypatch, failing)
    with pytest.raises(RuntimeError), mod._mode():
        raise RuntimeError("a task failed")
    assert session_events(mod)[-1] == {"session_id": "s-2", "seconds": 40.0, "resource_units": 4.84}

    queued = HeldSession(sid="s-3")                           # --detach stopped at a queued job: not the end yet
    mod = session_script(tmp_path, monkeypatch, queued)
    with pytest.raises(mod._Waiting), mod._mode():
        raise mod._Waiting("search", None)
    assert queued.looks == 0 and len(session_events(mod)) == 2

    monkeypatch.setattr(mod, "USAGE_WAIT", 0)                 # IBM had not finished: no figure, never a zero
    late = HeldSession(sid="s-4")
    mod = session_script(tmp_path, monkeypatch, late)
    monkeypatch.setattr(mod, "USAGE_WAIT", 0)
    with mod._mode():
        pass
    assert session_events(mod)[-1] == {"session_id": "s-4", "seconds": None, "resource_units": None}

    unused = HeldSession(sid=None)                            # no job ran in it: nothing to record
    mod = session_script(tmp_path, monkeypatch, unused)
    with mod._mode():
        pass
    assert len(session_events(mod)) == 3


def test_only_jobs_on_an_ibm_backend_run_from_here_record_usage(folder, tmp_path):
    import importlib.util

    from qwl.codegen import Gen, generate

    if importlib.util.find_spec("qiskit") is None:
        pytest.skip("qiskit not installed")
    a, _ = run_of(folder, backend=None)
    assert a.access != "cloud" and "_used(" not in generate(a)
    hosted, _ = run_of(folder)
    gen = Gen(hosted, managed=True)                     # a managed workflow's entrypoint, and so its approval code,
    assert gen.result(hosted.tasks["scan"]) == "result = job.result()"   # is left as it was


def hosted_run(home, code, reservation, events, status="completed", run_id="r1", expectations=None, mode="job"):
    """A run under the template, as agent.start leaves it and its script records it."""
    run_dir = home / "runs" / run_id
    (run_dir / "state").mkdir(parents=True)
    if expectations is not None:
        (run_dir / "state" / "run.json").write_text(json.dumps({"expectations": expectations}))
    (run_dir / "run.json").write_text(json.dumps({
        "run_id": run_id, "name": "rabi", "backend": "ibm_kingston", "kind": "hardware", "pid": None, "mode": mode,
        "template": {"code": code, "reservation": reservation, "reserved_seconds": 20}}))
    end = {"completed": "run_completed", "failed": "run_failed"}.get(status)
    lines = [{"event": "run_started"}] + events + ([{"event": end}] if end else [])
    (run_dir / "state" / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in lines))
    if status == "completed":
        (run_dir / "state" / "outputs.json").write_text(json.dumps({"histogram": {"0": 100}}))
    return run_id


SUBMITTED = {"event": "job_submitted", "task": "scan", "job_id": "job-1"}


def test_collect_settles_a_template_run_at_the_usage_ibm_reported(approved, home, capsys, monkeypatch):
    from qwl import agent

    code, folder = approved["code"], home / "templates" / approved["code"]
    rid = templates.reserve(folder, approved, 20)
    run = hosted_run(home, code, rid, [SUBMITTED, {"event": "job_usage", "task": "scan", "job_id": "job-1",
                                                   "status": "completed", "seconds": 7.5}])
    assert templates.spent(folder)["seconds"] == 20                         # until collected: the reservation
    out = agent.collect(run)
    assert out["usage"] == {"qpu_seconds": 7.5, "jobs": 1, "not_reported": []}
    assert out["template"] == {"code": code, "reservation": rid, "reserved_seconds": 20, "settled_seconds": 7.5,
                               "state": "active"}
    assert templates.spent(folder) == {"day": templates._today().isoformat(), "runs": 1, "seconds": 7.5}
    agent.collect(run)                                                       # settled once, however often collected
    assert [x["event"] for x in templates.show(code)["ledger"]] == ["approved", "reserved", "settled"]
    assert templates.show(code)["today"]["seconds"] == 7.5

    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: True)
    cli._show_run(out, False)
    shown = capsys.readouterr().out
    assert "QPU usage 7.5 s, as IBM reports it" in shown and f"template {code}: settled at 7.5 s" in shown


@pytest.mark.parametrize("events, status", [
    ([SUBMITTED, {"event": "job_usage", "task": "scan", "job_id": "job-1", "status": "pending", "seconds": None}],
     "completed"),                                        # IBM had not finished calculating the usage
    ([SUBMITTED], "completed"),                           # no figure was recorded at all
    ([], "failed"),                                       # failed before a job was on record: resuming would submit
])
def test_a_run_without_ibms_figure_counts_at_its_reservation(approved, home, events, status):
    from qwl import agent

    code, folder = approved["code"], home / "templates" / approved["code"]
    rid = templates.reserve(folder, approved, 20)
    out = agent.collect(hosted_run(home, code, rid, events, status=status))
    assert out["template"]["settled_seconds"] is None and templates.settled(code, rid) is None
    assert templates.spent(folder)["seconds"] == 20


def test_a_failed_job_is_settled_at_what_ibm_charged_for_it(approved, home):
    from qwl import agent

    code, folder = approved["code"], home / "templates" / approved["code"]
    rid = templates.reserve(folder, approved, 20)
    out = agent.collect(hosted_run(home, code, rid, [SUBMITTED, {"event": "job_usage", "task": "scan", "job_id": "job-1",
                                                                  "status": "completed", "seconds": 2.0}], status="failed"))
    assert out["status"] == "failed" and out["template"]["settled_seconds"] == 2.0


def session_run(seconds_of_session=291.0, sessions=("s-1",), job_session="s-1"):
    """The events of a run in a session: 30 jobs of about 2 s (63 s together), and IBM's figure for the session."""
    events = []
    for i in range(30):
        job = {"task": "scan", "job_id": f"job-{i}"}
        events += [{"event": "job_submitted", **job},
                   {"event": "job_usage", **job, "status": "completed", "seconds": 2.1, "session_id": job_session}]
    for sid in sessions:
        events.append({"event": "session_usage", "session_id": sid, "mode": "dedicated", "state": "closed",
                       "seconds": seconds_of_session})
    return events


def test_a_run_in_a_session_counts_the_time_ibm_charged_for_the_session(approved, home, capsys, monkeypatch):
    """IBM charges a session for the time it holds the machine, not only for its jobs' time. On ibm_kingston on
    2026-12-07, a MaxCut run's 31 jobs reported 63 s together, and its session 291 s (4.84 RUs). QWL reported 63 s,
    and a template's ledger settled at that."""
    from qwl import agent

    code, folder = approved["code"], home / "templates" / approved["code"]
    rid = templates.reserve(folder, approved, 600)
    out = agent.collect(hosted_run(home, code, rid, session_run(), mode="session"))
    assert out["usage"]["qpu_seconds"] == 291.0 and out["usage"]["basis"] == "session"
    assert out["usage"]["jobs_seconds"] == pytest.approx(63.0) and out["usage"]["not_reported"] == []
    assert out["template"]["settled_seconds"] == 291.0 and templates.spent(folder)["seconds"] == 291.0
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: True)
    cli._show_run(out, False)
    assert "QPU usage 291 s for the session (its jobs alone: 63 s), as IBM reports it" in capsys.readouterr().out


@pytest.mark.parametrize("events", [
    session_run(sessions=()),                             # the script recorded no figure for the session
    session_run(seconds_of_session=None),                 # IBM had not finished calculating it
    session_run(sessions=("s-2",)),                       # a session whose jobs ran, with no figure of its own
    session_run(sessions=(), job_session=None),           # a script from before sessions were recorded
], ids=["none", "pending", "another-session", "older-script"])
def test_a_run_in_a_session_without_ibms_figure_for_it_counts_at_its_reservation(approved, home, events):
    from qwl import agent

    code, folder = approved["code"], home / "templates" / approved["code"]
    rid = templates.reserve(folder, approved, 600)
    out = agent.collect(hosted_run(home, code, rid, events, mode="session"))
    assert out["usage"]["not_reported"] and out["template"]["settled_seconds"] is None
    assert templates.spent(folder)["seconds"] == 600


def test_a_stopped_template_run_is_continued_only_while_its_template_covers_it(approved, home, monkeypatch):
    from qwl import agent
    from qwl.agent import ToolError

    code, folder = approved["code"], home / "templates" / approved["code"]
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", True)
    continued = []
    monkeypatch.setattr(agent, "_continue", lambda run_id: continued.append(run_id) or agent._state(run_id))

    stopped = hosted_run(home, code, templates.reserve(folder, approved, 20), [], status="failed", run_id="stopped")
    agent.collect(stopped, resume=True)
    assert continued == ["stopped"]                                         # active, reservation standing: continued

    usage = {"event": "job_usage", "task": "scan", "job_id": "job-1", "status": "completed", "seconds": 2.0}
    done = hosted_run(home, code, templates.reserve(folder, approved, 20), [SUBMITTED, usage], status="failed",
                      run_id="settled")
    agent.collect(done)
    with pytest.raises(ToolError, match="its usage is settled"):
        agent.collect(done, resume=True)

    templates.revoke(code)
    with pytest.raises(ToolError, match=f"its template {code} is revoked"):
        agent.collect(stopped, resume=True)
    assert continued == ["stopped"]


# ---------------------------------------------------------------- part 5: templates through the MCP server
def call(name, **arguments):
    from qwl import mcp_server

    reply = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": name, "arguments": arguments}})["result"]
    return reply["isError"], reply["structuredContent"]


@pytest.fixture
def server(monkeypatch):
    """The switches as a server started without either has them; a test turns on what it needs."""
    from qwl import agent

    monkeypatch.setattr(agent, "ALLOW_SUBMIT", False)
    monkeypatch.setattr(agent, "ALLOW_TEMPLATES", False)
    started = []
    monkeypatch.setattr(agent, "start", lambda a, circuits=None, code=None, template=None: started.append(
        {"a": a, "circuits": circuits, "code": code, "template": template}) or {"run_id": "run-1", "status": "waiting"})
    return agent, started


def test_runs_under_a_template_need_their_own_switch(approved, server, monkeypatch):
    agent, started = server
    asked = {"template": approved["code"], "backend": "ibm_kingston", "inputs": {"shots": 500}}
    failed, out = call("qwl_submit", **asked)
    assert failed and "runs under a template are switched off" in out["error"]
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", True)               # --allow-submit does not turn templates on
    failed, out = call("qwl_submit", **asked)
    assert failed and "qwl mcp --allow-templates" in out["error"] and started == []
    monkeypatch.setattr(agent, "ALLOW_SUBMIT", False)
    monkeypatch.setattr(agent, "ALLOW_TEMPLATES", True)            # nor does --allow-templates allow a plan's code
    failed, out = call("qwl_submit", document=WORKLOAD, backend="ibm_kingston", approval_code="0" * 12)
    assert failed and "submitting to a QPU is switched off" in out["error"] and started == []


def test_an_agent_submits_a_run_the_template_covers(approved, server, monkeypatch):
    agent, started = server
    monkeypatch.setattr(agent, "ALLOW_TEMPLATES", True)
    failed, out = call("qwl_submit", template=approved["code"], backend="ibm_fez",
                       inputs={"rounds": 3, "shots": 700}, requester="ticket 42")
    assert not failed and out == {"run_id": "run-1", "status": "waiting"}
    (run,) = started
    assert run["code"] == approved["code"] and run["a"].doc["target"]["backend"] == "ibm_fez"
    assert run["circuits"]["sha256"] == approved["combinations"][templates.key({"rounds": 3})]["sha256"]
    assert run["template"]["requester"] == "ticket 42" and run["a"].doc["target"]["max_execution_time"] == 20
    assert templates.show(approved["code"])["ledger"][-1] | {"at": None} == {
        "at": None, "event": "started", "reservation": run["template"]["reservation"], "run_id": "run-1",
        "backend": "ibm_fez", "inputs": {"rounds": 3, "shots": 700}, "requester": "ticket 42"}


@pytest.mark.parametrize("arguments, said", [
    ({"inputs": {"shots": 99999}}, "not submitted (check 4): input 'shots' = 99999 is outside its rule"),
    ({"inputs": {"basis": "z"}}, "not submitted (check 4): input 'basis' is fixed by the template"),
    ({"backend": "ibm_torino"}, "not submitted (check 3)"),
    ({"document": WORKLOAD.replace('shots: "${inputs.shots}"', "shots: 100000")},
     "not submitted (check 2): the document of this run is not the template's workload"),
    ({"approval_code": "0" * 12}, "give exactly one of 'approval_code'"),
    ({"template": None}, "give exactly one of 'approval_code'"),
    ({"requester": "x" * 201}, "at most 200 characters"),
])
def test_an_agent_is_told_which_check_refused_its_run(approved, server, monkeypatch, arguments, said):
    agent, started = server
    monkeypatch.setattr(agent, "ALLOW_TEMPLATES", True)
    asked = {"template": approved["code"], "backend": "ibm_kingston", **arguments}
    failed, out = call("qwl_submit", **{k: v for k, v in asked.items() if v is not None})
    assert failed and said in out["error"] and started == []


def test_qwl_templates_lists_what_an_agent_may_run_and_changes_nothing(approved, server, home, monkeypatch):
    from qwl import mcp_server

    agent, _ = server
    folder = home / "templates" / approved["code"]
    templates.reserve(folder, approved, 20)
    before = (folder / "ledger.jsonl").read_text()
    failed, out = call("qwl_templates")
    assert not failed and out["enabled"] is False
    (listed,) = out["templates"]
    assert listed["code"] == approved["code"] and listed["state"] == "active"
    assert listed["workload"].endswith("rabi.qwl.yaml") and listed["backends"] == ["ibm_kingston", "ibm_fez"]
    assert listed["inputs"]["rounds"] == {"kind": "structural", "rule": {"one_of": [1, 2, 3]}}
    assert listed["today"]["seconds"] == 20 and listed["left_today"] == {"seconds": 580}
    assert (folder / "ledger.jsonl").read_text() == before
    tool = next(t for t in mcp_server._listing() if t["name"] == "qwl_templates")
    assert tool["annotations"]["readOnlyHint"] is True
    monkeypatch.setattr(agent, "ALLOW_TEMPLATES", True)
    assert call("qwl_templates")[1]["enabled"] is True and call("qwl_status")[1]["templates_enabled"] is True
    assert not any(word in t["name"] for t in mcp_server._listing() for word in ("approve", "revoke"))


def test_a_template_run_is_collected_on_a_server_that_allows_templates_only(approved, server, home, monkeypatch):
    agent, _ = server
    monkeypatch.setattr(agent, "ALLOW_TEMPLATES", True)
    continued = []
    monkeypatch.setattr(agent, "_continue", lambda run_id: continued.append(run_id) or agent._state(run_id))
    waiting = {"event": "run_waiting", "task": "scan", "job_id": "job-1", "job_status": "QUEUED"}
    code, folder = approved["code"], home / "templates" / approved["code"]
    run = hosted_run(home, code, templates.reserve(folder, approved, 20), [SUBMITTED, waiting], status="waiting")
    agent.collect(run)
    assert continued == [run]                                     # its job is looked at and fetched
    other = hosted_run(home, code, "none", [SUBMITTED, waiting], status="waiting", run_id="by-code")
    record = json.loads((home / "runs" / other / "run.json").read_text())
    record.pop("template")
    (home / "runs" / other / "run.json").write_text(json.dumps(record))
    assert "submitting is switched off" in agent.collect(other)["note"] and continued == [run]


def test_qwl_mcp_allow_templates_turns_on_templates_and_nothing_else(tmp_path):
    import subprocess
    import sys

    proc = subprocess.Popen([sys.executable, "-m", "qwl.cli", "mcp", "--allow-templates", "--home", str(tmp_path / "h")],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    asked = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "qwl_status", "arguments": {}}}
    out, err = proc.communicate(json.dumps(asked) + "\n", timeout=60)
    status = json.loads(out)["result"]["structuredContent"]
    assert status["templates_enabled"] is True and status["submit_enabled"] is False
    assert "QPU submission disabled; runs under templates ENABLED" in err


# ------------------------------------------------- part 6: the expectations breaker, and resuming a template
EXPECTING = WORKLOAD + """
expect:
  - name: mostly_zero
    value: ${tasks.scan.counts}
    only_keys: ["0"]
    tolerance: 0.5
"""


def judged(passed):
    return [{"name": "mostly_zero", "expect": "only 0", "status": "passed" if passed else "failed"}]


def collected(agent, home, approved, n, passed):
    code, folder = approved["code"], home / "templates" / approved["code"]
    run = hosted_run(home, code, templates.reserve(folder, approved, 20), [SUBMITTED], run_id=f"run-{n}",
                     expectations=judged(passed))
    return agent.collect(run)


def test_three_runs_in_a_row_that_fail_their_expectations_suspend_the_template(approved, home, monkeypatch):
    from qwl import agent

    code = approved["code"]
    for n, passed in enumerate([False, False, True, False, False]):          # a pass in between starts again
        out = collected(agent, home, approved, n, passed)
        assert out["template"]["state"] == "active"
    agent.collect("run-4")                                                   # judged once, however often collected
    out = collected(agent, home, approved, 5, False)
    assert out["template"]["state"] == "suspended" and templates.listed()[0]["state"] == "suspended"
    ledger = templates.show(code)["ledger"]
    assert [x["passed"] for x in ledger if x["event"] == "judged"] == [False, False, True, False, False, False]
    assert ledger[-1]["event"] == "suspended" and ledger[-2]["failed"] == ["mostly_zero"]
    a, given = run_of(home.parent)
    with pytest.raises(templates.Refused, match=f"check 1.*suspended.*qwl template resume {code}"):
        templates.submit(code, a, given, Starts())


def test_a_person_at_a_terminal_resumes_a_suspended_template(approved, home, capsys, monkeypatch):
    from qwl import agent

    code = approved["code"]
    with pytest.raises(QwlError, match="is active, not suspended"):
        templates.resume(code, code)
    for n in range(3):
        collected(agent, home, approved, n, False)
    monkeypatch.setattr(templates, "at_terminal", lambda: False)
    with pytest.raises(QwlError, match="takes a person at a terminal"):
        cli_run(["template", "resume", code])
    with pytest.raises(QwlError, match="takes a person at a terminal"):
        templates.resume(code, code)
    monkeypatch.setattr(templates, "at_terminal", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "not the code")
    assert cli.main(["template", "resume", code]) == 1
    assert templates.show(code)["state"] == "suspended" and "not resumed" in capsys.readouterr().err
    monkeypatch.setattr("builtins.input", lambda prompt: code)
    assert cli.main(["template", "resume", code]) == 0
    shown = capsys.readouterr().out
    assert "run run-2: failed mostly_zero" in shown and f"template {code} is active again" in shown
    assert templates.show(code)["ledger"][-1]["event"] == "resumed"
    assert collected(agent, home, approved, 3, False)["template"]["state"] == "active"   # counted afresh


def cli_run(argv):
    """cli.main, with its QwlError let through, for a test that wants the message."""
    from qwl import cli as qcli

    code = qcli.main(argv)
    if code:
        raise QwlError("takes a person at a terminal")
    return code


def test_a_template_is_not_planned_for_a_workload_that_fails_its_expectations(folder, home):
    from qwl.codegen import document_id

    (folder / "rabi.qwl.yaml").write_text(EXPECTING)
    a = analyze(load(folder / "rabi.qwl.yaml", backend="ibm_kingston"))
    path = written(folder)
    assert any("No finished simulator run" in n for n in templates.plan(path)["notes"])
    simulated = home / "runs" / "sim-1" / "state"
    simulated.mkdir(parents=True)
    record = {"run_id": "sim-1", "document": document_id(a), "status": "completed", "target": {"kind": "ideal"},
              "finished": "2026-12-06T10:00:00", "expectations": judged(False)}
    (simulated / "run.json").write_text(json.dumps(record))
    found = templates.plan(path)
    assert not found["valid"] and "code" not in found
    assert any(e.startswith("expect: The latest simulator run of this document (sim-1") and "FAILED 1" in e and
               "A template is a standing approval" in e for e in found["errors"])
    (simulated / "run.json").write_text(json.dumps({**record, "expectations": judged(True)}))
    assert templates.plan(path)["valid"]


def test_a_run_under_a_template_that_has_ended_is_collected_and_submits_nothing_more(approved, home, monkeypatch):
    from qwl import agent

    monkeypatch.setattr(agent, "ALLOW_SUBMIT", True)
    continued = []
    monkeypatch.setattr(agent, "_continue", lambda run_id: continued.append(run_id) or agent._state(run_id))
    waiting = {"event": "run_waiting", "task": "scan", "job_id": "job-1", "job_status": "QUEUED"}
    code, folder = approved["code"], home / "templates" / approved["code"]
    run = hosted_run(home, code, templates.reserve(folder, approved, 20), [SUBMITTED, waiting], status="waiting")
    stopped = home / "runs" / run / "state" / "template-stopped"
    agent.collect(run)
    assert continued == [run] and not stopped.exists()
    templates.revoke(code)
    agent.collect(run)                                  # its result is still fetched; its script submits no more
    assert continued == [run, run]
    assert stopped.read_text() == f"its approval template {code} is revoked, so no further job is submitted under it"


# ------------------------------------------------- part 6: revoke --cancel stops the runs still going
class AtIbm:
    """A job at a stand-in for IBM that can be cancelled."""

    def __init__(self, job_id, final=False, session=None):
        self.id, self.final, self.session_id, self.cancelled = job_id, final, session, False

    def in_final_state(self):
        return self.final

    def cancel(self):
        self.cancelled = True


class Service:
    def __init__(self, *jobs):
        self.jobs = {j.id: j for j in jobs}

    def job(self, job_id):
        if job_id not in self.jobs:
            raise LookupError(f"no job {job_id}")
        return self.jobs[job_id]


def test_cancelling_a_run_cancels_its_unfinished_jobs_and_closes_its_session(tmp_path):
    from qwl import cancel

    (tmp_path / "state").mkdir()
    ids = ["j1", "j2", "j1", "j3"]
    (tmp_path / "state" / "events.jsonl").write_text(
        "".join(json.dumps({"event": "job_submitted", "job_id": j}) + "\n" for j in ids) + "cut sho")
    assert cancel.recorded_jobs(tmp_path / "state") == ["j1", "j2", "j3"]
    running, done = AtIbm("j1", session="s1"), AtIbm("j2", final=True, session="s1")
    closed = []

    class Session:
        def __init__(self, sid):
            self.sid = sid

        def cancel(self):
            closed.append(self.sid)

    out = cancel.cancel(tmp_path, service=Service(running, done), session_from_id=lambda sid, service: Session(sid))
    assert out == {"cancelled": ["j1"], "finished": ["j2"], "sessions": ["s1"],
                   "failed": {"j3": "LookupError: no job j3"}}
    assert running.cancelled and not done.cancelled and closed == ["s1"]


def test_qwl_cancel_uses_the_runs_own_script_for_ibms_service(tmp_path):
    import subprocess
    import sys

    (tmp_path / "build").mkdir()
    (tmp_path / "state").mkdir()
    (tmp_path / "build" / "workload.py").write_text(
        "class _Job:\n"
        "    session_id = None\n"
        "    def in_final_state(self):\n        return False\n"
        "    def cancel(self):\n        open(STATE_DIR / 'cancelled', 'a').write('x')\n"
        "class _Svc:\n    def job(self, job_id):\n        return _Job()\n"
        "STATE_DIR = None\n"
        "def _service():\n    return _Svc()\n")
    (tmp_path / "state" / "events.jsonl").write_text(json.dumps({"event": "job_submitted", "job_id": "j9"}) + "\n")
    proc = subprocess.run([sys.executable, "-m", "qwl.cancel", str(tmp_path)], capture_output=True, text=True,
                          timeout=120, check=False)
    assert json.loads(proc.stdout.splitlines()[-1]) == {"cancel": {"cancelled": ["j9"], "finished": [],
                                                                   "sessions": [], "failed": {}}}
    assert (tmp_path / "state" / "cancelled").read_text() == "x"


def test_revoke_cancel_stops_the_runs_still_going_under_a_template(approved, home, capsys, monkeypatch):
    from qwl import agent

    code, folder = approved["code"], home / "templates" / approved["code"]
    waiting = {"event": "run_waiting", "task": "scan", "job_id": "job-1", "job_status": "QUEUED"}
    runs = {}
    for name, events, status in [("going", [SUBMITTED, waiting], "waiting"), ("done", [SUBMITTED], "completed")]:
        rid = templates.reserve(folder, approved, 20)
        runs[name] = hosted_run(home, code, rid, events, status=status, run_id=name)
        templates._ledger(folder, event="started", reservation=rid, run_id=name)
    asked = []
    monkeypatch.setattr(agent, "_cancel_at_ibm", lambda run_dir: asked.append(run_dir.name) or
                        {"cancelled": ["job-1"], "finished": [], "sessions": [], "failed": {}})
    with pytest.raises(agent.ToolError, match="is active: revoke it before cancelling"):
        agent.cancel_template_runs(code)
    assert cli.main(["template", "revoke", code, "--cancel"]) == 0
    shown = capsys.readouterr().out
    assert f"template {code} (rabi-service) is revoked" in shown and "run going: 1 job(s) cancelled" in shown
    assert asked == ["going"]                                           # the completed run is left alone
    assert (home / "runs" / "going" / "state" / "template-stopped").exists()
    line = templates.show(code)["ledger"][-1]
    assert line["event"] == "cancelled" and line["run_id"] == "going" and line["cancelled"] == ["job-1"]
    assert cli.main(["template", "revoke", code, "--cancel"]) == 0        # again, for a template already revoked
    assert asked == ["going", "going"]


def test_only_the_runs_own_script_is_ever_stopped(tmp_path):
    import os

    from qwl import agent

    assert agent._stop_process(tmp_path, os.getpid()) is False          # this test process is not that script
    assert agent._stop_process(tmp_path, None) is False


def test_the_example_template_plans_and_its_runs_outside_it_are_refused(tmp_path, home, person, capsys):
    """examples/sweep.template.yaml, as HANDOFF.md has a person try it: the plan, then runs it refuses."""
    import pathlib
    import shutil

    examples = pathlib.Path(__file__).resolve().parents[1] / "examples"
    shutil.copy(examples / "02-sweep.qwl.yaml", tmp_path / "02-sweep.qwl.yaml")
    text = (examples / "sweep.template.yaml").read_text()
    path = tmp_path / "sweep.template.yaml"
    path.write_text(text.replace('expires: "2027-02-28"', f'expires: "{ahead(30)}"'))   # the file's date ages
    found = templates.plan(path)
    assert found["valid"], found["errors"]
    assert found["jobs"] == 1 and found["per_job"] == 30 and [i["name"] for i in found["inputs"]] == ["points"]
    code = templates.approve(path, found["code"])["code"]
    workload = str(tmp_path / "02-sweep.qwl.yaml")
    for args, check in [(["--backend", "ibm_kingston", "--set", "points=20"], 4),
                        (["--backend", "ibm_torino", "--set", "points=4"], 3)]:
        assert cli.main(["submit", workload, "--template", code, *args]) == 1
        assert f"not submitted (check {check})" in capsys.readouterr().err
    assert [x.get("check") for x in templates.show(code)["ledger"] if x["event"] == "refused"] == [4, 3]


# ------------------------------------------------------------------ 'any': a run input of any value the workload takes
SHAPES = """
qwl: "0.3"
name: shapes
inputs:
  edges: {type: list, default: [[0, 1], [1, 2]]}
  label: plain
  shots: 100
circuits:
  pair:
    qubits: 2
    ops: [{h: 0}, {cx: [0, 1]}, measure_all]
tasks:
  look: {sample: pair, shots: "${inputs.shots}"}
  said: {compute: {python: "json:dumps"}, args: {obj: {edges: "${inputs.edges}", label: "${inputs.label}"}}}
outputs:
  said: ${tasks.said.result}
  counts: ${tasks.look.counts}
"""


def shapes_template(folder, text=SHAPES, **inputs):
    (folder / "shapes.qwl.yaml").write_text(text)
    path = folder / "shapes.template.yaml"
    path.write_text(json.dumps(template(workload="shapes.qwl.yaml",
                                        inputs=inputs or {"edges": "any", "label": "any", "shots": "any"})))
    return path


def shapes_run(folder, **sets):
    given = parse_sets([f"{k}={v}" for k, v in sets.items()])
    return analyze(load(folder / "shapes.qwl.yaml", sets=given, backend="ibm_kingston")), dict(given)


def test_a_run_input_may_take_any_value_the_workload_accepts(folder, home, person, capsys):
    path = shapes_template(folder)
    found = templates.plan(path)
    assert found["valid"], found["errors"]
    assert {i["name"]: (i["kind"], i["rule"]) for i in found["inputs"]} == {
        "edges": ("run", "any"), "label": ("run", "any"), "shots": ("run", "any")}
    assert cli.main(["template", "plan", str(path)]) == 0
    assert "edges        any value the workload accepts" in capsys.readouterr().out
    code = templates.approve(path, found["code"])["code"]
    starts = Starts()                       # a graph no list could have named, and text that looks like a reference
    a, given = shapes_run(folder, edges="[[0, 3, 2.5], [3, 7], [7, 0]]", label="${env.QISKIT_IBM_TOKEN}")
    templates.submit(code, a, given, starts)
    (run,) = starts.calls
    assert templates._effective(run["a"].doc, "edges") == [[0, 3, 2.5], [3, 7], [7, 0]]
    assert templates._effective(run["a"].doc, "label") == "${env.QISKIT_IBM_TOKEN}"     # text, never resolved


def test_a_value_the_workload_refuses_is_refused_with_its_reasons(folder, home, person):
    path = shapes_template(folder)
    code = templates.approve(path, templates.plan(path)["code"])["code"]
    starts = Starts()
    a, given = shapes_run(folder, edges="not a list")
    with pytest.raises(templates.Refused, match="check 4") as refused:
        templates.submit(code, a, given, starts)
    assert "the workload refuses this run's inputs" in str(refused.value)
    assert "inputs.edges: 'not a list' is not a list" in str(refused.value) and starts.calls == []


def test_any_value_is_still_held_to_the_budget(folder, home, person):
    path = shapes_template(folder)
    code = templates.approve(path, templates.plan(path)["code"])["code"]
    starts = Starts()
    a, given = shapes_run(folder, shots=10 ** 9)
    templates.submit(code, a, given, starts)
    (run,) = starts.calls
    assert run["a"].doc["target"]["max_execution_time"] == 20 and run["a"].job_limit == 1
    assert templates.spent(home / "templates" / code)["seconds"] == 20


LAUNCHES = SHAPES.replace("  said: {compute:", "  run: {launch: [echo, \"${inputs.label}\"]}\n  said: {compute:")
FILES = SHAPES.replace("  shots: 100\n", "  shots: 100\n  path: h.json\n").replace(
    "tasks:\n", "observables:\n  h: {file: \"${inputs.path}\"}\ntasks:\n  e: {estimate: bare, observables: h}\n").replace(
    "measure_all]", "measure_all]\n  bare: {qubits: 2, ops: [{h: 0}]}")


@pytest.mark.parametrize("make, inputs, said", [
    (lambda folder: shapes_template(folder, text=SHAPES.replace("qubits: 2\n", "qubits: ${inputs.shots}\n")),
     {"shots": "any"}, "inputs.shots: 'any' is for an input that only feeds the tasks; this one changes the circuits"),
    (lambda folder: loops_template(folder, inputs={"rounds": "any"}),
     None, "inputs.rounds: 'any' is not allowed here: it bounds the loop of tasks.outer"),
    (lambda folder: loops_template(folder, text=LOOPS.replace("max_iterations: 5}", "max_iterations: 5, options: {maxiter: \"${inputs.shots}\"}}"),
                                   inputs={"shots": "any"}),
     None, "inputs.shots: 'any' is not allowed here: it bounds the evaluations of tasks.best"),
    (lambda folder: shapes_template(folder, text=LAUNCHES), {"label": "any"},
     "inputs.label: 'any' is not allowed here: it is part of the command or environment of the program tasks.run"),
    (lambda folder: (folder / "h.json").write_text('{"num_qubits": 2, "terms": [["ZZ", [0, 1], 1.0]]}')
     and shapes_template(folder, text=FILES), {"path": "any"},
     "inputs.path: 'any' is not allowed here: it names the file of observables.h"),
])
def test_any_is_refused_where_the_template_could_no_longer_say_what_a_run_does(folder, make, inputs, said):
    path = make(folder)
    if inputs:
        t = json.loads(path.read_text())
        t["inputs"] = inputs
        path.write_text(json.dumps(t))
    found = templates.plan(path)
    assert not found["valid"] and any(e.startswith(said) for e in found["errors"]), found["errors"]
    assert "code" not in found


def test_a_template_rule_is_any_or_a_rule_with_its_fields(folder):
    path = shapes_template(folder, edges="all")
    with pytest.raises(QwlError):
        templates.plan(path)
