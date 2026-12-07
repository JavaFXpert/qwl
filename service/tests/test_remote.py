"""service/remote/qwl_remote.py against the service, served over HTTP on this machine: simulations are real, IBM is
stood in, and the keys come from the environment or from a stand-in for the Keychain. No key is ever printed."""

import datetime
import hashlib
import importlib.util
import json
import pathlib
import threading
import types

import pytest

from test_client import APPROVER, KEY, PENTAGON, finish, hardware, served  # noqa: F401  (fixtures)
from test_service import CHICAGO, WORKLOADS

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("qwl_remote", ROOT / "service" / "remote" / "qwl_remote.py")
remote = importlib.util.module_from_spec(spec)
spec.loader.exec_module(remote)


@pytest.fixture
def service(hardware, monkeypatch):
    """(url, engine), with both keys given to qwl-remote through the environment."""
    url, engine = hardware
    engine.machines.append(CHICAGO)
    monkeypatch.setenv("QWL_URL", url)
    monkeypatch.setenv("QWL_PLANNER_KEY", KEY)
    monkeypatch.setenv("QWL_APPROVER_KEY", APPROVER)
    return url, engine


@pytest.fixture
def person(monkeypatch):
    """A person at a terminal, who types what ``person.types`` holds, in turn."""
    said = types.SimpleNamespace(types=[], asked=[])
    monkeypatch.setattr(remote, "at_terminal", lambda: True)

    def answer(prompt):
        said.asked.append(prompt)
        return said.types.pop(0)

    monkeypatch.setattr("builtins.input", answer)
    return said


def run(capsys, *argv):
    """-> (exit code, what was printed, what was said on stderr)."""
    code = remote.main(list(argv))
    out = capsys.readouterr()
    assert KEY not in out.out + out.err and APPROVER not in out.out + out.err      # no key is ever printed
    return code, out.out, out.err


def test_health_keys_workloads_and_a_simulation(service, capsys):
    code, out, _ = run(capsys, "health")
    assert code == 0 and "hardware on" in out
    code, out, _ = run(capsys, "keys", "check")
    assert code == 0 and "planner   QWL_PLANNER_KEY: accepted as web (planner)" in out
    assert "approver  QWL_APPROVER_KEY: accepted as alice (approver)" in out
    assert hashlib.sha256(KEY.encode()).hexdigest() in out                    # to compare with Render's entry
    code, out, _ = run(capsys, "workloads")
    assert code == 0 and "maxcut-vqe" in out and "graph" in out
    code, out, _ = run(capsys, "simulate", "maxcut-vqe", "--set", "nodes=5", "--set", f"graph={json.dumps(PENTAGON)}")
    assert code == 0 and "status    completed" in out and "cut                5.0" in out
    assert "expect found_the_largest_cut: passed" in out


def test_keys_check_catches_an_entry_stored_in_place_of_a_key(service, capsys, monkeypatch):
    """On 2026-12-07 the approver's Keychain item held its Render entry (NAME=SHA256), not the key: every approval
    got 401. qwl-remote says what is wrong before anything is sent."""
    monkeypatch.setenv("QWL_APPROVER_KEY", f"alice={hashlib.sha256(APPROVER.encode()).hexdigest()}")
    code, out, err = run(capsys, "keys", "check")
    assert code == 1 and "holds an entry for Render (NAME=SHA256), not a key" in out and "1 key(s)" in err
    monkeypatch.setenv("QWL_APPROVER_KEY", KEY)                                # the planner's key in its place
    code, out, _ = run(capsys, "keys", "check")
    assert code == 1 and "accepted as web (planner): expected a approver key" in out


def test_a_run_with_a_plan_a_person_read_and_approved(service, capsys, person):
    url, engine = service
    asked = ["bell-demo-direct", "--backend", "ibm_chicago", "--set", "shots=500"]
    code, out, _ = run(capsys, "plan", *asked)
    assert code == 0 and "approval   000000000000 (planned)" in out and "qwl-remote approve 000000000000" in out

    person.types = ["000000000001"]                                             # not its code: nothing approved
    code, _, err = run(capsys, "approve", "000000000000")
    assert code == 1 and "Nothing was changed" in err
    person.types = ["000000000000"]
    code, out, _ = run(capsys, "approve", "000000000000")
    assert code == 0 and "readout: sample bell" in out and "approved by alice, for one run" in out
    assert person.asked[-1].strip().startswith("To approve this plan for one run, type its code")

    person.types = ["no"]
    code, _, err = run(capsys, "submit", *asked, "--code", "000000000000")
    assert code == 1 and "Nothing was changed" in err and "submit" not in engine.calls
    person.types = ["yes"]
    code, out, _ = run(capsys, "submit", *asked, "--code", "000000000000")
    assert code == 0 and engine.calls.count("submit") == 1 and "qwl-remote follow" in out
    run_id = out.split("qwl-remote follow ")[1].strip()

    threading.Timer(0.3, finish, [engine]).start()
    code, out, _ = run(capsys, "follow", run_id, "--every", "0.05")
    assert code == 0 and "status    completed" in out
    code, out, _ = run(capsys, "runs")
    assert code == 0 and run_id in out and "completed" in out


def test_approving_and_submitting_take_a_person_at_a_terminal(service, capsys, monkeypatch):
    monkeypatch.setattr(remote, "at_terminal", lambda: False)                  # a script, or an agent with a shell
    code, _, err = run(capsys, "approve", "000000000000")
    assert code == 1 and "approving a plan takes a person at a terminal" in err
    code, _, err = run(capsys, "revoke", "5ed21a81230d")
    assert code == 1 and "revoking a template takes a person at a terminal" in err
    code, _, err = run(capsys, "submit", "maxcut-vqe", "--backend", "ibm_kingston", "--template", "5ed21a81230d")
    assert code == 1 and "submitting a run takes a person at a terminal" in err
    url, engine = service
    assert "submit" not in engine.calls and "submit_templated" not in engine.calls     # nothing reached IBM


def test_a_run_under_a_template_its_budget_and_revoking_it(service, capsys, person, monkeypatch):
    from qwl import templates

    url, engine = service
    workloads, home = engine.config.workloads, engine.config.home
    code, out, _ = run(capsys, "templates")
    assert code == 0 and "template approve /app/workloads/maxcut-vqe.template.yaml" in out     # how to approve one
    ends = (datetime.datetime.now(datetime.timezone.utc).date() + datetime.timedelta(days=30)).isoformat()
    text = (WORKLOADS / "maxcut-vqe.template.yaml").read_text()
    (workloads / "web.template.yaml").write_text(text.replace('expires: "2027-01-06"', f'expires: "{ends}"'))
    monkeypatch.setenv("QWL_HOME", str(home))
    monkeypatch.setattr(templates, "at_terminal", lambda: True)               # as a person at the instance's shell
    approved = templates.approve(workloads / "web.template.yaml",
                                 templates.plan(workloads / "web.template.yaml")["code"])["code"]

    code, out, _ = run(capsys, "templates")
    assert code == 0 and f"{approved}  active" in out and "today: 0 of 1800 s, 0 of 6 run(s)" in out
    code, out, _ = run(capsys, "submit", "maxcut-vqe", "--backend", "ibm_kingston", "--template", approved,
                       "--set", "nodes=5", "--set", f"graph={json.dumps(PENTAGON)}", "--yes")
    assert code == 0 and "left today: 1800 s, 6 run(s)" in out and engine.requesters == ["web"]

    person.types = [approved]
    code, out, _ = run(capsys, "revoke", approved)
    assert code == 0 and f"template {approved} is revoked (by alice)" in out
    assert templates.show(approved)["state"] == "revoked"


def test_a_template_for_any_machine_runs_on_the_machine_a_run_names(service, capsys, person, monkeypatch):
    from qwl import templates

    url, engine = service
    workloads, home = engine.config.workloads, engine.config.home
    ends = (datetime.datetime.now(datetime.timezone.utc).date() + datetime.timedelta(days=30)).isoformat()
    text = (WORKLOADS / "maxcut-vqe.template.yaml").read_text()
    text = text.replace('expires: "2027-01-06"', f'expires: "{ends}"')
    assert "backends: any" in text                                             # as the MaxCut template is
    (workloads / "web.template.yaml").write_text(text)
    monkeypatch.setenv("QWL_HOME", str(home))
    monkeypatch.setattr(templates, "at_terminal", lambda: True)
    approved = templates.approve(workloads / "web.template.yaml",
                                 templates.plan(workloads / "web.template.yaml")["code"])["code"]
    code, out, _ = run(capsys, "templates")
    assert code == 0 and "on any machine the account can use" in out
    graph = ["--set", "nodes=5", "--set", f"graph={json.dumps(PENTAGON)}", "--yes"]
    code, out, err = run(capsys, "submit", "maxcut-vqe", "--backend", "least_busy", "--template", approved, *graph)
    assert code != 0 and "least_busy is not accepted" in out + err
    code, out, _ = run(capsys, "submit", "maxcut-vqe", "--backend", "ibm_kingston", "--template", approved, *graph)
    assert code == 0 and engine.calls.count("submit_templated") == 1 and "ibm_kingston" in out

def test_keys_are_stored_and_made_without_being_shown(capsys, monkeypatch):
    """The Keychain is stood in for: what qwl-remote would ask of macOS's 'security' is recorded instead."""
    asked, kept = [], {}

    def security(*args, check=True):
        asked.append(args)
        if args[0] == "find-generic-password":
            item = args[args.index("-s") + 1]
            return types.SimpleNamespace(returncode=0 if item in kept else 44, stdout=kept.get(item, ""), stderr="")
        kept[args[args.index("-s") + 1]] = args[args.index("-w") + 1]
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(remote, "_security", security)
    monkeypatch.delenv("QWL_PLANNER_KEY", raising=False)
    code = remote.main(["keys", "new", "planner", "webapp"])
    out = capsys.readouterr().out
    made = kept["qwl-service"]
    assert code == 0 and made.startswith("qwl_") and len(made) == 47 and made not in out
    assert f"webapp={hashlib.sha256(made.encode()).hexdigest()}" in out and "QWL_SERVICE_PLANNER_KEYS" in out
    assert remote.key("planner") == made                                       # read back from the Keychain
    assert remote.main(["keys", "new", "planner", "webapp"]) == 1              # not replaced unasked
    assert "--replace" in capsys.readouterr().err

    pasted = iter([f"alice={'a' * 64}"])                                       # an entry pasted in place of a key
    monkeypatch.setattr(remote.getpass, "getpass", lambda prompt: next(pasted))
    assert remote.main(["keys", "store", "approver"]) == 1
    assert "entry for Render" in capsys.readouterr().err and "qwl-service-approver" not in kept
    good = "qwl_" + "b" * 43
    pasted = iter([good, good])
    assert remote.main(["keys", "store", "approver"]) == 0
    out = capsys.readouterr().out
    assert kept["qwl-service-approver"] == good and good not in out
    assert hashlib.sha256(good.encode()).hexdigest() in out


def test_keys_check_against_a_service_older_than_qwl_remote(capsys, monkeypatch):
    """On 2026-12-07, while Render was still deploying the service that added GET /whoami, 'keys check' got 404
    for each key and ended '2 key(s) need attention', as if the keys were wrong. It says what is wrong instead."""
    import http.server

    class Older(http.server.BaseHTTPRequestHandler):                   # FastAPI's answer to a path it lacks
        def do_GET(self):
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"detail":"Not Found"}')

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Older)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("QWL_URL", f"http://127.0.0.1:{server.server_port}")
        monkeypatch.setenv("QWL_PLANNER_KEY", KEY)
        monkeypatch.setenv("QWL_APPROVER_KEY", APPROVER)
        code, out, err = run(capsys, "keys", "check")
    finally:
        server.shutdown()
    assert code == 1 and "need attention" not in err
    assert "has no /whoami" in err and "a deploy may still be going" in err and "keys were not checked" in err


def test_the_help_and_its_examples(capsys):
    """Every command has help with what each argument is, and every example in the help is a command qwl-remote
    takes as written."""
    import argparse
    import shlex

    with pytest.raises(SystemExit):
        remote.main(["--help"])
    top = capsys.readouterr().out
    assert "examples:" in top and "qwl-remote COMMAND --help" in top
    commands = [["health"], ["keys"], ["keys", "check"], ["keys", "store"], ["keys", "new"], ["workloads"],
                ["simulate"], ["plan"], ["approve"], ["submit"], ["runs"], ["show"], ["follow"], ["templates"],
                ["revoke"]]
    examples = [line.strip() for line in top.splitlines() if line.strip().startswith("qwl-remote ")]
    for words in commands:
        with pytest.raises(SystemExit):
            remote.main([*words, "--help"])
        said = capsys.readouterr().out
        assert said.startswith(f"usage: qwl-remote {' '.join(words)}")
        examples += [l.strip() for l in said.splitlines() if l.strip().startswith("qwl-remote ")
                     and "--help" not in l]
    assert len(examples) > 20

    def parsers(p):
        yield p
        for action in p._actions:
            if isinstance(action, argparse._SubParsersAction):
                for each in action.choices.values():
                    yield from parsers(each)

    for each in parsers(remote.parser()):                                # each argument says what it is
        for action in each._actions:
            assert action.help, f"{each.prog}: {action.dest} has no help"
    for example in examples:
        argv = shlex.split(example)[1:]
        if argv[0] in ("simulate", "plan", "submit"):
            parsed = remote.parser().parse_args(argv)
            remote.inputs_of(parsed)                                                     # the inputs are JSON
        else:
            remote.parser().parse_args(argv)
