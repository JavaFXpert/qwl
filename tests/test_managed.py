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

from qwl import cli, targets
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
    assert "its result could not be downloaded (job job-1): s3.us-east.cloud-object-storage.appdomain.cloud could not be " \
           "reached from here" in lost.stderr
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
