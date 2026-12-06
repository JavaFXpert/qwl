"""Approval templates, part 1: the template file, its checks, and the plan with its code. Nothing is approved
and nothing is submitted here; nothing contacts IBM (conftest blocks the network)."""

import datetime
import json

import pytest

from qwl import cli, templates
from qwl.loader import QwlError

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
