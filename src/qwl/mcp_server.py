"""A Model Context Protocol server for QWL, so AI agents can define, check and run workloads.

Start it with ``qwl mcp``. It speaks MCP over standard input and output
(JSON-RPC 2.0, one message per line) and needs no package beyond QWL itself.
Tools that only inspect or simulate are always available. ``qwl_submit``, the
one tool that uses QPU time, works only when the server was started with
``--allow-submit`` (runs with the approval code of a plan the person saw) or
``--allow-templates`` (runs under a template a person approved at a terminal).
With ``--managed-standin DIR``, ``qwl_simulate`` runs a managed workflow on the
managed-workflow stand-in in DIR, on this machine. ``qwl_course`` and
``qwl_course_step`` take a student through a course one step at a time; with
``--allow-course-code`` also through a course whose workloads name code.
"""

from __future__ import annotations

import json
import pathlib
import sys
import traceback

from . import __version__, agent

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

INSTRUCTIONS = """\
QWL is a declarative language for quantum workloads on IBM Quantum computers. To carry out a request:
1. Call qwl_card once to learn the language, then write the workload as a QWL document (YAML).
2. Call qwl_validate. Fix every error it reports and validate again.
3. Call qwl_simulate to check the logic on a simulator. This is free and never contacts IBM. State what a correct
   result looks like in the workload's 'expect' section, and read 'expectations' in the result.
4. For a real quantum computer: call qwl_backends if the person has not named a machine or asks how busy they
   are. Call qwl_plan with the backend, show the person the plan (and, if they want a cost estimate, the result
   of qwl_dry_run), and WAIT for their explicit approval.
5. Only after approval, call qwl_submit with the approval_code from that plan. It submits and returns the IBM job
   ID; nothing waits on the queue. Call qwl_collect later to fetch the result: jobs can queue for a long time, so
   "waiting" is normal and it is normal to come back later.
Runs under an approval template: a person may have approved a template at a terminal (qwl_templates lists them),
which lets runs of one workload, with inputs inside its rules, on its machines and within its budget, be submitted
without a plan each time. When asked for such a run, call qwl_submit with template=CODE, the backend and the inputs,
and no approval_code. Use a template only for the runs it was approved for, never to get round a plan the person has
not approved; a refusal names the check that failed. Templates cannot be approved, changed or revoked here.
If a tool reports a problem with the IBM account or credentials, call qwl_status and tell the person what it says.
Never submit to a QPU on your own initiative, never put an API key in a workload or in the conversation, and never
read the person's IBM credentials yourself, even to diagnose a problem.
Working with the person:
"""
# The rules for working with the person live in one file, which the skill and a cloud setup script also carry.
_RULES = (pathlib.Path(__file__).parent / "data" / "working-with-the-person.md").read_text(encoding="utf-8")
WORKING_WITH_THE_PERSON = "- " + _RULES.split("\n- ", 1)[1].rstrip()     # the bullets, without heading and note
INSTRUCTIONS += WORKING_WITH_THE_PERSON


_DOC = {
    "document": {"type": "string", "description": "The workload as QWL YAML text. Give this or 'path', not both."},
    "path": {"type": "string", "description": "Path of a workload file on the server's machine. Use this when the "
                                              "workload refers to other files (its own code, OpenQASM files)."},
    "inputs": {"type": "object", "description": "Values for the workload's declared inputs, by name."},
}
_BACKEND = {"type": "string", "description": "IBM backend name such as ibm_kingston, or least_busy."}
_SIMULATOR = {"type": "string", "description": "'ideal' (exact, the default), 'aer', or a fake backend such as "
                                               "FakeManilaV2 (a simulated device with noise)."}


def _schema(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


TOOLS = [
    {"name": "qwl_card", "fn": lambda: {"card": agent.card()}, "read_only": True,
     "description": "A short description of the QWL language with worked English-to-QWL examples. "
                    "Read it before writing a workload.",
     "inputSchema": _schema({})},
    {"name": "qwl_status", "fn": lambda online=False: agent.status(online=bool(online)), "read_only": True,
     "open_world": True,
     "description": "What this QWL server is and whether it is set up: version, the server process and when it "
                    "started, whether QPU submission is enabled, which packages are installed, and whether IBM "
                    "credentials are present and well formed where it runs. It reports no secret values and "
                    "contacts nobody. Call it when an IBM tool fails with an account or credentials error, "
                    "instead of inspecting the credentials yourself. 'hosts' lists what a network has to allow, "
                    "feature by feature. With online=true it does contact IBM, with questions that only read, and "
                    "adds 'ibm_online': the plan of the instance and whether the account can use the job service, "
                    "dry runs, managed workflows and the Functions catalog ('unknown' where reading cannot tell). "
                    "Nothing is uploaded, run or created.",
     "inputSchema": _schema({"online": {"type": "boolean", "default": False,
                                        "description": "Also ask IBM, read-only, what the account can use."}})},
    {"name": "qwl_validate", "fn": agent.validate, "read_only": True,
     "description": "Check a QWL workload without running anything. Every circuit is built, so a circuit that "
                    "cannot be built, or one that Python code builds differently each time, is reported; so is a "
                    "classical step that could not run (a package that is not installed, a misspelled function, "
                    "arguments that do not fit). Returns "
                    "valid=true with a summary (including each circuit's size), or valid=false with errors, each "
                    "saying where the problem is and how to fix it.",
     "inputSchema": _schema({**_DOC, "backend": _BACKEND, "simulator": _SIMULATOR})},
    {"name": "qwl_draw", "fn": agent.draw, "read_only": True,
     "description": "Draw the workload's circuits, to show the person what was built: always as text, and with "
                    "'image' also as a picture of each circuit (an SVG or PNG file on the server's machine; the "
                    "result's 'images' gives the paths). Show the person the picture, displayed rather than attached, "
                    "where this client can show files, and the text drawing where it cannot. A document that is "
                    "not valid yet (it has no task, or a task of it is refused) is drawn all the same where its "
                    "circuits are sound: the result then has valid=false and the errors beside the drawings.",
     "inputSchema": _schema({**_DOC, "circuit": {"type": "string", "description": "One circuit; default all."},
                             "compiled": {"type": "boolean", "description": "Draw as compiled for the target."},
                             "image": {"type": "string", "enum": ["png", "svg"],
                                       "description": "Also save a picture of each circuit in this format. Use "
                                                      "png to show it in a conversation: some clients display a "
                                                      "PNG in place but an SVG only as a file to open."},
                             "style": {"type": "string", "enum": ["bw", "color"],
                                       "description": "The picture's style: black and white (bw, the default) "
                                                      "or color, when the person asks for color."},
                             "simulator": _SIMULATOR})},
    {"name": "qwl_code", "fn": agent.code, "read_only": True,
     "description": "The Qiskit code behind a workload, for reading: a short Python listing that builds its "
                    "circuits, compiles them for its target, runs its sample and estimate tasks with Qiskit's "
                    "primitives and prints its outputs, with a comment naming the part of the YAML each piece "
                    "comes from. It is not what QWL runs, and nothing is run. Call it when the person asks to see "
                    "the Qiskit code, and show the code as a python code block. It covers workloads whose tasks "
                    "sample or estimate, with circuits written as ops or OpenQASM.",
     "inputSchema": _schema({**_DOC, "backend": {"type": "string", "description": "Show the code for this IBM "
                                                                                     "machine instead of the "
                                                                                     "document's target."}})},
    {"name": "qwl_plot", "fn": agent.plot, "read_only": True,
     "description": "Draw one of Qiskit's pictures as a PNG file on the server's machine (the result's 'image' "
                    "gives the path). Of counts: 'histogram', the usual way to show the counts of a run, from a "
                    "finished run (run_id, and output where it has several) or from 'counts'; a sweep's list of "
                    "counts is drawn as Qiskit draws a list, grouped bars with a legend. Of a sweep: 'sweep', "
                    "QWL's own picture of a curve, the usual way to show what a sweep gave: a finished run's numbers "
                    "against the values swept (run_id; every output that is a list of numbers in one picture, or "
                    "the one named by output; for an output that is a list of counts, the share of the shots that "
                    "gave 'outcome'), or 'series' you give, or both, yours drawn as crosses beside the run's. Its "
                    "result has the numbers and how the values swept are written, for the table under the picture. "
                    "When the person asks for it, of the ideal "
                    "state a workload's circuit prepares, final measurements left out: 'bloch' (Bloch spheres, up "
                    "to 8 qubits), 'qsphere' (up to 6), 'city', 'hinton' or 'paulivec' (up to 4). Of a machine: "
                    "'gate_map' or "
                    "'error_map', for an IBM machine (read from IBM, nothing submitted) or a fake device such as "
                    "fake_manila (offline). Of videos you recommend: 'videos', up to three thumbnails side by side, "
                    "numbered, for the numbered list of links you write under the picture. Show the person the "
                    "picture, displayed rather than attached.",
     "inputSchema": _schema({"kind": {"type": "string", "enum": ["bloch", "qsphere", "city", "hinton", "paulivec",
                                                                 "histogram", "sweep", "gate_map", "error_map",
                                                                 "videos"]},
                             **_DOC,
                             "circuit": {"type": "string", "description": "For a state: the circuit; needed "
                                                                          "when the workload has more than one."},
                             "run_id": {"type": "string", "description": "For a histogram or a sweep: a "
                                                                         "finished run."},
                             "output": {"type": "string", "description": "For a histogram: the run's output "
                                                                         "with the counts (or a sweep's list of "
                                                                         "counts), when it has several. For a "
                                                                         "sweep: one output to draw, in place of "
                                                                         "every list of numbers the run has."},
                             "outcome": {"type": "string", "pattern": "^[01 ]+$",
                                         "description": "For a sweep of counts: the outcome whose share of the "
                                                        "shots is drawn at each point. Default '1' for one bit."},
                             "series": {"type": "array", "minItems": 1, "maxItems": 6,
                                        "description": "For a sweep: numbers to draw, instead of a run or beside "
                                                       "one (such as averages you worked out from earlier counts), "
                                                       "each with a name and one value for each point.",
                                        "items": {"type": "object", "required": ["name", "values"],
                                                  "additionalProperties": False,
                                                  "properties": {"name": {"type": "string"},
                                                                 "values": {"type": "array", "minItems": 1,
                                                                            "items": {"type": "number"}}}}},
                             "x": {"type": "array", "minItems": 1, "items": {"type": "number"},
                                   "description": "For a sweep: the values swept, when 'series' is given without "
                                                  "a run or the run's own cannot be read. Without them the "
                                                  "points are numbered."},
                             "x_label": {"type": "string", "description": "For a sweep: what the values swept "
                                                                          "are, for the picture's axis; default "
                                                                          "the parameter's name."},
                             "counts": {"type": "object", "additionalProperties": {"type": "integer"},
                                        "description": "For a histogram: counts by outcome, instead of a run."},
                             "backend": {"type": "string", "description": "For a map: an IBM machine such as "
                                                                          "ibm_kingston, or a fake device such "
                                                                          "as fake_manila."},
                             "videos": {"type": "array", "minItems": 1, "maxItems": 3,
                                        "description": "For 'videos': the videos in the order of your list, each "
                                                       "with its title and its YouTube video ID (youtube_id), or "
                                                       "for a video not on YouTube a thumbnail file you "
                                                       "downloaded (image).",
                                        "items": {"type": "object", "required": ["title"],
                                                  "additionalProperties": False,
                                                  "properties": {"title": {"type": "string"},
                                                                 "youtube_id": {"type": "string"},
                                                                 "image": {"type": "string"}}}}},
                            required=["kind"])},
    {"name": "qwl_simulate", "fn": agent.simulate, "read_only": True,
     "description": "Run the workload on a local simulator and return its outputs. Free; never contacts IBM. "
                    "A backend named in the document is replaced by the ideal simulator for this run. A workload "
                    "with 'runtime: {type: slurm}' is run as its Slurm jobs, by this machine's Slurm or, where "
                    "there is none, by QWL's stand-in; the result then has 'slurm', with the scheduler used, the "
                    "jobs (with the stand-in: what each used beside what it requested, and 'not_tested', what a job "
                    "that completes there has not shown about a real cluster) and the job files. A workload with "
                    "'runtime: {type: managed_workflow}' is run as a managed workflow on the managed-workflow "
                    "stand-in, on this machine, when the server was started with one (otherwise it is refused); the "
                    "result then has 'managed_standin', with what its job used and 'not_tested'. "
                    "The result has the 'seed' the run used: the same document, inputs "
                    "and seed give the same outputs again. If the workload states expectations ('expect'), the "
                    "result has 'expectations' (each passed, failed or not evaluated, with the reason) and "
                    "'expectations_passed'; the outputs are returned either way.",
     "inputSchema": _schema({**_DOC, "simulator": _SIMULATOR,
                             "timeout_seconds": {"type": "integer", "minimum": 1, "default": 300},
                             "seed": {"type": "integer", "minimum": 0, "maximum": 4294967295,
                                      "description": "Repeat an earlier run exactly: the 'seed' that run returned. "
                                                     "Leave it out and the run chooses a seed and returns it."}})},
    {"name": "qwl_plan", "fn": agent.plan, "read_only": True,
     "description": "Describe what would run, where and in what order, with each circuit's size as built and as "
                    "compiled for the target. For an IBM backend, when an IBM account is set up, it also returns "
                    "how many jobs are waiting on that backend right now ('queue') and checks every circuit "
                    "against the machine ('machine'): a construct the machine does not support, such as a 'for' "
                    "loop, is an error and there is then no plan to approve. A valid plan returns the "
                    "approval_code that qwl_submit requires. The code covers the document, the circuits as built "
                    "and the files the workload names; the run is sent the circuits of this plan. If the "
                    "workload states expectations ('expect') and its latest simulator run failed them, the plan "
                    "says so in 'refused' and gives no approval_code. Show the plan to the person before "
                    "submitting.",
     "inputSchema": _schema({**_DOC, "backend": _BACKEND, "simulator": _SIMULATOR,
                             "allow_failed_expect": {
                                 "type": "boolean", "default": False,
                                 "description": "Give the approval code although the latest simulator run of this "
                                                "workload failed what it says to expect. Only when the person, told "
                                                "of the failure, decides to run on hardware all the same."}})},
    {"name": "qwl_backends", "fn": agent.backends, "read_only": True, "open_world": True,
     "description": "List the IBM quantum computers this account can use, least busy first: name, number of "
                    "qubits, whether it is operational, how many jobs are waiting, and what each is: its "
                    "processor (family and revision, such as Heron r2), native two-qubit gate, speed (CLOPS), "
                    "whether it runs dynamic circuits and since when it has been online. With details, also the "
                    "medians of its latest calibration (two-qubit error, readout error, T1, T2, when calibrated), "
                    "which takes one more question to IBM per machine. Read-only; uses the person's IBM account "
                    "but submits nothing. Use it to answer questions about processors and queues and to help "
                    "choose a backend.",
     "inputSchema": _schema({"min_qubits": {"type": "integer", "minimum": 1,
                                            "description": "Only machines with at least this many qubits."},
                             "details": {"type": "boolean", "default": False,
                                         "description": "Also the medians of each machine's latest calibration: "
                                                        "when the person asks for them or for help choosing."}})},
    {"name": "qwl_dry_run", "fn": agent.dry_run, "read_only": False, "open_world": True,
     "description": "Ask IBM Quantum to validate and price the workload's jobs without running them. Uses the "
                    "person's IBM account but no QPU time. Returns estimated usage, not measurement results. "
                    "Not available in session mode or on every IBM plan.",
     "inputSchema": _schema({**_DOC, "backend": _BACKEND,
                             "timeout_seconds": {"type": "integer", "minimum": 1, "default": 600}}, ["backend"])},
    {"name": "qwl_submit", "fn": agent.submit, "read_only": False, "open_world": True,
     "description": "Start the workload on an IBM quantum computer. THIS USES QPU TIME, WHICH MAY COST MONEY. "
                    "Call it only after the person has seen the plan from qwl_plan and explicitly approved it, "
                    "and pass that plan's approval_code with the same document, inputs and backend. It is refused "
                    "if the document, a file it names or a circuit it builds has changed since that plan. It submits the "
                    "first job and returns the run_id, the IBM job ID and status 'waiting'. Nothing keeps running "
                    "to wait for the queue: the result is fetched by qwl_collect. Instead of an approval code it "
                    "takes 'template', the code of a template a person approved, when the server allows templates: "
                    "the run is then checked against the template (workload, machine, inputs, approved circuits, "
                    "budget) and refused, naming the check, if it is outside it.",
     "inputSchema": _schema({**_DOC, "backend": _BACKEND,
                             "approval_code": {"type": "string", "description": "From qwl_plan for this exact run."},
                             "template": {"type": "string",
                                          "description": "Instead of approval_code: the code of an approved template "
                                                         "(qwl_templates) that covers this run. Leave out document "
                                                         "and path to run the template's own workload."},
                             "requester": {"type": "string", "maxLength": 200,
                                           "description": "With template: who asked for the run, recorded in the "
                                                          "template's ledger as given (it is not verified)."}},
                            ["backend"])},
    {"name": "qwl_templates", "fn": agent.templates_listed, "read_only": True,
     "description": "The approval templates a person has approved on this machine, and whether this server may run "
                    "under them ('enabled'). For each: its code and state (active, revoked, expired, or suspended after runs failed their expectations), the workload, "
                    "the inputs a run may set with their rules, the inputs fixed at the workload's values, the "
                    "machines, the budget, the expiry, and how much of today's budget (UTC) is used and left. "
                    "Reads files only; contacts nobody, and approves, changes or submits nothing.",
     "inputSchema": _schema({})},
    {"name": "qwl_course", "fn": agent.course_now, "read_only": True,
     "description": "A course is taken one step at a time, with this tool and qwl_course_step. Without 'course': the "
                    "courses that can be taught here, and how far the student is in each. With it: where the student "
                    "is, and the step in hand with what to do about it ('next'). It changes nothing, and it is how "
                    "to pick a lesson up again in a new session. You are given the step in hand and nothing after "
                    "it: do not teach ahead of it from what you know.",
     "inputSchema": _schema({"course": {"type": "string", "description": "A course's name, as this tool lists it."}})},
    {"name": "qwl_course_step", "fn": agent.course_step, "read_only": False,
     "description": "Report what happened in the step in hand of a course, and be told what follows. Report one "
                    "thing: begin=true to start the lesson that is waiting (with 'lesson', the lesson the student "
                    "names, from its start: how they come back in another session, go back, or take a lesson "
                    "again; never to get past a step); 'document', the circuit you built from "
                    "the student's request, exactly as they asked for it (for a challenge, and for an experiment "
                    "that estimates, the whole document); 'choice', the one the student picked; 'met', whether "
                    "their typed answer met the step's rule, with their words as 'answer'; or hint=true, when the "
                    "student asks for a hint, which gives the lesson's next hint for the step and counts as no "
                    "try. The answer says whether the circuit is the lesson's (and, where the lesson estimates, "
                    "whether the questions asked are), whether the choice was right, or whether the run reaches the "
                    "goal, and gives "
                    "the next step once this one is done. Each answer lists the parts of your reply in order "
                    "('reply'), with the lesson's own words in it: say or do every part, in that order. "
                    "It runs circuits on the simulator only, keeps the "
                    "student's place on this machine for the session, and never contacts IBM. What is reported has "
                    "to fit the step in hand; anything else is refused, so a step cannot be skipped.",
     "inputSchema": _schema({"course": {"type": "string", "description": "The course's name."},
                             "begin": {"type": "boolean", "description": "Start the lesson that is waiting to begin."},
                             "lesson": {"type": "string",
                                        "description": "With begin: the lesson the student names, by its number in "
                                                       "the course or its id, to begin from its start."},
                             "document": {"type": "string",
                                          "description": "The QWL document built from the student's request, as YAML."},
                             "choice": {"type": "string", "description": "The choice the student picked, as given."},
                             "met": {"type": "boolean",
                                     "description": "Whether the student's typed answer met the step's rule."},
                             "answer": {"type": "string", "description": "With met: the student's words."},
                             "hint": {"type": "boolean",
                                      "description": "The student asked for a hint at the step in hand."}},
                            ["course"])},
    {"name": "qwl_collect", "fn": agent.collect, "read_only": False,
     "description": "Progress and results of a submitted run: the backend it is on (for least_busy, the machine that "
                    "was chosen), IBM job IDs, finished tasks and, once complete, the outputs. For a run that is "
                    "'waiting', each call asks IBM about the job; when it has finished, the call fetches the result "
                    "and carries the run on (submitting its next job, if the approved plan has one). Without "
                    "run_id it lists recent runs from their records, simulations included, each with its run_id, "
                    "start time, target, seed, status and outputs, so that runs can be compared; a simulation is "
                    "repeated exactly by giving qwl_simulate its seed. With resume=true it continues a failed or "
                    "interrupted run without resubmitting jobs that were already submitted.",
     "inputSchema": _schema({"run_id": {"type": "string"}, "resume": {"type": "boolean", "default": False}})},
]
_BY_NAME = {t["name"]: t for t in TOOLS}


def _listing():
    out = []
    for t in TOOLS:
        out.append({"name": t["name"], "description": t["description"], "inputSchema": t["inputSchema"],
                    "annotations": {"readOnlyHint": t["read_only"], "destructiveHint": False,
                                    "openWorldHint": bool(t.get("open_world"))}})
    return out


def _call(name, arguments):
    tool = _BY_NAME.get(name)
    if tool is None:
        return _result({"error": f"unknown tool '{name}'"}, True)
    allowed = tool["inputSchema"]["properties"]
    unknown = sorted(set(arguments) - set(allowed))
    if unknown:
        return _result({"error": f"unknown argument(s) {unknown}; {name} takes {sorted(allowed)}"}, True)
    try:
        return _result(tool["fn"](**arguments), False)
    except agent.ToolError as e:
        return _result({"error": str(e)}, True)
    except Exception as e:  # a bug here must not take the server down or leak a traceback into the protocol
        traceback.print_exc(file=sys.stderr)
        return _result({"error": f"{type(e).__name__}: {e}"}, True)


def _result(payload, is_error):
    return {"content": [{"type": "text", "text": json.dumps(payload, indent=2, default=str)}],
            "structuredContent": json.loads(json.dumps(payload, default=str)), "isError": is_error}


def handle(message):
    """One JSON-RPC message in; the reply out, or None for a notification."""
    method, ident = message.get("method"), message.get("id")
    if ident is None:
        return None                                        # notifications get no reply
    params = message.get("params") or {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        result = {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": "qwl", "title": "QWL quantum workloads", "version": __version__},
                  "instructions": INSTRUCTIONS}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": _listing()}
    elif method == "tools/call":
        result = _call(params.get("name"), params.get("arguments") or {})
    else:
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def serve(allow_submit=False, stdin=None, stdout=None, allow_templates=False, managed_standin=None,
          allow_course_code=False):
    """Serve MCP on standard input and output until the client closes the connection."""
    agent.ALLOW_SUBMIT = bool(allow_submit)
    agent.ALLOW_TEMPLATES = bool(allow_templates)
    agent.ALLOW_COURSE_CODE = bool(allow_course_code)
    agent.MANAGED_STANDIN = None
    if managed_standin:
        agent.MANAGED_STANDIN = str(managed_standin)
        agent.simulation_standin()          # a folder that is not a stand-in, or one with a QPU, stops it here
    stdin = stdin or sys.stdin
    wire = stdout or sys.stdout
    sys.stdout = sys.stderr                                # nothing but protocol messages may reach the wire
    print(f"qwl {__version__} MCP server ready; QPU submission {'ENABLED' if allow_submit else 'disabled'}; "
          f"runs under templates {'ENABLED' if allow_templates else 'disabled'}; "
          f"managed workflows simulated {'on the stand-in in ' + agent.MANAGED_STANDIN if managed_standin else 'nowhere'}; "
          f"files under {agent.home()}",
          file=sys.stderr, flush=True)
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            batch = message if isinstance(message, list) else [message]
            replies = [r for r in (handle(m) for m in batch if isinstance(m, dict)) if r is not None]
            reply = (replies if isinstance(message, list) else replies[0]) if replies else None
        if reply is not None:
            wire.write(json.dumps(reply, separators=(",", ":"), ensure_ascii=False) + "\n")
            wire.flush()
