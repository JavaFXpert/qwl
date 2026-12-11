"""Workloads deployed as IBM managed workflows: what the generated deploy.py asks IBM to install, and what it
does before it uploads anything.

Nothing here contacts IBM. ``qiskit_ibm_catalog`` and ``qiskit_serverless`` are replaced by small stand-ins
written into a folder of the test, which the generated scripts import in their place.
"""

import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
from importlib import metadata

import pytest
import yaml

from qwl import agent, cli, mcp_server, targets, wheels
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
LOG, TOLD, AREA, FILES = HERE / "log.jsonl", HERE / "behavior.json", HERE / "area", HERE / "files"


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
        import shutil                     # as at IBM: the working directory is added to what an earlier upload left
        shutil.copytree(workflow.kw["working_dir"], FILES, dirs_exist_ok=True)
        return _Runnable(workflow)

    def files(self, function):
        names = sorted(str(p.relative_to(FILES)) for p in FILES.rglob("*") if p.is_file()) if FILES.exists() else []
        note(event="files", title=function.title, files=names)
        return names

    def file_delete(self, file, function):
        (FILES / file).unlink()
        note(event="file_delete", title=function.title, file=file)

    def job(self, job_id):
        note(event="job", job=job_id)
        return _Job(job_id)

    # The workflow's wheel area at IBM is a folder here: what the entrypoint finds at /function_user_data/wheels.
    def add_wheels(self, function, patterns):
        import glob, shutil
        AREA.mkdir(exist_ok=True)
        names = []
        for pattern in patterns:
            for path in sorted(glob.glob(pattern)):
                shutil.copy(path, AREA / os.path.basename(path))
                names.append(os.path.basename(path))
        note(event="add_wheels", title=function.title, wheels=names)
        return names

    def list_wheels(self, function):
        names = sorted(p.name for p in AREA.glob("*.whl")) if AREA.exists() else []
        note(event="list_wheels", title=function.title, wheels=names)
        return names

    def remove_wheels(self, function, names):
        for name in names:
            (AREA / name).unlink()
        note(event="remove_wheels", title=function.title, wheels=list(names))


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
            (self.folder / "behavior.json").write_text(json.dumps(how))

        def log(self):
            path = self.folder / "log.jsonl"
            return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

        def forget(self):
            (self.folder / "log.jsonl").unlink(missing_ok=True)

        @property
        def area(self):
            return self.folder / "area"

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


def saved_outputs(tmp_path):
    """The outputs a managed run saved, without what it said about itself (_qwl)."""
    saved = json.loads((tmp_path / "saved.json").read_text())
    saved.pop("_qwl")
    return saved


def deploy(build, *args):
    return subprocess.run([sys.executable, str(build / "deploy.py"), *args], capture_output=True, text=True)


# ------------------------------------------------------- what the workflow takes from IBM's image, and uploads
@pytest.fixture
def wheelhouse(tmp_path, monkeypatch):
    """A folder of wheels that stands for PyPI: nothing is downloaded."""
    folder = tmp_path / "wheelhouse"
    make_wheel(folder, "not-a-real-package-xyz", "1.0", requires=["qwl-test-dep>=1", "pyyaml>=5", "nothing-here; python_version<'3'"])
    make_wheel(folder, "qwl-test-dep", "1.0")
    make_wheel(folder, "qwl-test-dep", "2.0")
    monkeypatch.setenv("QWL_WHEELHOUSE", str(folder))
    return folder


def test_a_managed_workflow_uploads_what_ibms_image_lacks_and_uses_the_rest(tmp_path, wheelhouse, capsys):
    """deploy.py asked IBM to install a list of pinned packages (dependencies=), which IBM ignores. What the
    managed environment lacks is uploaded as wheels now; what it has is used as it is."""
    a, build = compiled(tmp_path)
    found = wheels.resolve(a)
    assert [w["file"] for w in found["wheels"]] == ["not_a_real_package_xyz-1.0-py3-none-any.whl",
                                                    "qwl_test_dep-2.0-py3-none-any.whl"]      # and what it needs in turn
    image = wheels.image()["packages"]
    # pyyaml, jsonschema>=4.18 and qiskit-aer (for a simulator target) are in IBM's image, in versions that fit
    for name in ("pyyaml", "jsonschema", "qiskit-aer", "qiskit", "numpy"):
        assert found["image"][name] == image[name]
    text = (build / "deploy.py").read_text()
    assert "dependencies=" not in text and "DEPENDENCIES" not in text
    assert f"'not_a_real_package_xyz-1.0-py3-none-any.whl': '{found['wheels'][0]['sha256']}'" in text
    assert sorted(p.name for p in (build / "wheels").iterdir()) == [w["file"] for w in found["wheels"]]
    entry = (build / "source" / "entrypoint.py").read_text()
    assert "WHEELS = {'not_a_real_package_xyz-1.0-py3-none-any.whl'" in entry
    assert entry.index("install_wheels(WHEELS") < entry.index("import qiskit_serverless")   # before anything imports them
    requirements = (build / "requirements.txt").read_text()
    assert f"pyyaml=={image['pyyaml']}  # in IBM's image" in requirements
    assert "not-a-real-package-xyz==1.0  # uploaded as a wheel (wheelhouse)" in requirements
    assert "qiskit-ibm-catalog>=0.22  # deploy.py" in requirements                         # only deploy.py uses it here
    assert "qiskit_ibm_catalog" not in entry
    plan = (build / "plan.txt").read_text()
    assert "not_a_real_package_xyz-1.0-py3-none-any.whl  (1 kB, wheelhouse, sha256 " + found["wheels"][0]["sha256"][:12] in plan
    # Nothing to upload where the image has it all.
    (tmp_path / "plain").mkdir()
    _, plain = compiled(tmp_path / "plain", WORKFLOW.replace(", not-a-real-package-xyz: \"\"", ""))
    assert "WHEELS = {}" in (plain / "deploy.py").read_text() and not (plain / "wheels").exists()
    assert "WHEELS =" not in (plain / "source" / "entrypoint.py").read_text()
    assert "wheels:       none: IBM's environment has every package it needs" in (plain / "plan.txt").read_text()
    # Other runtimes are as they were: no pins in their requirements.txt.
    plain_doc = yaml.safe_load(WORKFLOW)
    del plain_doc["runtime"]
    assert "pyyaml\n" in targets.requirements(analyze(plain_doc))


def test_versions_are_the_local_ones_where_they_fit_ibms_image(tmp_path, wheelhouse, monkeypatch):
    def resolved(requires):
        doc = yaml.safe_load(WORKFLOW.replace(", not-a-real-package-xyz: \"\"", ""))
        doc["requires"]["python"].update(requires)
        a = analyze(doc)
        assert a.ok, a.errors
        wheels._MEMO.clear()
        return wheels.resolve(a)

    # Installed here and not in IBM's image: the version installed here is the one uploaded, not the newest.
    mine = metadata.version("pytest")
    make_wheel(wheelhouse, "pytest", mine)
    make_wheel(wheelhouse, "pytest", "999.0")
    assert [w["version"] for w in resolved({"pytest": ""})["wheels"]] == [mine]
    # A version that needs something IBM's image has in another version: the newest that fits, and said so.
    make_wheel(wheelhouse, "qwl-test-client", "1.0", requires=["qiskit-serverless>=0.30"])
    make_wheel(wheelhouse, "qwl-test-client", "2.0", requires=["qiskit-serverless>=99"])
    found = resolved({"qwl-test-client": ""})
    assert [w["file"] for w in found["wheels"]] == ["qwl_test_client-1.0-py3-none-any.whl"]
    serverless = wheels.image()["packages"]["qiskit-serverless"]
    assert found["notes"] == [f"qwl-test-client 1.0 is uploaded (2.0 needs qiskit-serverless>=99; IBM has {serverless})"]
    with pytest.raises(wheels.WheelError, match="qwl-test-client 2.0 needs qiskit-serverless>=99"):
        resolved({"qwl-test-client": "==2.0"})                 # asked for exactly that one: refused, not replaced
    # What IBM's image has in another version than the workload asks for is a conflict ...
    with pytest.raises(wheels.WheelError, match=r"requires.python needs pyyaml==5.0, and IBM's managed environment has "
                                                r"pyyaml .*--ignore-conflicts"):
        resolved({"pyyaml": "==5.0"})
    # ... unless the workload's own version is to be uploaded in its place; never for what the machinery runs on.
    monkeypatch.setenv("QWL_IGNORE_CONFLICTS", "1")
    make_wheel(wheelhouse, "pyyaml", "5.0")
    found = resolved({"pyyaml": "==5.0"})
    assert "pyyaml-5.0-py3-none-any.whl" in [w["file"] for w in found["wheels"]]
    assert any("is uploaded and is used in its place (--ignore-conflicts)" in n for n in found["notes"])
    with pytest.raises(wheels.WheelError, match="QWL never replaces it"):
        resolved({"numpy": "==1.0"})
    # Only deploy.py uses qiskit-ibm-catalog, unless the workload asks for it itself.
    make_wheel(wheelhouse, "qiskit-ibm-catalog", "0.22.0")
    monkeypatch.delenv("QWL_IGNORE_CONFLICTS")
    assert [w["name"] for w in resolved({})["wheels"]] == []
    assert [w["name"] for w in resolved({"qiskit-ibm-catalog": ""})["wheels"]] == ["qiskit-ibm-catalog"]
    # A package with no wheel for IBM's platform cannot travel: said before anything is uploaded.
    with pytest.raises(wheels.WheelError, match="qwl-not-anywhere: no wheel for IBM's managed environment"):
        resolved({"qwl-not-anywhere": ""})


def test_a_python_without_pip_is_said_as_it_is(wheelhouse, monkeypatch):
    """QWL fetches wheels with pip, and a 'uv tool install' (INSTALL.md's) gives it a Python without one. Seen there:
    every package was refused as having "no wheel for IBM's managed environment", pip's absence in brackets after
    it, with advice to build a wheel. The cause is said once, with what to do, and the installs that reach IBM
    bring pip."""
    find_spec = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec",
                        lambda name, *args, **kwargs: None if name == "pip" else find_spec(name, *args, **kwargs))
    a = analyze(yaml.safe_load(WORKFLOW))
    assert a.ok, a.errors
    wheels._MEMO.clear()
    with pytest.raises(wheels.WheelError) as refused:
        wheels.resolve(a)
    assert len(refused.value.problems) == 1, refused.value.problems
    said = refused.value.problems[0]
    assert "has no pip" in said and "ensurepip" in said and sys.executable in said
    assert "no wheel for IBM's managed environment" not in said and "Build one" not in said
    extras = (ROOT / "pyproject.toml").read_text().split("[project.optional-dependencies]")[1].split("[project.scripts]")[0]
    for extra in ("ibm", "hpc"):
        listed = re.search(rf"^{extra} = \[(.*?)^\w+ = ", extras, re.M | re.S).group(1)
        assert '"pip"' in listed, extra


def test_deploy_py_leaves_exactly_the_planned_wheels_at_ibm(tmp_path, ibm, wheelhouse):
    """IBM's installer installs every wheel in the workflow's file area: one left from an earlier upload would
    run too. deploy.py removes them, uploads the planned ones, and refuses wheels that are not the plan's."""
    _, build = compiled(tmp_path)
    ibm.area.mkdir()
    (ibm.area / "old_package-0.1-py3-none-any.whl").write_bytes(b"from an earlier upload")
    ran = deploy(build, "--no-run")
    assert ran.returncode == 0, ran.stderr
    assert [e["event"] for e in ibm.log()] == ["client", "upload", "files", "list_wheels", "remove_wheels", "add_wheels"]
    assert sorted(p.name for p in ibm.area.iterdir()) == sorted(p.name for p in (build / "wheels").iterdir())
    assert "wheels: 2 uploaded, 1 removed from an earlier upload" in ran.stdout
    assert "2 wheel(s) (not_a_real_package_xyz-1.0-py3-none-any.whl, qwl_test_dep-2.0-py3-none-any.whl)" in ran.stdout

    ibm.forget()
    changed = build / "wheels" / "qwl_test_dep-2.0-py3-none-any.whl"
    changed.write_bytes(changed.read_bytes() + b" ")                  # not the bytes the plan covers
    refused = deploy(build)
    assert refused.returncode == 5 and ibm.log() == []                 # refused before IBM is contacted
    assert "qwl_test_dep-2.0-py3-none-any.whl is not the planned file (its SHA-256 differs)" in refused.stderr
    changed.unlink()
    (build / "wheels" / "extra-1.0-py3-none-any.whl").write_bytes(b"x")
    assert "qwl_test_dep-2.0-py3-none-any.whl is missing; extra-1.0-py3-none-any.whl is there and was not planned" \
        in deploy(build).stderr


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
def test_the_managed_entrypoint_runs_only_with_the_planned_wheels(tmp_path, ibm, wheelhouse, monkeypatch):
    """At IBM, the entrypoint finds the uploaded wheels in the workflow's file area. Before anything else it checks
    that the area holds exactly the planned files, installs them, and then makes the preflight checks."""
    (ibm.folder.parent / "qiskit_serverless").mkdir()
    (ibm.folder.parent / "qiskit_serverless" / "__init__.py").write_text(SERVERLESS)
    monkeypatch.setenv("QWL_TEST_SERVERLESS_OUT", str(tmp_path / "saved.json"))
    _, build = compiled(tmp_path)
    area = tmp_path / "area"
    entry = [sys.executable, str(build / "source" / "entrypoint.py")]

    def start(state, **change):
        if area.exists():
            for old in area.iterdir():
                old.unlink()
        area.mkdir(exist_ok=True)
        for wheel in (build / "wheels").iterdir():
            (area / wheel.name).write_bytes(wheel.read_bytes() + change.get(wheel.name, b""))
        for name, data in change.get("extra", {}).items():
            (area / name).write_bytes(data)
        for name in change.get("drop", ()):
            (area / name).unlink()
        env = dict(os.environ, PYTHONWARNINGS="ignore", QISKIT_FUNCTIONS_WHEELHOUSE=str(area),
                   QWL_WHEEL_TARGET=str(tmp_path / "site"), QWL_STATE_DIR=str(tmp_path / state))
        return subprocess.run(entry, capture_output=True, text=True, env=env)

    dep = "qwl_test_dep-2.0-py3-none-any.whl"
    for state, change, said in (("changed", {dep: b" "}, f"{dep} is not the planned file (its SHA-256 differs)"),
                                ("extra", {"extra": {"old-0.1-py3-none-any.whl": b"x"}},
                                 "old-0.1-py3-none-any.whl is there and was not planned"),
                                ("missing", {"drop": [dep]}, f"{dep} is missing")):
        refused = start(state, **change)
        assert refused.returncode != 0 and not (tmp_path / "saved.json").exists()
        assert "cannot start: the uploaded wheels are not the ones of the plan, so nothing was run and no QPU time " \
               "was used: " + said in refused.stderr
        assert not (tmp_path / state).exists() and not (tmp_path / "saved.stages").exists()   # before anything ran
    ran = start("planned")
    assert ran.returncode == 0, ran.stderr[-1500:]
    assert saved_outputs(tmp_path) == {"energy": 100.0}         # chem.py was uploaded beside it
    assert (tmp_path / "site" / "not_a_real_package_xyz" / "__init__.py").exists()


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
    assert planned["upload"]["wheels"] == [] and planned["upload"]["from_image"]["jsonschema"]   # IBM's image has them all
    assert "managed workflow 'n2-sqd', as it would be uploaded to IBM:" in planned["plan"] and "'qwl deploy'" in planned["next"]
    assert cli.main(["plan", str(path), "--backend", "ibm_kingston"]) == 0
    assert f"approval:  {code}  (pass it to qwl deploy as --approve CODE)" in capsys.readouterr().out
    # The code covers what is uploaded: the included files and the wheels, with the entrypoint.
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
    assert only.returncode == 0 and [e["event"] for e in ibm.log()] == ["client", "upload", "files", "list_wheels"]
    assert "uploading 'n2-sqd': the entrypoint and 1 other file(s) of source/ (chem.py, entrypoint.py); no wheels; " \
           "its quantum tasks run on ibm_kingston" in only.stdout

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
    assert [e["event"] for e in ibm.log()] == ["client", "upload", "files", "list_wheels", "run"]    # and no waiting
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
    assert sent["status"] == "uploaded" and sent["jobs"] == [] and [e["event"] for e in ibm.log()][-3:] == ["upload", "files", "list_wheels"]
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


@scripts
def test_collect_says_what_a_completed_managed_run_did_and_that_its_usage_is_not_known_here(
        tmp_path, ibm, account, capsys, monkeypatch):
    """A managed workflow ran on ibm_kingston and completed: collect said tasks_completed [] and nothing about QPU
    usage, so it read as if no task had run and as if the run had used no QPU time."""
    path = account
    code = agent.plan(path=str(path), backend="ibm_kingston")["approval_code"]
    ibm.behave(status="QUEUED")
    assert cli.main(["deploy", str(path), "--backend", "ibm_kingston", "--approve", code, "--json"]) == 0
    run_id = json.loads(capsys.readouterr().out)["run_id"]
    waiting = agent.collect(run_id)
    assert waiting["status"] == "waiting" and waiting["tasks_completed"] == []          # nothing is known yet
    assert "QWL does not fetch the QPU usage" in waiting["usage_not_reported"]

    ibm.behave(status="DONE", result={"energy": -1.5})
    done = agent.collect(run_id)
    assert done["status"] == "completed" and done["tasks_completed"] == ["s", "e"]    # a completed run ran them all
    assert "usage" not in done and "submitted at IBM, not from here" in done["usage_not_reported"]
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)                       # and a person is told so
    assert cli.main(["collect", run_id]) == 0
    shown = capsys.readouterr().out
    assert "tasks completed  s, e" in shown and "QPU usage  not reported: QWL does not fetch" in shown

    ibm.behave(status="DONE", result={"energy": 100.0})                        # simulated at IBM: no QPU time at all
    assert cli.main(["deploy", str(path), "--json"]) == 0
    simulated = agent.collect(json.loads(capsys.readouterr().out)["run_id"])
    assert simulated["tasks_completed"] == ["s", "e"] and "usage_not_reported" not in simulated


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
    changed = run("state-changed")                                           # the file is not the planned one
    assert changed.returncode != 0 and "fit.json is not the planned file" in changed.stderr
    import hashlib                         # were the files as planned and the circuit built differently all the same:
    entry_file = out / "source" / "entrypoint.py"
    entry_file.write_text(entry_file.read_text().replace(hashlib.sha256(b'{"angle": 0.3}').hexdigest(),
                                                         hashlib.sha256(b'{"angle": 0.9}').hexdigest()))
    other = run("state-other")
    assert other.returncode != 0 and not (tmp_path / "saved.json").exists()
    assert "cannot start: circuit 'lucj' as built here is not what the approved plan holds, so nothing was run and no " \
           "QPU time was used" in other.stderr
    events = [json.loads(line)["event"] for line in (tmp_path / "state-other" / "events.jsonl").read_text().splitlines()]
    assert events == ["run_started", "run_failed"]                           # stopped before its first task


@scripts
@pytest.mark.skipif(not have("qiskit_ibm_runtime", "qiskit_aer"), reason="needs the IBM primitives in local mode")
def test_a_workflow_uploaded_without_the_approval_code_does_not_use_a_qpu_when_called(tmp_path, ibm, account,
                                                                                       capsys, monkeypatch):
    """deploy.py refuses to run a workflow compiled without its plan's approval code, but uploads it (--no-run). At
    IBM, any program with the key can then call it (ManagedWorkflowClient().load(title).run()), and IBM does not
    ask for QWL's code: the entrypoint itself has to refuse, before any QPU time."""
    (tmp_path / "ansatz.py").write_text(ANSATZ)
    (tmp_path / "fit.json").write_text('{"angle": 0.3}')
    path = tmp_path / "fitted.qwl.yaml"
    path.write_text(FROM_A_FILE)
    out = tmp_path / "out"
    assert cli.main(["compile", str(path), "--backend", "ibm_kingston", "-o", str(out)]) == 0
    assert "uploads it (--no-run)" in capsys.readouterr().err
    (ibm.folder.parent / "qiskit_serverless").mkdir()
    (ibm.folder.parent / "qiskit_serverless" / "__init__.py").write_text(SERVERLESS_WITH_A_DEVICE)
    monkeypatch.setenv("QWL_TEST_SERVERLESS_OUT", str(tmp_path / "saved.json"))
    env = dict(os.environ, QWL_STATE_DIR=str(tmp_path / "state"), PYTHONWARNINGS="ignore")
    called = subprocess.run([sys.executable, str(out / "source" / "entrypoint.py")], capture_output=True, text=True,
                            env=env)
    assert called.returncode != 0 and not (tmp_path / "saved.json").exists(), called.stderr[-2000:]
    assert "cannot start: this workflow uses QPU time on ibm_kingston and was compiled without the approval code " \
           "of its plan" in called.stderr and "nothing was run and no QPU time was used" in called.stderr
    events = [json.loads(line) for line in (tmp_path / "state" / "events.jsonl").read_text().splitlines()]
    assert [e["event"] for e in events] == ["run_started", "run_failed"]
    assert not any(e["event"] == "job_submitted" for e in events)

    # With the plan's code, the same workflow runs.
    code = agent.plan(path=str(path), backend="ibm_kingston")["approval_code"]
    assert cli.main(["compile", str(path), "--backend", "ibm_kingston", "-o", str(out), "--approve", code]) == 0
    env["QWL_STATE_DIR"] = str(tmp_path / "state-approved")
    approved = subprocess.run([sys.executable, str(out / "source" / "entrypoint.py")], capture_output=True, text=True,
                              env=env)
    assert approved.returncode == 0, approved.stderr[-2000:]
    assert sum(json.loads((tmp_path / "saved.json").read_text())["shots"].values()) == 64
    # A workflow whose quantum tasks are simulated uses no QPU time, and needs no code.
    sim = tmp_path / "sim"
    assert cli.main(["compile", str(path), "-o", str(sim)]) == 0
    env["QWL_STATE_DIR"] = str(tmp_path / "state-sim")
    (tmp_path / "saved.json").unlink()
    simulated = subprocess.run([sys.executable, str(sim / "source" / "entrypoint.py")], capture_output=True, text=True,
                               env=env)
    assert simulated.returncode == 0, simulated.stderr[-2000:]


# ----------------------------------------------------------- packages the managed environment lacks
def make_wheel(folder, name, version, code=None, requires=()):
    """A real, installable pure-Python wheel, built here: nothing is downloaded."""
    import base64
    import hashlib
    import zipfile

    folder.mkdir(parents=True, exist_ok=True)
    dist = name.replace("-", "_")
    info = f"{dist}-{version}.dist-info"
    files = {f"{dist}/__init__.py": code if code is not None else f"VERSION = {version!r}\n\n\ndef answer():\n    return 42\n",
             f"{info}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
                                 + "".join(f"Requires-Dist: {r}\n" for r in requires),
             f"{info}/WHEEL": "Wheel-Version: 1.0\nGenerator: qwl-tests\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}
    record = []
    for path, text in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).rstrip(b"=").decode()
        record.append(f"{path},sha256={digest},{len(text.encode())}")
    files[f"{info}/RECORD"] = "\n".join(record + [f"{info}/RECORD,,"]) + "\n"
    out = folder / f"{dist}-{version}-py3-none-any.whl"
    with zipfile.ZipFile(out, "w") as zf:
        for path, text in files.items():
            zf.writestr(path, text)
    return out


EXTRA = """
qwl: "0.3"
name: extra
requires: {python: {qwl-test-extra: ""}}
runtime: {type: managed_workflow, title: extra}
tasks:
  e: {compute: {python: "qwl_test_extra:answer"}}
outputs: {answer: "${tasks.e.result}"}
"""


def test_deploy_py_uploads_a_wheel_for_a_package_the_managed_environment_lacks(tmp_path, ibm, monkeypatch):
    """deploy.py asked IBM to install packages with dependencies=, which IBM ignores: the job then lacked them."""
    make_wheel(tmp_path / "wheelhouse", "qwl-test-extra", "1.0")
    monkeypatch.setenv("QWL_WHEELHOUSE", str(tmp_path / "wheelhouse"))
    _, build = compiled(tmp_path, EXTRA)
    ran = deploy(build, "--no-run")
    assert ran.returncode == 0, ran.stderr
    events = ibm.log()
    upload = next(e for e in events if e["event"] == "upload")
    assert "dependencies" not in upload
    assert any(e["event"] == "add_wheels" and e["wheels"] == ["qwl_test_extra-1.0-py3-none-any.whl"] for e in events)


@scripts
def test_the_entrypoint_installs_the_wheels_the_workload_uploads(tmp_path, ibm, monkeypatch):
    """runtime.wheels were uploaded beside the workflow and never installed, so the job could not import them."""
    make_wheel(tmp_path / "dist", "qwl-test-extra", "1.0")
    (ibm.folder.parent / "qiskit_serverless").mkdir()
    (ibm.folder.parent / "qiskit_serverless" / "__init__.py").write_text(SERVERLESS)
    monkeypatch.setenv("QWL_TEST_SERVERLESS_OUT", str(tmp_path / "saved.json"))
    monkeypatch.setenv("QWL_STATE_DIR", str(tmp_path / "state"))
    text = EXTRA.replace("requires: {python: {qwl-test-extra: \"\"}}\n", "").replace(
        "runtime: {type: managed_workflow, title: extra}", "runtime: {type: managed_workflow, title: extra, wheels: [dist/*.whl]}")
    _, build = compiled(tmp_path, text)
    area = tmp_path / "area"                                           # what IBM holds for the workflow, once uploaded
    area.mkdir()
    for wheel in (tmp_path / "dist").glob("*.whl"):
        (area / wheel.name).write_bytes(wheel.read_bytes())
    env = dict(os.environ, PYTHONWARNINGS="ignore", QISKIT_FUNCTIONS_WHEELHOUSE=str(area),
               QWL_WHEEL_TARGET=str(tmp_path / "site"))
    ran = subprocess.run([sys.executable, str(build / "source" / "entrypoint.py")], capture_output=True, text=True, env=env)
    assert ran.returncode == 0, ran.stderr[-1500:]
    assert saved_outputs(tmp_path) == {"answer": 42}


@scripts
def test_the_approval_code_covers_the_bytes_of_every_wheel(tmp_path, ibm, account, wheelhouse, capsys):
    """Wheels are code that runs beside the QPU calls: a plan's code has to change when any of them does."""
    path = account
    path.write_text(WORKFLOW)                                           # it needs not-a-real-package-xyz, from the wheelhouse
    planned = agent.plan(path=str(path), backend="ibm_kingston")
    code = planned["approval_code"]
    assert [w["file"] for w in planned["upload"]["wheels"]] == ["not_a_real_package_xyz-1.0-py3-none-any.whl",
                                                                "qwl_test_dep-2.0-py3-none-any.whl"]
    assert "qwl_test_dep-2.0-py3-none-any.whl  (1 kB, wheelhouse, sha256 " in planned["plan"]
    make_wheel(wheelhouse, "qwl-test-dep", "2.0", code="VERSION = 'something else'\n")    # same name, other bytes
    wheels._MEMO.clear()
    for kept in (pathlib.Path(os.environ["QWL_WHEEL_CACHE"]) / "resolved").iterdir():
        kept.unlink()
    assert agent.plan(path=str(path), backend="ibm_kingston")["approval_code"] != code
    assert cli.main(["compile", str(path), "--backend", "ibm_kingston", "-o", str(tmp_path / "out"), "--approve", code]) == 1
    assert "--approve does not match" in capsys.readouterr().err


# ----------------------------------------------------- files an earlier upload left in the workflow's folder
def test_deploy_py_removes_files_an_earlier_upload_left_at_ibm(tmp_path, ibm):
    """IBM adds an upload's files to what earlier uploads under the same title left. A module left there could
    be imported by the next run, and the approval code does not cover it."""
    (tmp_path / "old.py").write_text("X = 1\n")
    _, build = compiled(tmp_path, ON_A_QPU.replace("include: [chem.py]", "include: [chem.py, old.py]"))
    assert deploy(build, "--no-run").returncode == 0
    _, build = compiled(tmp_path, ON_A_QPU)                            # old.py is no longer part of the workflow
    ran = deploy(build, "--no-run")
    assert ran.returncode == 0, ran.stderr
    assert sorted(p.name for p in (ibm.folder / "files").iterdir()) == ["chem.py", "entrypoint.py"]
    assert "files: 1 removed from an earlier upload (old.py)" in ran.stdout


@scripts
@pytest.mark.skipif(not have("qiskit_aer"), reason="qiskit-aer not installed")
def test_the_entrypoint_refuses_files_that_are_not_the_planned_ones(tmp_path, ibm, monkeypatch):
    """Where an earlier upload's module is still beside the entrypoint, or a file differs from the plan's, the
    run stops before anything imports it."""
    (ibm.folder.parent / "qiskit_serverless").mkdir()
    (ibm.folder.parent / "qiskit_serverless" / "__init__.py").write_text(SERVERLESS)
    monkeypatch.setenv("QWL_TEST_SERVERLESS_OUT", str(tmp_path / "saved.json"))
    _, build = compiled(tmp_path, ON_A_QPU)
    source, entry = build / "source", [sys.executable, str(build / "source" / "entrypoint.py")]
    env = dict(os.environ, PYTHONWARNINGS="ignore")
    (source / "scipy.py").write_text("raise SystemExit('a stale module was imported')\n")
    stale = subprocess.run(entry, capture_output=True, text=True, env=dict(env, QWL_STATE_DIR=str(tmp_path / "s1")))
    assert stale.returncode != 0 and not (tmp_path / "saved.json").exists()
    assert "cannot start: the files beside the entrypoint are not the ones of the plan, so nothing was run and no QPU " \
           "time was used: scipy.py is there and was not planned" in stale.stderr
    (source / "scipy.py").unlink()
    (source / "chem.py").write_text(CHEM + "# changed\n")
    changed = subprocess.run(entry, capture_output=True, text=True, env=dict(env, QWL_STATE_DIR=str(tmp_path / "s2")))
    assert "chem.py is not the planned file (its SHA-256 differs)" in changed.stderr
    (source / "chem.py").write_text(CHEM)
    (source / "fleet_custom_job_wrapper.py").write_text("# IBM's own\n")              # what IBM puts there itself
    ran = subprocess.run(entry, capture_output=True, text=True, env=dict(env, QWL_STATE_DIR=str(tmp_path / "s3")))
    assert ran.returncode == 0, ran.stderr[-1500:]
    assert saved_outputs(tmp_path) == {"energy": 100.0}


def test_a_managed_workflow_uploads_every_file_it_names(tmp_path, capsys):
    """A missing include was a warning, and a module the workflow calls could be left out of the upload: at IBM
    the run then imported whatever was there under that name."""
    (tmp_path / "chem.py").write_text(CHEM)
    path = tmp_path / "n2.qwl.yaml"
    path.write_text(ON_A_QPU.replace("include: [chem.py]", "include: [chem.py, missing.py]"))
    assert cli.main(["compile", str(path), "-o", str(tmp_path / "out")]) == 1
    assert "runtime.include: 'missing.py' was not found" in capsys.readouterr().err
    path.write_text(ON_A_QPU.replace(", include: [chem.py]", ""))
    assert cli.main(["compile", str(path), "-o", str(tmp_path / "out")]) == 1
    said = capsys.readouterr().err
    assert "tasks.e: module 'chem' (chem.py) is beside the workload and is not uploaded with it; add it to " \
           "runtime.include" in said
    assert agent.plan(path=str(path))["valid"] is False
    path.write_text(ON_A_QPU.replace("circuits:\n", "circuits:\n  fixed: {qasm_file: gone.qasm}\n"))
    assert cli.main(["compile", str(path), "-o", str(tmp_path / "out")]) == 1
    assert "circuits.fixed.qasm_file: 'gone.qasm' was not found beside the workload" in capsys.readouterr().err


def test_deploy_py_uploads_only_the_files_of_the_plan(tmp_path, ibm):
    """Compiling again into the same folder left the earlier compile's files in source/, and deploy.py uploaded
    them with the workflow."""
    (tmp_path / "old.py").write_text("X = 1\n")
    compiled(tmp_path, ON_A_QPU.replace("include: [chem.py]", "include: [chem.py, old.py]"))
    _, build = compiled(tmp_path, ON_A_QPU)
    assert sorted(p.name for p in (build / "source").iterdir()) == ["chem.py", "entrypoint.py"]
    (build / "source" / "chem.py").write_text(CHEM + "# changed\n")
    (build / "source" / "extra.py").write_text("")
    refused = deploy(build, "--no-run")
    assert refused.returncode == 5 and ibm.log() == []                 # refused before IBM is contacted
    assert "not uploaded: the files beside deploy.py are not the planned ones: extra.py is there and was not " \
           "planned; chem.py is not the planned file (its SHA-256 differs)" in refused.stderr


# ------------------------------------------------ what a managed run says about itself: its seed, its expectations
@scripts
@pytest.mark.skipif(not have("qiskit_aer"), reason="qiskit-aer not installed")
def test_a_managed_run_reports_its_seed_and_expectations(tmp_path, ibm, account, capsys, monkeypatch):
    """A managed workflow's entrypoint saved its outputs only. Its seed and whether its expectations held stayed
    in its state folder at IBM, which goes with the job: 'qwl collect' could say neither, and a failed simulation
    in IBM's environment did not stop a hardware plan."""
    expecting = ON_A_QPU + "expect:\n  - {name: small, value: \"${tasks.e.result}\", below: 50}\n"
    account.write_text(expecting)
    _, build = compiled(tmp_path, expecting)
    (ibm.folder.parent / "qiskit_serverless").mkdir()
    (ibm.folder.parent / "qiskit_serverless" / "__init__.py").write_text(SERVERLESS)
    monkeypatch.setenv("QWL_TEST_SERVERLESS_OUT", str(tmp_path / "saved.json"))
    env = dict(os.environ, PYTHONWARNINGS="ignore", QWL_STATE_DIR=str(tmp_path / "at-ibm"))
    ran = subprocess.run([sys.executable, str(build / "source" / "entrypoint.py")], capture_output=True, text=True, env=env)
    assert ran.returncode == 0, ran.stderr[-1500:]
    saved = json.loads((tmp_path / "saved.json").read_text())
    facts = saved.pop("_qwl")                                  # beside the outputs: no output can be named so
    assert saved == {"energy": 100.0}
    assert isinstance(facts["seed"], int) and facts["status"] == "completed" and "pid" not in facts
    assert [(r["name"], r["status"]) for r in facts["expectations"]] == [("small", "failed")]

    ibm.behave(status="DONE", result={**saved, "_qwl": facts})     # the job's result, as IBM keeps it
    assert cli.main(["deploy", str(account), "--json"]) == 0
    run_id = json.loads(capsys.readouterr().out)["run_id"]
    done = agent.collect(run_id)
    assert done["status"] == "completed" and done["outputs"] == {"energy": 100.0}
    assert done["seed"] == facts["seed"] and done["expectations_passed"] is False
    assert done["expectations"][0]["name"] == "small"
    plan = agent.plan(path=str(account), backend="ibm_kingston")      # the same document, for a QPU
    assert "approval_code" not in plan and "FAILED 1 of its 1 expectation" in plan["refused"]
    assert plan["expectations"]["simulated"]["run_id"] == run_id

    printed = deploy(build, "--job", "job-1")                         # deploy.py on its own says them too
    assert printed.returncode == 0 and json.loads(printed.stdout[printed.stdout.index("{"):]) == {"energy": 100.0}
    assert f"seed: {facts['seed']}" in printed.stdout and "expectations: 1 failed (small)" in printed.stdout


def test_an_invoke_task_cannot_run_inside_a_managed_workflow(tmp_path, capsys):
    """A trial at IBM found that a managed job reaches only IBM's private network, and the Functions catalog client
    connects to public hosts: an invoke task there hung until the job was stopped. It was accepted, and failed at
    IBM after the upload."""
    (tmp_path / "chem.py").write_text(CHEM)
    path = tmp_path / "n2.qwl.yaml"
    for how in ("", "\n    service: managed_workflow"):
        path.write_text(ON_A_QPU.replace("outputs:", f"  solve:\n    invoke: {'kipu/opt' if not how else 'refine'}"
                                                     f"{how}\n    args: {{x: 1}}\noutputs:"))
        assert cli.main(["compile", str(path), "-o", str(tmp_path / "out")]) == 1
        assert "tasks.solve: an invoke task cannot run inside a managed workflow" in capsys.readouterr().err
    path.write_text(ON_A_QPU.replace("runtime: {type: managed_workflow, title: n2-sqd, include: [chem.py]}", "")
                    .replace("outputs:", "  solve:\n    invoke: kipu/opt\n    args: {x: 1}\noutputs:"))
    assert cli.main(["validate", str(path), "--static"]) == 0           # from here, as before
