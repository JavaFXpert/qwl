"""Workloads deployed as IBM managed workflows: what the generated deploy.py asks IBM to install, and what it
does before it uploads anything.

Nothing here contacts IBM. ``qiskit_ibm_catalog`` and ``qiskit_serverless`` are replaced by small stand-ins
written into a folder of the test, which the generated scripts import in their place.
"""

import importlib.util
import json
import os
import pathlib
import subprocess
import sys
from importlib import metadata

import pytest
import yaml

from qwl import agent, cli, mcp_server, targets
from qwl.cli import write
from qwl.loader import load, merge
from qwl.validate import analyze

ROOT = pathlib.Path(__file__).resolve().parents[1]
EX = ROOT / "examples"


def have(*mods):
    return all(importlib.util.find_spec(m) is not None for m in mods)


scripts = pytest.mark.skipif(not have("qiskit", "numpy"), reason="generated scripts need qiskit and numpy")

WORKFLOW = """
qwl: "0.3"
name: n2
requires: {python: {pyyaml: "", jsonschema: ">=4.18", not-a-real-package-xyz: ""}}
runtime: {type: managed_workflow, title: n2-sqd, include: [chem.py]}
circuits:
  c:
    qubits: 2
    ops:
      - h: 0
      - cx: [0, 1]
      - measure_all
tasks:
  s: {sample: c, shots: 100}
  e: {compute: {python: "chem:energy"}, args: {counts: "${tasks.s.counts}"}}
outputs: {energy: "${tasks.e.result}"}
"""
CHEM = "def energy(counts):\n    return float(sum(counts.values()))\n"

# A stand-in for qiskit_ibm_catalog. It writes down what it is asked to do, and is told how to behave by a file.
CATALOG = '''
import json, os, pathlib

HERE = pathlib.Path(__file__).resolve().parent
LOG, TOLD = HERE / "log.jsonl", HERE / "behaviour.json"


def told():
    return json.loads(TOLD.read_text()) if TOLD.exists() else {}


def note(**entry):
    with open(LOG, "a") as fh:
        fh.write(json.dumps(entry, default=str) + "\\n")


class ManagedWorkflow:
    def __init__(self, **kw):
        self.kw, self.title = kw, kw["title"]


class _Entry:
    def __init__(self, requirement, status, note_):
        self.requirement, self.status, self.note = requirement, status, note_


class _Job:
    def __init__(self, job_id):
        self.job_id = job_id

    def status(self):
        return told().get("status", "DONE")

    def in_terminal_state(self):
        return self.status().split(":")[0] in ("DONE", "ERROR", "CANCELED")

    def error_message(self):
        return told().get("error", "")

    def wait_for_final_state(self):
        note(event="wait", job=self.job_id)

    def result(self):
        note(event="result", job=self.job_id)
        if told().get("result_fails"):
            raise RuntimeError(told()["result_fails"])
        return told().get("result", {"energy": 100.0})


class _Runnable:
    def __init__(self, workflow):
        self.title = workflow.title

    def run(self, **arguments):
        note(event="run", arguments=arguments)
        return _Job("job-1")


class ManagedWorkflowClient:
    def __init__(self, *args, **kw):
        note(event="client")
        if told().get("client_fails"):
            raise RuntimeError(told()["client_fails"])

    def compute_profile(self, *args, **kw):
        return {"profile": kw or args}

    def upload(self, workflow):
        note(event="upload", **{k: v for k, v in workflow.kw.items() if k != "sizes_map"})
        return _Runnable(workflow)

    def job(self, job_id):
        note(event="job", job=job_id)
        return _Job(job_id)


def _report(self, requirements):
    note(event="dependency_report", requirements=requirements)
    image, out = told().get("image", {}), []
    for requirement in requirements:
        name = requirement.split("=")[0].split(">")[0].split("<")[0]
        if name not in image:
            out.append(_Entry(requirement, "bring", "not in image"))
        elif "==" in requirement and requirement.split("==")[1] != image[name]:
            out.append(_Entry(requirement, "clash", f"image ships {name}=={image[name]}"))
        else:
            out.append(_Entry(requirement, "baked", f"already in image ({name}=={image[name]})"))
    return out


if not told().get("old_client"):
    ManagedWorkflowClient.dependency_report = _report
'''


@pytest.fixture
def ibm(tmp_path, monkeypatch):
    """Stand-ins for IBM's client packages, first on the path of every process the test starts."""
    stubs = tmp_path / "stubs"
    (stubs / "qiskit_ibm_catalog").mkdir(parents=True)
    (stubs / "qiskit_ibm_catalog" / "__init__.py").write_text(CATALOG)
    monkeypatch.setenv("PYTHONPATH", str(stubs) + os.pathsep + os.environ.get("PYTHONPATH", ""))

    class Stand:
        folder = stubs / "qiskit_ibm_catalog"

        def behave(self, **how):
            (self.folder / "behaviour.json").write_text(json.dumps(how))

        def log(self):
            path = self.folder / "log.jsonl"
            return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

        def forget(self):
            (self.folder / "log.jsonl").unlink(missing_ok=True)

    return Stand()


def compiled(tmp_path, text=WORKFLOW, **target):
    (tmp_path / "chem.py").write_text(CHEM)
    path = tmp_path / "n2.qwl.yaml"
    path.write_text(text)
    doc = load(path)
    a = analyze(merge(doc, {"target": target}) if target else doc)
    assert a.ok, a.errors
    write(a, tmp_path / "build")
    return a, tmp_path / "build"


def deploy(build, *args):
    return subprocess.run([sys.executable, str(build / "deploy.py"), *args], capture_output=True, text=True)


# ------------------------------------------------------------- what IBM is asked to install
def test_deploy_py_declares_the_workloads_dependencies_pinned(tmp_path, capsys):
    """deploy.py built ManagedWorkflow(...) without dependencies, so the packages under 'requires' never reached
    IBM and the uploaded workflow failed when its entrypoint imported them."""
    a, build = compiled(tmp_path)
    text = (build / "deploy.py").read_text()
    wanted = [f"jsonschema>=4.18",                                  # the document's own specifier is kept
              "not-a-real-package-xyz",                             # not installed here: nothing to pin it to
              f"pyyaml=={metadata.version('pyyaml')}",              # pinned to what is installed where it was compiled
              f"qiskit-aer=={metadata.version('qiskit-aer')}"]      # the generated code needs it on a simulator target
    assert targets.dependencies(a)[0] == wanted
    listed = text.split("DEPENDENCIES = [")[1].split("]")[0]
    assert [line.strip().strip(",").strip("'") for line in listed.strip().splitlines()] == wanted
    assert "dependencies=DEPENDENCIES," in text
    assert "not-a-real-package-xyz is not installed here" in capsys.readouterr().err       # said when compiling
    # What the managed environment is built around is not asked for: IBM chose those versions.
    assert not any(d.split("=")[0] in ("qiskit", "numpy", "qiskit-ibm-catalog") for d in wanted)
    requirements = (build / "requirements.txt").read_text().split()
    assert set(wanted) <= set(requirements) and "qiskit>=2.3" in requirements and "numpy" in requirements

    # A hardware target needs no simulator; an addon a compute task calls is found without being listed.
    doc = yaml.safe_load(WORKFLOW)
    doc["tasks"]["e"]["compute"]["python"] = "ffsim:random.random_state_vector"
    doc["requires"] = {"python": {"numpy": ">=2"}}
    on_hardware = analyze(merge(doc, {"target": {"backend": "ibm_kingston"}}))
    assert on_hardware.ok, on_hardware.errors
    names = [d.split("=")[0].split(">")[0] for d in targets.dependencies(on_hardware)[0]]
    assert names == ["ffsim", "numpy"]                              # numpy: because the workload asked for it itself
    # Other runtimes are as they were: no pins in their requirements.txt.
    plain = yaml.safe_load(WORKFLOW)
    del plain["runtime"]
    assert "pyyaml\n" in targets.requirements(analyze(plain))


def test_a_conflicting_dependency_is_reported_before_anything_is_uploaded(tmp_path, ibm):
    _, build = compiled(tmp_path, WORKFLOW.replace(", not-a-real-package-xyz: \"\"", ""))
    mine = metadata.version("pyyaml")
    ibm.behave(image={"pyyaml": "5.0", "jsonschema": "4.20"})        # IBM ships another pyyaml than the one pinned
    refused = deploy(build)
    assert refused.returncode == 2
    assert f"pyyaml=={mine}" in refused.stdout and "CONFLICT" in refused.stdout and "image ships pyyaml==5.0" in refused.stdout
    assert f"not uploaded: 1 package(s) conflict with what IBM's environment holds: pyyaml=={mine}" in refused.stderr
    assert [e["event"] for e in ibm.log()] == ["client", "dependency_report"]              # checked, and stopped there
    assert "there already" in refused.stdout and "to be installed" in refused.stdout       # the others are listed too

    ibm.forget()
    forced = deploy(build, "--ignore-conflicts", "--no-run")
    assert forced.returncode == 0 and [e["event"] for e in ibm.log()] == ["client", "dependency_report", "upload"]

    ibm.forget()
    ibm.behave(image={"pyyaml": mine})                                # nothing conflicts: uploaded with the list
    ran = deploy(build, "--set", "shots=7")
    assert ran.returncode == 0, ran.stderr
    events = ibm.log()
    assert [e["event"] for e in events] == ["client", "dependency_report", "upload", "run", "wait", "result"]
    upload = events[2]
    assert upload["dependencies"] == ["jsonschema>=4.18", f"pyyaml=={mine}", f"qiskit-aer=={metadata.version('qiskit-aer')}"]
    assert upload["title"] == "n2-sqd" and upload["entrypoint"] == "entrypoint.py" and events[3]["arguments"] == {"shots": 7}
    assert "uploaded: n2-sqd" in ran.stdout and "job: job-1" in ran.stdout and '"energy": 100.0' in ran.stdout

    ibm.forget()
    ibm.behave(old_client=True)                                       # a client that cannot compare: said, and uploaded
    old = deploy(build, "--no-run")
    assert old.returncode == 0 and "cannot compare them with IBM's environment" in old.stdout
    assert [e["event"] for e in ibm.log()] == ["client", "upload"]


# A stand-in for qiskit_serverless, as the entrypoint uses it inside a managed workflow job.
SERVERLESS = '''
import json, os, pathlib

OUT = pathlib.Path(os.environ["QWL_TEST_SERVERLESS_OUT"])


class Job:
    MAPPING, OPTIMIZING_HARDWARE, EXECUTING_QPU, POST_PROCESSING = "MAPPING", "OPTIMIZING", "EXECUTING", "POST"


def get_arguments():
    return {}


def update_status(status):
    with open(OUT.with_suffix(".stages"), "a") as fh:
        fh.write(status + "\\n")


def save_result(result):
    OUT.write_text(json.dumps(result))
'''


@scripts
@pytest.mark.skipif(not have("qiskit_aer"), reason="qiskit-aer not installed")
def test_the_managed_entrypoint_checks_its_packages_before_its_first_task(tmp_path, ibm, monkeypatch):
    """The preflight runs at the start of the entrypoint too: a missing package stops the job at once."""
    (ibm.folder.parent / "qiskit_serverless").mkdir()
    (ibm.folder.parent / "qiskit_serverless" / "__init__.py").write_text(SERVERLESS)
    monkeypatch.setenv("QWL_TEST_SERVERLESS_OUT", str(tmp_path / "saved.json"))
    monkeypatch.setenv("QWL_STATE_DIR", str(tmp_path / "state"))
    _, build = compiled(tmp_path)
    entry = [sys.executable, str(build / "source" / "entrypoint.py")]
    missing = subprocess.run(entry, capture_output=True, text=True, env=dict(os.environ, PYTHONWARNINGS="ignore"))
    assert missing.returncode != 0 and not (tmp_path / "saved.json").exists()
    assert "cannot start: requires.python.not-a-real-package-xyz: not-a-real-package-xyz is not installed here" in missing.stderr
    assert not (tmp_path / "saved.stages").exists()                   # no task had begun
    events = [json.loads(line)["event"] for line in (tmp_path / "state" / "events.jsonl").read_text().splitlines()]
    assert events == ["run_started", "run_failed"]

    _, build = compiled(tmp_path, WORKFLOW.replace(", not-a-real-package-xyz: \"\"", ""))
    monkeypatch.setenv("QWL_STATE_DIR", str(tmp_path / "state2"))
    ran = subprocess.run(entry, capture_output=True, text=True, env=dict(os.environ, PYTHONWARNINGS="ignore"))
    assert ran.returncode == 0, ran.stderr[-1500:]
    assert json.loads((tmp_path / "saved.json").read_text()) == {"energy": 100.0}         # chem.py was uploaded beside it
    assert (build / "source" / "chem.py").exists()


# --------------------------------------------------------------- hosts that cannot be reached
def test_deploy_py_names_the_host_it_could_not_reach(tmp_path, ibm):
    """A blocked host looked like a credentials problem at the start, and like a lost result at the end."""
    _, build = compiled(tmp_path, WORKFLOW.replace(", not-a-real-package-xyz: \"\"", ""))
    ibm.behave(client_fails="Credentials couldn't be verified: | Message: Could not reach the Functions service.")
    blocked = deploy(build)
    assert blocked.returncode == 3 and "Traceback" not in blocked.stderr
    assert "error: could not connect to IBM: qiskit-serverless.quantum.ibm.com could not be reached from here" in blocked.stderr
    assert "not of the key" in blocked.stderr and "(the client reported: RuntimeError: Credentials couldn't" in blocked.stderr
    assert [e["event"] for e in ibm.log()] == ["client"]                # nothing was uploaded

    ibm.forget()
    ibm.behave(result_fails="HTTPSConnectionPool(host='s3.us-east.cloud-object-storage.appdomain.cloud', port=443): "
                            "Max retries exceeded (Caused by ProxyError('Tunnel connection failed: 403 Forbidden'))")
    lost = deploy(build)
    assert lost.returncode == 3 and "status: DONE" in lost.stdout
    assert "job job-1 ended (DONE) and its result could not be downloaded" in lost.stderr
    assert "s3.us-east.cloud-object-storage.appdomain.cloud could not be reached from here" in lost.stderr
    ibm.forget()
    ibm.behave(client_fails="401 Unauthorized: the token was refused")   # that one is the key: left as the client says it
    refused = deploy(build)
    assert refused.returncode != 0 and "could not be reached" not in refused.stderr and "401 Unauthorized" in refused.stderr


@scripts
def test_a_run_says_which_host_it_could_not_reach(tmp_path):
    (tmp_path / "net.py").write_text(
        "def call():\n    raise ConnectionError(\"HTTPSConnectionPool(host='quantum.cloud.ibm.com', port=443): Max retries "
        "exceeded (Caused by ProxyError('Tunnel connection failed: 403 Forbidden'))\")\n")
    path = tmp_path / "w.qwl.yaml"
    path.write_text('qwl: "0.3"\nname: net\ntasks: {t: {compute: {python: "net:call"}}}\n')
    a = analyze(load(path))
    write(a, tmp_path / "build")
    env = dict(os.environ, QWL_STATE_DIR=str(tmp_path / "state"), QWL_BRIEF_ERRORS="1", PYTHONWARNINGS="ignore")
    brief = subprocess.run([sys.executable, str(tmp_path / "build" / "workload.py")], capture_output=True, text=True, env=env)
    assert brief.returncode != 0 and "error: task t: ConnectionError" in brief.stderr
    assert "hint: quantum.cloud.ibm.com could not be reached from here" in brief.stderr and "Traceback" not in brief.stderr
    del env["QWL_BRIEF_ERRORS"]
    full = subprocess.run([sys.executable, str(tmp_path / "build" / "workload.py")], capture_output=True, text=True, env=env)
    assert "Traceback" in full.stderr and "[qwl] hint: quantum.cloud.ibm.com could not be reached" in full.stderr


# ------------------------------------------- approval, run records and collecting for managed workflows
ON_A_QPU = WORKFLOW.replace(", not-a-real-package-xyz: \"\"", "")


@pytest.fixture
def account(tmp_path, monkeypatch, ibm):
    """An account that looks set up, a home for runs, and nobody at IBM to ask: only the stand-in client answers."""
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "stand-in-key-for-this-test")
    monkeypatch.chdir(tmp_path)

    def nobody(arguments, timeout=90):
        raise agent.ToolError("IBM is not asked in this test")

    monkeypatch.setattr(agent, "_ask_ibm", nobody)
    (tmp_path / "chem.py").write_text(CHEM)
    path = tmp_path / "n2.qwl.yaml"
    path.write_text(ON_A_QPU)
    return path


@scripts
def test_a_managed_workflow_on_a_qpu_needs_the_approval_code_of_its_plan(tmp_path, ibm, account, capsys):
    """A workflow compiled with --backend used QPU time through deploy.py with no plan shown and no approval code."""
    path, out = account, str(tmp_path / "out")
    planned = agent.plan(path=str(path), backend="ibm_kingston")
    code = planned["approval_code"]
    assert planned["upload"]["title"] == "n2-sqd" and planned["upload"]["files"] == ["entrypoint.py", "chem.py"]
    assert planned["upload"]["dependencies"][0] == "jsonschema>=4.18"
    assert "managed workflow 'n2-sqd', as it would be uploaded to IBM:" in planned["plan"] and "'qwl deploy'" in planned["next"]
    assert cli.main(["plan", str(path), "--backend", "ibm_kingston"]) == 0
    assert f"approval:  {code}  (pass it to qwl deploy as --approve CODE)" in capsys.readouterr().out
    # The code covers what is uploaded: the included files and the list of packages, with the entrypoint.
    (tmp_path / "chem.py").write_text(CHEM + "# changed\n")
    assert agent.plan(path=str(path), backend="ibm_kingston")["approval_code"] != code
    (tmp_path / "chem.py").write_text(CHEM)
    path.write_text(ON_A_QPU.replace('jsonschema: ">=4.18"', 'jsonschema: ">=4.19"'))
    assert agent.plan(path=str(path), backend="ibm_kingston")["approval_code"] != code
    path.write_text(ON_A_QPU)
    assert agent.plan(path=str(path), backend="ibm_kingston")["approval_code"] == code

    # Compiled without the code: the bundle uploads, and does not run.
    assert cli.main(["compile", str(path), "--backend", "ibm_kingston", "-o", out]) == 0
    assert "deploy.py uploads it (--no-run) but does not run it" in capsys.readouterr().err
    build = pathlib.Path(out)
    assert "APPROVAL = None" in (build / "deploy.py").read_text() and "QPU = 'ibm_kingston'" in (build / "deploy.py").read_text()
    refused = deploy(build)
    assert refused.returncode == 4 and ibm.log() == []                       # refused before IBM was contacted at all
    assert "not run. Running this workflow uses QPU time on ibm_kingston" in refused.stderr and "--approve CODE" in refused.stderr
    only = deploy(build, "--no-run")                                         # uploading alone needs no code, and says what
    assert only.returncode == 0 and [e["event"] for e in ibm.log()] == ["client", "dependency_report", "upload"]
    assert "uploading 'n2-sqd': the entrypoint and 1 other file(s) of source/ (chem.py, entrypoint.py); 2 package(s) for " \
           "IBM to install; its quantum tasks run on ibm_kingston" in only.stdout

    # With a code that is not the plan's, nothing is written; with the plan's, the bundle runs.
    assert cli.main(["compile", str(path), "--backend", "ibm_kingston", "-o", out, "--approve", "0" * 12]) == 1
    assert "--approve does not match" in capsys.readouterr().err
    assert cli.main(["compile", str(path), "--backend", "ibm_kingston", "-o", out, "--approve", code]) == 0
    assert f"APPROVAL = {code!r}" in (build / "deploy.py").read_text()
    entry = (build / "source" / "entrypoint.py").read_text()
    assert "APPROVED_CIRCUITS = {'c': '" + planned["circuit_details"]["c"]["sha256"] + "'}" in entry
    ibm.forget()
    ran = deploy(build, "--no-wait")
    assert ran.returncode == 0 and [e["event"] for e in ibm.log()][-1] == "run" and "job: job-1" in ran.stdout
    assert "python deploy.py --job job-1" in ran.stdout
    # A simulator inside the managed environment uses no QPU time: no code, and --approve is not for it.
    assert cli.main(["compile", str(path), "-o", str(tmp_path / "sim")]) == 0
    assert "QPU = None" in (tmp_path / "sim" / "deploy.py").read_text()
    assert "APPROVED_CIRCUITS = {}" in (tmp_path / "sim" / "source" / "entrypoint.py").read_text()
    assert deploy(tmp_path / "sim", "--no-wait").returncode == 0
    assert cli.main(["compile", str(path), "-o", str(tmp_path / "sim"), "--approve", code]) == 1


@scripts
def test_qwl_deploy_records_the_run_and_collect_fetches_its_result(tmp_path, ibm, account, capsys):
    """deploy.py ran, waited and downloaded in one go: when the download failed, the result was out of reach."""
    path = account
    hardware = ["deploy", str(path), "--backend", "ibm_kingston"]
    assert cli.main(hardware) == 1 and ibm.log() == []                        # no code: nothing is uploaded or run
    assert "needs the approval code of its plan" in capsys.readouterr().err
    assert cli.main(hardware + ["--approve", "0" * 12]) == 1 and ibm.log() == []
    capsys.readouterr()
    code = agent.plan(path=str(path), backend="ibm_kingston")["approval_code"]

    ibm.behave(status="QUEUED")
    assert cli.main(hardware + ["--approve", code, "--json"]) == 0
    first = json.loads(capsys.readouterr().out)
    run_id = first["run_id"]
    assert first["status"] == "waiting" and first["kind"] == "managed workflow" and first["uploaded"] == "n2-sqd"
    assert first["jobs"] == [{"task": "(workflow)", "job_id": "job-1"}]        # the job's ID, at once
    assert first["waiting_for"] == {"task": "(workflow)", "job_id": "job-1", "job_status": "submitted"}
    assert [e["event"] for e in ibm.log()] == ["client", "dependency_report", "upload", "run"]    # and no waiting
    run_dir = agent.home() / "runs" / run_id
    record = json.loads((run_dir / "run.json").read_text())
    assert record["approval_code"] == code and record["backend"] == "ibm_kingston" and "stand-in-key" not in json.dumps(record)
    assert f"APPROVAL = {code!r}" in (run_dir / "build" / "deploy.py").read_text()

    ibm.behave(status="RUNNING: EXECUTING_QPU")                                # collect asks IBM where the job stands
    running = agent.collect(run_id)
    assert running["status"] == "waiting" and running["waiting_for"]["job_status"] == "RUNNING: EXECUTING_QPU"
    # The job ends, and its result cannot be downloaded: the run stays collectable, and says what was not reached.
    ibm.behave(status="DONE", result_fails="HTTPSConnectionPool(host='s3.us-east.cloud-object-storage.appdomain.cloud', "
                                           "port=443): Max retries exceeded (Caused by ProxyError('Tunnel connection failed'))")
    lost = agent.collect(run_id)
    assert lost["status"] == "waiting" and lost["waiting_for"]["job_status"] == "DONE"
    assert "its result could not be downloaded. The result is kept at IBM" in lost["error"]
    assert "s3.us-east.cloud-object-storage.appdomain.cloud could not be reached from here" in lost["error"]
    ibm.behave(status="DONE", result={"energy": -1.5})                         # the host is allowed: collect again
    ibm.forget()
    assert cli.main(["collect", run_id, "--json"]) == 0
    done = json.loads(capsys.readouterr().out)
    assert done["status"] == "completed" and done["outputs"] == {"energy": -1.5}
    assert [e["event"] for e in ibm.log()] == ["client", "job", "result"]      # it fetched a job: no upload, no run
    ibm.forget()
    assert agent.collect(run_id)["outputs"] == {"energy": -1.5} and ibm.log() == []     # and is not asked for again
    assert run_id in [r["run_id"] for r in agent.collect()["runs"]]            # listed with the other runs

    ibm.behave(status="ERROR", error="ModuleNotFoundError: No module named 'pyscf'")
    assert cli.main(hardware + ["--approve", code, "--json"]) == 0
    second = json.loads(capsys.readouterr().out)["run_id"]
    failed = agent.collect(second)
    assert failed["status"] == "failed" and "ended as ERROR: ModuleNotFoundError: No module named 'pyscf'" in failed["error"]

    ibm.forget()                                                               # uploading alone: no code, and no job
    assert cli.main(hardware + ["--no-run", "--json"]) == 0
    sent = json.loads(capsys.readouterr().out)
    assert sent["status"] == "uploaded" and sent["jobs"] == [] and [e["event"] for e in ibm.log()][-1] == "upload"
    ibm.behave(status="DONE", result={"energy": 100.0})                        # a simulator target needs no code
    assert cli.main(["deploy", str(path), "--json"]) == 0
    simulated = json.loads(capsys.readouterr().out)
    assert simulated["status"] == "waiting" and simulated["backend"] is None
    assert agent.collect(simulated["run_id"])["outputs"] == {"energy": 100.0}

    # The tools do not deploy: they say who does. And 'qwl deploy' is for managed workflows only.
    agent.ALLOW_SUBMIT = True
    try:
        called = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "qwl_submit", "arguments": {"path": str(path), "backend": "ibm_kingston", "approval_code": code}}})
    finally:
        agent.ALLOW_SUBMIT = False
    assert called["result"]["isError"] and "the person deploys it with 'qwl deploy'" in called["result"]["structuredContent"]["error"]
    assert cli.main(["deploy", str(EX / "01-bell.qwl.yaml")]) == 1
    assert "needs runtime: {type: managed_workflow}" in capsys.readouterr().err


def test_deploy_py_fetches_the_result_of_an_earlier_job(tmp_path, ibm):
    """The generated files work on their own: --job fetches a job's result, and uploads and runs nothing."""
    _, build = compiled(tmp_path, ON_A_QPU)
    ibm.behave(status="DONE", result={"energy": -2.0})
    fetched = deploy(build, "--job", "job-7", "--record", str(tmp_path / "record.json"))
    assert fetched.returncode == 0 and '"energy": -2.0' in fetched.stdout and "status: DONE" in fetched.stdout
    assert [e["event"] for e in ibm.log()] == ["client", "job", "wait", "result"]
    assert json.loads((tmp_path / "record.json").read_text()) == {"job_id": "job-7", "job_status": "DONE",
                                                                  "result": {"energy": -2.0}, "error": None}
    ibm.forget()
    ibm.behave(status="RUNNING")
    early = deploy(build, "--job", "job-7", "--no-wait")
    assert early.returncode == 0 and "job job-7 has not ended. Ask again with:  python deploy.py --job job-7" in early.stdout
    assert [e["event"] for e in ibm.log()] == ["client", "job"]
    ibm.behave(status="DONE", result_fails="HTTPSConnectionPool(host='s3.eu-de.cloud-object-storage.appdomain.cloud', "
                                           "port=443): Max retries exceeded")
    lost = deploy(build)                                                      # the whole of it, and the download fails
    assert lost.returncode == 3 and "job: job-1" in lost.stdout
    assert "The result is kept at IBM: fetch it with  python deploy.py --job job-1" in lost.stderr
    assert "s3.eu-de.cloud-object-storage.appdomain.cloud could not be reached from here" in lost.stderr


FROM_A_FILE = """
qwl: "0.3"
name: fitted
runtime: {type: managed_workflow, title: fitted, include: [ansatz.py, fit.json]}
circuits:
  lucj: {python: "ansatz:build"}
tasks:
  s: {sample: lucj, shots: 64}
outputs: {shots: "${tasks.s.counts}"}
"""
ANSATZ = """
import json
import pathlib

import qiskit


def build():
    angle = json.loads((pathlib.Path(__file__).parent / "fit.json").read_text())["angle"]
    qc = qiskit.QuantumCircuit(2)
    qc.ry(angle, 0)
    qc.cx(0, 1)
    qc.measure_all()
    return qc
"""
# qiskit_serverless inside the job, with a quantum computer that is a simulated device here.
SERVERLESS_WITH_A_DEVICE = SERVERLESS + """

def get_runtime_service():
    from qiskit_ibm_runtime.fake_provider import FakeManilaV2

    class Service:
        def backend(self, name, **options):
            return FakeManilaV2()

    return Service()
"""


@scripts
@pytest.mark.skipif(not have("qiskit_ibm_runtime", "qiskit_aer"), reason="needs the IBM primitives in local mode")
def test_an_approved_workflow_checks_the_circuits_it_builds_at_ibm_before_any_task(tmp_path, ibm, account, capsys, monkeypatch):
    """The entrypoint builds its circuits where it runs. They have to be the ones of the plan that was approved."""
    (tmp_path / "ansatz.py").write_text(ANSATZ)
    (tmp_path / "fit.json").write_text('{"angle": 0.3}')
    path = tmp_path / "fitted.qwl.yaml"
    path.write_text(FROM_A_FILE)
    code = agent.plan(path=str(path), backend="ibm_kingston")["approval_code"]
    out = tmp_path / "out"
    assert cli.main(["compile", str(path), "--backend", "ibm_kingston", "-o", str(out), "--approve", code]) == 0
    capsys.readouterr()
    (ibm.folder.parent / "qiskit_serverless").mkdir()
    (ibm.folder.parent / "qiskit_serverless" / "__init__.py").write_text(SERVERLESS_WITH_A_DEVICE)
    monkeypatch.setenv("QWL_TEST_SERVERLESS_OUT", str(tmp_path / "saved.json"))
    entry = [sys.executable, str(out / "source" / "entrypoint.py")]

    def run(state):
        env = dict(os.environ, QWL_STATE_DIR=str(tmp_path / state), PYTHONWARNINGS="ignore")
        return subprocess.run(entry, capture_output=True, text=True, env=env)

    same = run("state-same")
    assert same.returncode == 0, same.stderr[-2000:]
    assert sum(json.loads((tmp_path / "saved.json").read_text())["shots"].values()) == 64
    (tmp_path / "saved.json").unlink()
    (out / "source" / "fit.json").write_text('{"angle": 0.9}')              # what is built there is not what was planned
    other = run("state-other")
    assert other.returncode != 0 and not (tmp_path / "saved.json").exists()
    assert "cannot start: circuit 'lucj' as built here is not what the approved plan holds, so nothing was run and no " \
           "QPU time was used" in other.stderr
    events = [json.loads(line)["event"] for line in (tmp_path / "state-other" / "events.jsonl").read_text().splitlines()]
    assert events == ["run_started", "run_failed"]                           # stopped before its first task
