#!/usr/bin/env python3
"""qwl-remote: look after a QWL service from your own computer, with your keys kept in the macOS Keychain.

Every command that needs a key reads it itself: the planner key from the Keychain item 'qwl-service', the
approver key from 'qwl-service-approver' (QWL_PLANNER_KEYCHAIN and QWL_APPROVER_KEYCHAIN name others). Where
there is no Keychain, QWL_PLANNER_KEY and QWL_APPROVER_KEY give them. No key is ever printed. The service is
QWL_URL, or https://qwl-service.onrender.com.

Nothing here weakens the service's rules; it adds two of its own. Approving a plan, or revoking a template,
takes a person at a terminal who has been shown what they approve and types its code. Submitting a run asks
for a typed yes (or --yes). Approving a template is not done here at all: it is done at a terminal on the
service's instance, and 'qwl-remote templates' shows the command.

    python3 qwl_remote.py health
    python3 qwl_remote.py keys check
    python3 qwl_remote.py simulate maxcut-vqe --set nodes=5 --set graph='[[0,1],[1,2],[2,3],[3,4],[4,0],[0,2]]'
    python3 qwl_remote.py follow RUN_ID

Python's standard library only.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request

DEFAULT_URL = "https://qwl-service.onrender.com"
KEYCHAIN = {"planner": "qwl-service", "approver": "qwl-service-approver"}
FINISHED = ("completed", "failed", "interrupted")
ENTRY = re.compile(r"[A-Za-z0-9_.@-]{1,64}=[0-9a-f]{64}")      # what Render is given: NAME=SHA256 of the key
SHELL_APPROVE = "cd /var/qwl && qwl-service-entrypoint qwl template approve /app/workloads/{name}.template.yaml"


class Problem(Exception):
    """Something to tell the person, after 'error: '. ``status`` is the service's HTTP status, if it answered."""

    def __init__(self, message, status=None, retry_after=0.0):
        super().__init__(message)
        self.status, self.retry_after = status, retry_after


# ---------------------------------------------------------------------------------------------------- keys
def _keychain_item(role):
    return os.environ.get(f"QWL_{role.upper()}_KEYCHAIN") or KEYCHAIN[role]


def _security(*args, check=True):
    try:
        found = subprocess.run(["security", *args], capture_output=True, text=True)
    except FileNotFoundError:
        raise Problem("there is no macOS Keychain here ('security' was not found): give the keys in "
                      "QWL_PLANNER_KEY and QWL_APPROVER_KEY instead") from None
    if check and found.returncode != 0:
        raise Problem((found.stderr or found.stdout).strip() or f"security {args[0]} failed")
    return found


def shape(key, where):
    """Refuse what is not a key, before it is sent anywhere: above all the NAME=SHA256 entry Render is given."""
    if ENTRY.fullmatch(key):
        raise Problem(f"{where} holds an entry for Render (NAME=SHA256), not a key. A key starts with qwl_ and is "
                      "47 characters long; a hash cannot be turned back into its key. Store the key itself with "
                      "'qwl-remote keys store', or make a new one with 'qwl-remote keys new'.")
    if not key.startswith("qwl_") or any(c.isspace() for c in key) or len(key) < 20:
        raise Problem(f"{where} does not hold a QWL key: a key starts with qwl_ and is 47 characters long")
    return key


def key(role):
    """The planner's or the approver's key: from the environment, or else from the Keychain. Never printed."""
    given = os.environ.get(f"QWL_{role.upper()}_KEY")
    if given:
        return shape(given.strip(), f"QWL_{role.upper()}_KEY")
    item = _keychain_item(role)
    found = _security("find-generic-password", "-s", item, "-w", check=False)
    if found.returncode != 0:
        raise Problem(f"no {role} key in the Keychain under '{item}': store it with 'qwl-remote keys store {role}'")
    return shape(found.stdout.strip(), f"the Keychain item '{item}'")


def entry(name, key_):
    """The line Render is given for a key: its name and the SHA-256 of the key. Not a secret."""
    return f"{name}={hashlib.sha256(key_.encode()).hexdigest()}"


def _store(role, key_):
    _security("add-generic-password", "-U", "-a", os.environ.get("USER") or getpass.getuser(),
              "-s", _keychain_item(role), "-w", key_)


# ---------------------------------------------------------------------------------------------------- the service
def base_url():
    return (os.environ.get("QWL_URL") or DEFAULT_URL).rstrip("/")


def call(method, path, body=None, role="planner", timeout=60):
    """One request to the service, with the role's key (none for role=None). -> its JSON answer."""
    headers = {"Content-Type": "application/json"}
    if role:
        headers["Authorization"] = f"Bearer {key(role)}"
    request = urllib.request.Request(base_url() + path, method=method, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        try:
            said = json.load(e)
        except ValueError:
            said = {}
        message = said.get("detail") or said.get("error") or e.reason
        raise Problem(f"{e.code}: {message if isinstance(message, str) else json.dumps(message)}", status=e.code,
                      retry_after=float(e.headers.get("Retry-After") or 0)) from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise Problem(f"{base_url()} could not be reached: {e}") from None


# ---------------------------------------------------------------------------------------------------- the person
def at_terminal():
    return sys.stdin.isatty() and sys.stdout.isatty()


def need_terminal(what):
    """Refuse, before anything is sent, when no person is at a terminal to read and confirm."""
    if not at_terminal():
        raise Problem(f"{what} takes a person at a terminal, who reads it first and types to confirm: run this "
                      "command in a terminal")


def typed(prompt, expected, what):
    """A person at a terminal types ``expected`` after reading what it stands for; anything else changes nothing."""
    need_terminal(what)
    answer = input(prompt).strip()
    if answer != expected:
        raise Problem(f"not done: what was typed is not '{expected}'. Nothing was changed.")


def inputs_of(args):
    """--inputs JSON, then each --set NAME=VALUE (a VALUE that reads as JSON is taken as JSON: numbers, lists)."""
    found = json.loads(args.inputs) if getattr(args, "inputs", None) else {}
    if not isinstance(found, dict):
        raise Problem("--inputs is a JSON object, such as '{\"nodes\": 5}'")
    for pair in getattr(args, "set", None) or []:
        name, sep, value = pair.partition("=")
        if not sep or not name:
            raise Problem(f"--set takes NAME=VALUE, not '{pair}'")
        try:
            found[name] = json.loads(value)
        except ValueError:
            found[name] = value
    return found


def show(data, args):
    if args.json:
        print(json.dumps(data, indent=2))
        return True
    return False


def _run_lines(run):
    out = [f"run       {run.get('run_id')}  ({run.get('kind') or 'hardware'}, {run.get('workload')}"
           + (f", on {run['backend']}" if run.get("backend") else "") + ")",
           f"status    {run.get('status')}"]
    if run.get("inputs") is not None:
        out.append(f"inputs    {json.dumps(run['inputs'])}")
    held = run.get("template") or {}
    if held.get("code"):
        out.append(f"template  {held['code']}: reserved {held.get('reserved_seconds')} s"
                   + (f", settled at {held['settled_seconds']:g} s" if held.get("settled_seconds") is not None else ""))
    elif run.get("approval_code"):
        out.append(f"approval  {run['approval_code']} (approved by {run.get('approved_by')})")
    for name, value in (run.get("outputs") or {}).items():
        out.append(f"  {name:<18} {json.dumps(value)}")
    for e in run.get("expectations") or []:
        out.append(f"  expect {e['name']}: {e['status']} ({e.get('value')} against {e.get('compared_with')})")
    usage = run.get("usage") or {}
    if usage.get("qpu_seconds") is not None:
        out.append(f"usage     {usage['qpu_seconds']:g} s as IBM charged it"
                   + (f" for the session (its jobs alone: {usage['jobs_seconds']:g} s)"
                      if usage.get("basis") == "session" else "")
                   + (f"; not reported yet: {', '.join(usage['not_reported'])}" if usage.get("not_reported") else ""))
    for k in ("error", "note", "last_error"):
        if run.get(k):
            out.append(f"{k:<9} {run[k]}")
    return out


# ---------------------------------------------------------------------------------------------------- commands
def cmd_health(args):
    found = call("GET", "/health", role=None, timeout=60)
    if show(found, args):
        return
    print(f"service   {base_url()}  (version {found.get('service')}, qwl {found.get('qwl')})")
    print(f"ok        {found.get('ok')}   hardware {'on' if found.get('hardware_enabled') else 'off'}   "
          f"IBM account {'set up' if found.get('ibm_set_up') else 'not set up'}   pins match {found.get('pins_match')}")
    print(f"workloads {found.get('workloads')}   hardware runs going {found.get('runs_pending')}   "
          f"simulations waiting {found.get('simulations_waiting')}")


def cmd_keys(args):
    if args.action == "check":
        problems = 0
        for role in ("planner", "approver"):
            where = (f"QWL_{role.upper()}_KEY" if os.environ.get(f"QWL_{role.upper()}_KEY")
                     else f"Keychain '{_keychain_item(role)}'")
            try:
                k = key(role)
                try:
                    who = call("GET", "/whoami", role=role)
                except Problem as e:
                    if e.status == 404:                      # about the service, not this key: stop here
                        raise Problem(f"{base_url()} has no /whoami: it is a QWL service older than qwl-remote "
                                      "(a deploy may still be going: try again in a minute or two), or not a QWL "
                                      "service. Your keys were not checked.") from None
                    raise
                ok = who["role"] == role
                problems += not ok
                print(f"{role:<9} {where}: accepted as {who['name']} ({who['role']})"
                      + ("" if ok else f": expected a {role} key"))
                print(f"          its entry for Render ends in ={entry(who['name'], k).split('=')[1]}")
            except Problem as e:
                if "has no /whoami" in str(e):
                    raise
                problems += 1
                print(f"{role:<9} {where}: {e}")
        if problems:
            raise Problem(f"{problems} key(s) need attention")
        return
    if args.action == "store":
        first = getpass.getpass(f"Paste the {args.role} key (not shown): ").strip()
        shape(first, "what was pasted")
        if getpass.getpass("Paste it again: ").strip() != first:
            raise Problem("the two did not match: nothing was stored")
        _store(args.role, first)
        print(f"stored in the Keychain under '{_keychain_item(args.role)}'. Its SHA-256, which Render's entry for "
              f"it ends in: {hashlib.sha256(first.encode()).hexdigest()}")
        return
    if args.action == "new":
        if not ENTRY.fullmatch(f"{args.name}={'0' * 64}"):
            raise Problem("a key's name is letters, digits, . _ @ or - (at most 64)")
        if _security("find-generic-password", "-s", _keychain_item(args.role), check=False).returncode == 0 \
                and not args.replace:
            raise Problem(f"the Keychain already has an item '{_keychain_item(args.role)}': give --replace to replace "
                          "it (the old key stops working once Render has the new entry instead)")
        made = "qwl_" + secrets.token_urlsafe(32)
        _store(args.role, made)
        variable = "QWL_SERVICE_APPROVER_KEYS" if args.role == "approver" else "QWL_SERVICE_PLANNER_KEYS"
        print(f"a new {args.role} key is in the Keychain under '{_keychain_item(args.role)}' (it is not shown).")
        print(f"In Render, put this entry in {variable} (entries are separated by commas; one per name):")
        print(f"  {entry(args.name, made)}")


def cmd_workloads(args):
    found = call("GET", "/workloads")
    if show(found, args):
        return
    for w in found["workloads"]:
        print(f"{w['name']}: {w.get('description') or ''}")
        for name, spec in (w.get("inputs") or {}).items():
            spec = spec if isinstance(spec, dict) else {"default": spec}
            print(f"  {name:<10} {spec.get('type', '')} {('default ' + json.dumps(spec['default'])) if 'default' in spec else ''}"
                  f"  {spec.get('description') or ''}".rstrip())


def cmd_simulate(args):
    body = {"inputs": inputs_of(args), "simulator": args.simulator, **({"seed": args.seed} if args.seed is not None else {})}
    found = call("POST", f"/workloads/{args.workload}/simulate", body, timeout=600)
    if show(found, args):
        return
    print("\n".join(_run_lines({**found, "kind": "simulation", "workload": args.workload})))


def cmd_plan(args):
    found = call("POST", f"/workloads/{args.workload}/plan", {"backend": args.backend, "inputs": inputs_of(args)},
                 timeout=300)
    if show(found, args):
        return
    print(found.get("plan") or json.dumps(found, indent=2))
    queue = found.get("queue") or {}
    if queue.get("checked"):
        print(f"queue      {queue.get('backend')}: {queue.get('pending_jobs')} job(s) waiting, {queue.get('status')}")
    if found.get("queue_advice"):
        print(f"advice     {found['queue_advice']['note']}")
    code = found.get("approval_code")
    if not code:
        raise Problem("no approval code: " + ("; ".join(str(e) for e in found.get("errors") or []) or "see above"))
    print(f"approval   {code} ({found['approval']['state']})")
    print(f"next       a person with the approver key reads it and approves it: qwl-remote approve {code}")


def cmd_approve(args):
    need_terminal("approving a plan")
    found = call("GET", f"/plans/{args.code}", role="approver")
    plan = found.get("plan") or {}
    print(plan.get("plan") or json.dumps(plan, indent=2))
    print(f"workload   {found.get('workload')} on {found.get('backend')}")
    print(f"inputs     {json.dumps(found.get('inputs'))}")
    print(f"planned    by {found.get('planned_by')} at {found.get('planned_at')}; now {found.get('state')}")
    if found.get("state") not in ("planned", "approved"):
        raise Problem(f"plan {args.code} is {found.get('state')}: ask for the plan again to run it again")
    typed("\nTo approve this plan for one run, type its code (anything else approves nothing): ", args.code,
          "approving a plan")
    done = call("POST", f"/plans/{args.code}/approve", role="approver")
    print(f"approved by {done.get('approved_by')}, for one run, until {done.get('expires_at')}")
    print(f"next       qwl-remote submit {done['workload']} --backend {done['backend']} "
          f"--inputs '{json.dumps(done['inputs'])}' --code {args.code}")


def cmd_submit(args):
    if bool(args.code) == bool(args.template):
        raise Problem("give --code (an approved plan's approval code) or --template (an approved template's code)")
    inputs = inputs_of(args)
    if not args.yes:
        need_terminal("submitting a run")
    by = f"approval code {args.code}" if args.code else f"template {args.template}"
    print(f"submit     {args.workload} on {args.backend}, under {by}")
    print(f"inputs     {json.dumps(inputs)}")
    if args.template:
        left = _budget(args.template)
        print(f"template   {left['state']}; left today: {left['seconds_left']:g} s, "
              f"{'any number of' if left['runs_left'] is None else left['runs_left']} run(s)")
    if not args.yes:
        typed("This uses QPU time on an IBM quantum computer. Type yes to submit: ", "yes", "submitting a run")
    body = {"backend": args.backend, "inputs": inputs,
            **({"approval_code": args.code} if args.code else {"template": args.template})}
    try:
        found = call("POST", f"/workloads/{args.workload}/runs", body, timeout=400)
    except Problem as e:
        if e.status == 409 and e.retry_after:
            raise Problem(f"{e} (try again in about {e.retry_after:g} s)") from None
        raise
    if show(found, args):
        return
    print("\n".join(_run_lines(found)))
    print(f"next       qwl-remote follow {found['run_id']}")


def cmd_runs(args):
    found = call("GET", "/runs")
    if show(found, args):
        return
    for r in found["runs"]:
        print(f"{r.get('run_id'):<40} {r.get('status') or '':<11} {r.get('kind') or 'hardware':<10} "
              f"{r.get('workload')}  {r.get('submitted_at') or ''}")
    if not found["runs"]:
        print("no runs yet")


def cmd_show(args):
    found = call("GET", f"/runs/{args.run}")
    if not show(found, args):
        print("\n".join(_run_lines(found)))


def cmd_follow(args, sleep=time.sleep):
    last = None
    while True:
        found = call("GET", f"/runs/{args.run}")
        evals = ((found.get("minimize") or {}).get("search") or {}).get("evaluations")
        line = (found.get("status"), len(found.get("jobs") or []), evals)
        if line != last:
            print(f"{time.strftime('%H:%M:%S')}  {found.get('status')}  jobs {line[1]}"
                  + (f"  evaluations {evals}" if evals is not None else ""), flush=True)
            last = line
        if found.get("status") in FINISHED:
            break
        sleep(args.every)
    if not show(found, args):
        print("\n".join(_run_lines(found)))


def _budget(code):
    found = call("GET", f"/templates/{code}")
    limits, today = found.get("budget") or {}, found.get("today") or {}
    runs = limits.get("per_day_runs")
    return {"state": found.get("state"), "expires": found.get("expires"), "workload": found.get("workload"),
            "seconds_left": max(0, limits.get("per_day_seconds", 0) - (today.get("seconds") or 0)),
            "runs_left": None if runs is None else max(0, runs - (today.get("runs") or 0))}


def machines(backends):
    """A template's machines, said: a list of names, or 'any' for any machine the account can use."""
    return "any machine the account can use" if backends == "any" else ", ".join(backends or [])


def cmd_templates(args):
    found = call("GET", "/templates")
    if show(found, args):
        return
    for t in found["templates"]:
        b, today = t.get("budget") or {}, t.get("today") or {}
        print(f"{t['code']}  {t['state']:<9} {t.get('name')} (workload {t.get('workload')}), expires {t.get('expires')}, "
              f"on {machines(t.get('backends'))}")
        print(f"              today: {today.get('seconds', 0):g} of {b.get('per_day_seconds')} s, {today.get('runs', 0)}"
              f" of {b.get('per_day_runs', 'any')} run(s); {b.get('per_run_seconds')} s a run")
        for name, rule in (t.get("inputs") or {}).items():
            print(f"              {name}: {json.dumps(rule.get('rule'))} ({rule.get('kind')})")
    if not any(t["state"] == "active" for t in found["templates"]):
        print("no active template. A person approves one at a terminal on the service's instance (on Render: the "
              "Shell tab), for example:\n  " + SHELL_APPROVE.format(name="maxcut-vqe"))


def cmd_revoke(args):
    need_terminal("revoking a template")
    found = call("GET", f"/templates/{args.code}", role="approver")
    print(f"template   {found['code']} ({found.get('name')}), workload {found.get('workload')}, {found.get('state')}, "
          f"expires {found.get('expires')}")
    if found.get("state") == "revoked" and not args.cancel:
        raise Problem(f"template {args.code} is already revoked")
    what = "revokes it (not undone)" + (", and cancels its runs' jobs at IBM" if args.cancel else "")
    typed(f"This {what}. Type its code to go on: ", args.code, "revoking a template")
    done = call("POST", f"/templates/{args.code}/revoke", {"cancel": args.cancel}, role="approver",
                timeout=300 if args.cancel else 60)
    print(f"template {done['code']} is {done.get('state')} (by {done.get('revoked_by')})")
    for line in done.get("said") or []:
        print(f"  {line}")


# ---------------------------------------------------------------------------------------------------- main
GRAPH = "[[0,1],[1,2],[2,3],[3,4],[4,0],[0,2]]"            # a pentagon with a chord: its largest cut is 5

EXAMPLES = {
    None: f"""examples:
  qwl-remote keys check
  qwl-remote simulate maxcut-vqe --set nodes=5 --set graph='{GRAPH}'
  qwl-remote templates
  qwl-remote submit maxcut-vqe --backend ibm_kingston --template CODE --set nodes=5 --set graph='{GRAPH}'
  qwl-remote follow RUN_ID

'qwl-remote COMMAND --help' says more about each command. Keys are read from the Keychain items
'qwl-service' (planner) and 'qwl-service-approver' (approver), or from QWL_PLANNER_KEY and QWL_APPROVER_KEY;
none is ever printed. The service is QWL_URL, or {DEFAULT_URL}.""",
    "keys": """examples:
  qwl-remote keys check
  qwl-remote keys store approver
  qwl-remote keys new planner webapp""",
    "check": "example:\n  qwl-remote keys check",
    "store": "examples:\n  qwl-remote keys store planner\n  qwl-remote keys store approver",
    "new": """example:
  qwl-remote keys new planner webapp

The key goes into the Keychain and is not shown. Add the entry it prints to Render's
QWL_SERVICE_PLANNER_KEYS (or QWL_SERVICE_APPROVER_KEYS), after a comma.""",
    "simulate": f"""examples:
  qwl-remote simulate maxcut-vqe --set nodes=5 --set graph='{GRAPH}'
  qwl-remote simulate maxcut-vqe --inputs '{{"nodes": 3, "graph": [[0,1],[1,2],[2,0]]}}' --simulator aer --seed 11""",
    "plan": f"""example:
  qwl-remote plan maxcut-vqe --backend ibm_kingston --set nodes=5 --set graph='{GRAPH}'

Then an approver reads it with 'qwl-remote approve CODE', and the run is submitted with
'qwl-remote submit ... --code CODE' and the same workload, backend and inputs.""",
    "approve": """example:
  qwl-remote approve CODE

Shows the plan; you approve it for one run by typing its code.""",
    "submit": f"""examples:
  qwl-remote submit maxcut-vqe --backend ibm_kingston --template CODE --set nodes=5 --set graph='{GRAPH}'
  qwl-remote submit maxcut-vqe --backend ibm_kingston --code CODE --set nodes=5 --set graph='{GRAPH}'

Under --code, the workload, backend and inputs must be those of the approved plan. One hardware run at a
time: while another is going, the service answers 409.""",
    "show": "example:\n  qwl-remote show maxcut-vqe-20261207-125858-e639",
    "follow": "example:\n  qwl-remote follow maxcut-vqe-20261207-125858-e639",
    "revoke": """examples:
  qwl-remote revoke 5ed21a81230d
  qwl-remote revoke 5ed21a81230d --cancel""",
}


def parser():
    def command(within, name, help):
        return within.add_parser(name, help=help, description=help[0].upper() + help[1:] + ".",
                                 epilog=EXAMPLES.get(name), formatter_class=argparse.RawDescriptionHelpFormatter)

    p = argparse.ArgumentParser(prog="qwl-remote", description=__doc__.split("\n\n")[0], epilog=EXAMPLES[None],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--json", action="store_true", help="print the service's answer as JSON (before the command)")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="COMMAND", help="one of:")
    command(sub, "health", "whether the service is up, hardware is on and IBM is set up (no key)")
    k = command(sub, "keys", "your keys in the Keychain: check them, store one, or make a new one")
    ks = k.add_subparsers(dest="action", required=True, metavar="ACTION", help="one of:")
    command(ks, "check", "whether each key is there, is a key, and what the service accepts it as")
    st = command(ks, "store", "store a key you have (pasted, not shown) in the Keychain")
    st.add_argument("role", choices=["planner", "approver"], help="which key it is")
    nw = command(ks, "new", "make a new key, store it, and print the entry for Render")
    nw.add_argument("role", choices=["planner", "approver"], help="which kind of key to make")
    nw.add_argument("name", help="the name the service records for it, such as webapp or a person's name")
    nw.add_argument("--replace", action="store_true", help="replace the key already in the Keychain")
    command(sub, "workloads", "the workloads the service runs, with their inputs")

    def workload(sp):
        sp.add_argument("workload", help="the workload's name, as 'qwl-remote workloads' lists it")

    def backend(sp):
        sp.add_argument("--backend", required=True, help="the IBM quantum computer, such as ibm_kingston")

    def inputs(sp):
        sp.add_argument("--set", action="append", metavar="NAME=VALUE",
                        help="one input; repeat for each. A VALUE that reads as JSON is taken as JSON")
        sp.add_argument("--inputs", metavar="JSON", help="the inputs as one JSON object (--set adds to it)")

    sm = command(sub, "simulate", "simulate a workload and print its outputs and expectations")
    workload(sm)
    inputs(sm)
    sm.add_argument("--simulator", default="ideal",
                    help="ideal (the default), aer, or a fake machine such as FakeManilaV2")
    sm.add_argument("--seed", type=int, help="a seed, for a repeatable result (a workload's own seed wins)")
    pl = command(sub, "plan", "ask for the plan of a hardware run, with its approval code (uses no QPU time)")
    workload(pl)
    backend(pl)
    inputs(pl)
    ap = command(sub, "approve", "read a plan and approve it for one run (approver key; at a terminal)")
    ap.add_argument("code", help="the plan's approval code, as 'qwl-remote plan' printed it")
    su = command(sub, "submit", "submit a hardware run with an approval code or under a template")
    workload(su)
    backend(su)
    inputs(su)
    su.add_argument("--code", help="the approval code of an approved plan")
    su.add_argument("--template", help="the code of an approved template ('qwl-remote templates' lists them)")
    su.add_argument("--yes", action="store_true", help="do not ask for a typed yes: submit")
    command(sub, "runs", "the runs the service has: hardware runs and simulations")
    sh = command(sub, "show", "one run")
    sh.add_argument("run", help="the run's ID, as 'qwl-remote runs' lists it")
    fo = command(sub, "follow", "follow a run until it ends, then show it")
    fo.add_argument("run", help="the run's ID, as 'qwl-remote runs' lists it")
    fo.add_argument("--every", type=float, default=15.0, help="seconds between looks (default 15)")
    command(sub, "templates", "the approved templates, with today's budget")
    rv = command(sub, "revoke", "stop a template now (approver key; at a terminal)")
    rv.add_argument("code", help="the template's code, as 'qwl-remote templates' lists it")
    rv.add_argument("--cancel", action="store_true", help="also cancel its runs' jobs still at IBM")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        globals()["cmd_" + args.cmd](args)
    except Problem as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nstopped: nothing more was sent", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
