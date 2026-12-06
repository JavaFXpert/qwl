"""Tests for the managed-workflow stand-in: the deploy.py that 'qwl compile' writes, run unchanged against a
qiskit_ibm_catalog that keeps workflows in folders and runs their jobs on this machine.

Nothing here contacts IBM. Jobs run with this Python ('--python current'), so nothing is downloaded either.
"""

import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

from qwl import cli, managed_standin
from test_managed import CHEM, ON_A_QPU, compiled, have, make_wheel

pytestmark = [pytest.mark.skipif(sys.platform == "win32", reason="the stand-in's jobs use POSIX process groups"),
              pytest.mark.skipif(not have("qiskit", "numpy"), reason="generated scripts need qiskit and numpy")]

SIMULATED = ON_A_QPU.replace("include: [chem.py]", "include: [chem.py], compute_profile: {cpu: 2, memory: 4}")


@pytest.fixture
def standin(tmp_path, capsys):
    """A stand-in set up in a fresh directory, its jobs running with this Python."""
    assert cli.main(["managed-standin", str(tmp_path / "standin"), "--python", "current"]) == 0
    capsys.readouterr()
    return tmp_path / "standin"


def deploy(build, root, *args, **env):
    return subprocess.run([sys.executable, str(build / "deploy.py"), *args], capture_output=True, text=True,
                          timeout=300, env={**os.environ, "PYTHONPATH": str(root / "lib"), "PYTHONWARNINGS": "ignore",
                                            **env})


def the_job(root):
    (folder,) = (root / "jobs").iterdir()
    return folder, json.loads((folder / "job.json").read_text())


def store(root, monkeypatch):
    """The stand-in's own store module, as its files use it."""
    monkeypatch.setenv("QWL_MANAGED_STANDIN", str(root))
    spec = importlib.util.spec_from_file_location("qwl_managed_standin", root / "lib" / "qwl_managed_standin" / "__init__.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_deploy_py_of_a_managed_workflow_runs_unchanged_against_the_stand_in(tmp_path, standin):
    _, build = compiled(tmp_path, SIMULATED)
    ran = deploy(build, standin, "--record", str(tmp_path / "managed.json"))
    assert ran.returncode == 0, ran.stderr[-2000:]
    assert "not IBM's service: jobs run on this machine" in ran.stderr
    assert "status: DONE" in ran.stdout
    record = json.loads((tmp_path / "managed.json").read_text())
    assert record["job_id"].startswith("standin-") and record["result"] == {"energy": 100.0}
    assert record["run"]["seed"] is not None                  # what the run said about itself came back, as at IBM
    folder, job = the_job(standin)
    assert job["status"] == "DONE" and job["title"] == "n2-sqd"
    assert sorted(p.name for p in (standin / "workflows" / "n2-sqd" / "files").iterdir()) == ["chem.py", "entrypoint.py"]
    usage = json.loads((folder / "usage.json").read_text())
    assert usage["requested"] == {"cpu": 2, "memory": 4} and usage["enforced"] is False
    assert usage["peak_memory_bytes"] > 0 and usage["cpu_seconds"] > 0
    assert any(n.startswith("used at most ") and n.endswith("of the 4 GB asked for") for n in usage["notes"])
    log = (folder / "log.txt").read_text()
    assert "(reported, not enforced)" in log and "a job that ends here has not shown: IBM's full image" in log

    again = deploy(build, standin, "--job", job["id"])        # a job started earlier, fetched by its ID
    assert again.returncode == 0 and '"energy": 100.0' in again.stdout and "uploading" not in again.stdout


def test_files_an_earlier_upload_left_are_kept_as_at_ibm_and_deploy_py_removes_them(tmp_path, standin):
    (tmp_path / "old.py").write_text("X = 1\n")
    _, build = compiled(tmp_path, SIMULATED.replace("include: [chem.py]", "include: [chem.py, old.py]"))
    assert deploy(build, standin, "--no-run").returncode == 0
    _, build = compiled(tmp_path, SIMULATED)
    ran = deploy(build, standin)
    assert ran.returncode == 0, ran.stderr[-2000:]
    assert "files: 1 removed from an earlier upload (old.py)" in ran.stdout
    assert not (standin / "workflows" / "n2-sqd" / "files" / "old.py").exists()


def test_a_module_left_beside_the_entrypoint_stops_the_job_before_it_runs(tmp_path, standin):
    """What the entrypoint checks at IBM, it checks here: the job ends as ERROR and says why."""
    _, build = compiled(tmp_path, SIMULATED)
    assert deploy(build, standin, "--no-run").returncode == 0
    (standin / "workflows" / "n2-sqd" / "files" / "scipy.py").write_text("raise SystemExit('imported')\n")
    sys.path.insert(0, str(standin / "lib"))
    try:
        import qiskit_ibm_catalog as catalog
        job = catalog.ManagedWorkflowClient().load("n2-sqd").run()
        assert job.wait_for_final_state() == "ERROR"
        assert "scipy.py is there and was not planned" in job.error_message()
        with pytest.raises(RuntimeError, match="not planned"):
            job.result()
    finally:
        sys.path.remove(str(standin / "lib"))
        sys.modules.pop("qiskit_ibm_catalog", None)
        sys.modules.pop("qwl_managed_standin", None)


def test_wheels_go_to_the_workflows_wheel_area_and_the_job_installs_them(tmp_path, standin):
    make_wheel(tmp_path / "dist", "qwl-test-extra", "1.0")
    text = """
qwl: "0.3"
name: extra
runtime: {type: managed_workflow, title: extra, wheels: [dist/*.whl]}
tasks:
  e: {compute: {python: "qwl_test_extra:answer"}}
outputs: {answer: "${tasks.e.result}"}
"""
    _, build = compiled(tmp_path, text)
    ran = deploy(build, standin, "--record", str(tmp_path / "managed.json"))
    assert ran.returncode == 0, ran.stderr[-2000:]
    assert [p.name for p in (standin / "workflows" / "extra" / "wheels").iterdir()] == ["qwl_test_extra-1.0-py3-none-any.whl"]
    assert json.loads((tmp_path / "managed.json").read_text())["result"] == {"answer": 42}


PROBE = '''
import os, socket


def look():
    seen = {"token": "QISKIT_IBM_TOKEN" in os.environ, "proxy": "HTTPS_PROXY" in os.environ,
            "saved_account": os.path.exists(os.path.expanduser("~/.qiskit/qiskit-ibm.json")),
            "wheelhouse": os.environ.get("QISKIT_FUNCTIONS_WHEELHOUSE", "")}
    for name, reach in (("by_name", lambda: socket.create_connection(("quantum.cloud.ibm.com", 443), timeout=2)),
                        ("by_address", lambda: socket.create_connection(("192.0.2.1", 443), timeout=2))):
        try:
            reach().close()
            seen[name] = "reached"
        except OSError as exc:
            seen[name] = str(exc)
    try:
        import qiskit_serverless
        qiskit_serverless.get_runtime_service()
        seen["service"] = "given"
    except RuntimeError as exc:
        seen["service"] = str(exc)
    return seen
'''


def test_without_a_qpu_a_job_has_no_credentials_and_reaches_this_machine_only(tmp_path, standin):
    home = tmp_path / "person"
    (home / ".qiskit").mkdir(parents=True)
    (home / ".qiskit" / "qiskit-ibm.json").write_text("{}")         # a saved account, as on the owner's machine
    (tmp_path / "probe.py").write_text(PROBE)
    text = """
qwl: "0.3"
name: probe
runtime: {type: managed_workflow, title: probe, include: [probe.py]}
tasks:
  p: {compute: {python: "probe:look"}}
outputs: {seen: "${tasks.p.result}"}
"""
    _, build = compiled(tmp_path, text)
    ran = deploy(build, standin, "--record", str(tmp_path / "managed.json"), HOME=str(home),
                 QISKIT_IBM_TOKEN="stand-in-key-for-this-test")
    assert ran.returncode == 0, ran.stderr[-2000:]
    seen = json.loads((tmp_path / "managed.json").read_text())["result"]["seen"]
    assert seen["token"] is False and seen["proxy"] is False and seen["saved_account"] is False
    assert seen["wheelhouse"] == str(standin / "workflows" / "probe" / "wheels")
    for how in ("by_name", "by_address"):
        assert "does not let a job reach" in seen[how] and "set up without a QPU" in seen[how]
    assert "set up without a QPU, so a job here cannot use one" in seen["service"]


SLOW = "import time\n\n\ndef wait():\n    time.sleep(120)\n    return 1\n"


def test_a_job_can_be_cancelled(tmp_path, standin):
    (tmp_path / "slow.py").write_text(SLOW)
    text = """
qwl: "0.3"
name: slow
runtime: {type: managed_workflow, title: slow, include: [slow.py]}
tasks:
  w: {compute: {python: "slow:wait"}}
outputs: {w: "${tasks.w.result}"}
"""
    _, build = compiled(tmp_path, text)
    started = deploy(build, standin, "--no-wait")
    assert started.returncode == 0, started.stderr[-2000:]
    sys.path.insert(0, str(standin / "lib"))
    try:
        import qiskit_ibm_catalog as catalog
        folder, job = the_job(standin)
        handle = catalog.ManagedWorkflowClient().job(job["id"])
        for _ in range(300):
            if handle.status() == "RUNNING" or handle.status().startswith("RUNNING:"):
                break
            time.sleep(0.1)
        assert handle.cancel() is True
        assert handle.wait_for_final_state(timeout=60) == "CANCELED"
        assert handle.cancel() is False                                 # it has ended
    finally:
        sys.path.remove(str(standin / "lib"))
        sys.modules.pop("qiskit_ibm_catalog", None)
        sys.modules.pop("qwl_managed_standin", None)
    looked = deploy(build, standin, "--job", job["id"])
    assert looked.returncode == 1 and "status: CANCELED" in looked.stdout


def test_a_job_reports_its_stage_while_it_runs(tmp_path, standin, monkeypatch):
    s = store(standin, monkeypatch)
    s.job_dir("standin-x").mkdir(parents=True)
    s.update_job("standin-x", status="RUNNING")
    assert s.status("standin-x") == "RUNNING"
    (s.job_dir("standin-x") / "stage.txt").write_text("EXECUTING_QPU")
    assert s.status("standin-x") == "RUNNING: EXECUTING_QPU"
    s.update_job("standin-x", status="DONE")
    assert s.status("standin-x") == "DONE"


def test_a_workflow_on_a_qpu_still_needs_the_approval_code_of_its_plan(tmp_path):
    """A stand-in set up with a QPU changes nothing about who decides: deploy.py does not run the workflow."""
    root = tmp_path / "standin"
    managed_standin.install(root, qpus=["ibm_kingston"], python="current")
    _, build = compiled(tmp_path, ON_A_QPU, backend="ibm_kingston")
    ran = deploy(build, root)
    assert ran.returncode == 4 and "compiled without the approval code of a plan" in ran.stderr
    assert not any((root / "jobs").iterdir())


def test_the_command_says_what_it_set_up(tmp_path, capsys):
    assert cli.main(["managed-standin", str(tmp_path / "s")]) == 0
    out = capsys.readouterr().out
    assert "this is a stand-in, not IBM's service" in out and f"export PYTHONPATH={tmp_path / 's' / 'lib'}" in out
    assert "jobs have no IBM credentials and reach this machine only" in out
    settings = json.loads((tmp_path / "s" / "standin.json").read_text())
    assert settings["python"] == "image" and settings["qpu"] == [] and settings["image_python"]
    assert settings["not_tested"] == list(managed_standin.NOT_TESTED)
    for path in managed_standin.LAYOUT:
        assert (tmp_path / "s" / path).read_text().startswith("# Written by 'qwl managed-standin'")
    assert "@JOB_SERVICE@" not in (tmp_path / "s" / "job-lib" / "sitecustomize.py").read_text()
    assert cli.main(["managed-standin", str(tmp_path / "q"), "--qpu", "ibm_kingston", "--python", "current"]) == 0
    assert "use QPU time; deploy.py runs a workflow that does only with the approval code" in capsys.readouterr().out


# ------------------------------------------------- qwl deploy --standin, qwl collect, and what a run there counts as
def collected(run_id):
    from qwl import agent

    for _ in range(300):
        state = agent.collect(run_id)
        if state["status"] != "waiting":
            return state
        time.sleep(0.2)
    raise AssertionError(f"run {run_id} did not end: {state}")


def test_qwl_deploy_sends_a_workflow_to_the_stand_in_and_collect_follows_it_there(tmp_path, standin, monkeypatch, capsys):
    """No IBM account is needed: the conftest hides the credentials, and the run completes all the same."""
    from qwl import agent

    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    a, _ = compiled(tmp_path, SIMULATED)
    started = agent.deploy(a, standin=str(standin))
    assert started["jobs"][0]["job_id"].startswith("standin-") and started["standin"]["directory"] == str(standin)
    if started["status"] == "waiting":
        assert "on the managed-workflow stand-in, on this machine" in started["next"]
    state = collected(started["run_id"])
    assert state["status"] == "completed", state
    assert state["outputs"] == {"energy": 100.0} and state["tasks_completed"] == ["s", "e"]
    assert state["standin"]["directory"] == str(standin)
    assert state["standin"]["not_tested"] == list(managed_standin.NOT_TESTED)
    assert any("of the 4 GB asked for" in n for n in state["standin"]["usage"]["notes"])
    assert "usage_not_reported" not in state                         # nothing ran on a QPU
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    assert cli._show_run(state, False) == 0
    out = capsys.readouterr().out
    assert f"stand-in  run on this machine by the managed-workflow stand-in in {standin}, not at IBM" in out
    assert "(reported, not enforced)" in out and "not shown IBM's full image" in out


def test_qwl_deploy_refuses_a_stand_in_that_does_not_have_the_workflows_backend(tmp_path, standin, monkeypatch):
    from qwl import agent

    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    a, _ = compiled(tmp_path, ON_A_QPU, backend="ibm_kingston")
    with pytest.raises(agent.ToolError, match="was not set up with ibm_kingston"):
        agent.deploy(a, approval={"code": "x", "digests": {}}, standin=str(standin))
    with pytest.raises(agent.ToolError, match="is not a managed-workflow stand-in"):
        agent.deploy(analyze_text(tmp_path, SIMULATED), standin=str(tmp_path / "nowhere"))
    assert not any((standin / "jobs").iterdir())


def analyze_text(tmp_path, text):
    from qwl.loader import load
    from qwl.validate import analyze

    path = tmp_path / "n2.qwl.yaml"
    path.write_text(text)
    return analyze(load(path))


FAILS_ITS_EXPECTATION = SIMULATED + """expect:
  - name: enough
    value: ${tasks.e.result}
    at_least: 1000
"""


def test_a_stand_in_run_that_failed_its_expectations_stops_a_hardware_plan_of_the_same_document(tmp_path, standin, monkeypatch):
    """A collected stand-in run that simulated its quantum tasks counts as a simulation of its document."""
    from qwl import agent

    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "stand-in-key-for-this-test")       # the plan needs one; nothing is sent
    monkeypatch.setattr(agent, "_ask_ibm", lambda arguments, timeout=90: (_ for _ in ()).throw(agent.ToolError("no")))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "chem.py").write_text(CHEM)
    a = analyze_text(tmp_path, FAILS_ITS_EXPECTATION)
    state = collected(agent.deploy(a, standin=str(standin))["run_id"])
    assert state["status"] == "completed" and state["expectations_passed"] is False
    planned = agent.plan(path=str(tmp_path / "n2.qwl.yaml"), backend="ibm_kingston")
    assert "approval_code" not in planned and "refused" in planned
    assert planned["expectations"]["simulated"]["run_id"] == state["run_id"]
    assert planned["expectations"]["simulated"]["standin"] is True
    assert "on the managed-workflow stand-in) FAILED 1 of its 1 expectation" in planned["expectations"]["statement"]


# ------------------------------------------------- agents: qwl_simulate on a server started with --managed-standin
def tool(name, **arguments):
    from qwl import mcp_server

    reply = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": name, "arguments": arguments}})["result"]
    return reply["isError"], reply["structuredContent"]


def test_an_agent_simulates_a_managed_workflow_on_the_servers_stand_in(tmp_path, standin, monkeypatch):
    """The run counts as a simulation of its document: a hardware plan of it then names it."""
    from qwl import agent

    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(agent, "MANAGED_STANDIN", str(standin))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "chem.py").write_text(CHEM)
    (tmp_path / "n2.qwl.yaml").write_text(FAILS_ITS_EXPECTATION)
    failed, out = tool("qwl_simulate", path=str(tmp_path / "n2.qwl.yaml"))
    assert not failed, out
    assert out["outputs"] == {"energy": 100.0} and out["expectations_passed"] is False and out["seed"] is not None
    assert out["managed_standin"]["directory"] == str(standin)
    assert out["managed_standin"]["not_tested"] == list(managed_standin.NOT_TESTED)
    assert any("on the managed-workflow stand-in, on this machine, not at IBM" in n for n in out["notes"])
    monkeypatch.setenv("QISKIT_IBM_TOKEN", "stand-in-key-for-this-test")       # the plan needs one; nothing is sent
    monkeypatch.setattr(agent, "_ask_ibm", lambda arguments, timeout=90: (_ for _ in ()).throw(agent.ToolError("no")))
    planned = agent.plan(path=str(tmp_path / "n2.qwl.yaml"), backend="ibm_kingston")
    assert "approval_code" not in planned and planned["expectations"]["simulated"]["run_id"] == out["run_id"]
    assert tool("qwl_status")[1]["managed_standin"] == str(standin)


def test_an_agent_cannot_simulate_a_managed_workflow_without_a_stand_in_without_a_qpu(tmp_path, monkeypatch):
    from qwl import agent

    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    (tmp_path / "chem.py").write_text(CHEM)
    (tmp_path / "n2.qwl.yaml").write_text(SIMULATED)
    monkeypatch.setattr(agent, "MANAGED_STANDIN", None)
    failed, out = tool("qwl_simulate", path=str(tmp_path / "n2.qwl.yaml"))
    assert failed and "started without one" in out["error"] and "qwl mcp --managed-standin DIR" in out["error"]
    managed_standin.install(tmp_path / "with-qpu", qpus=["ibm_kingston"], python="current")
    monkeypatch.setattr(agent, "MANAGED_STANDIN", str(tmp_path / "with-qpu"))
    failed, out = tool("qwl_simulate", path=str(tmp_path / "n2.qwl.yaml"))
    assert failed and "was set up with a QPU (ibm_kingston)" in out["error"]
    assert not any((tmp_path / "with-qpu" / "jobs").iterdir())
    managed_standin.install(tmp_path / "plain", python="current")
    monkeypatch.setattr(agent, "MANAGED_STANDIN", str(tmp_path / "plain"))
    failed, out = tool("qwl_simulate", path=str(tmp_path / "n2.qwl.yaml"), seed=7)
    assert failed and "takes no 'seed' here" in out["error"]


def test_a_managed_workflow_that_outlasts_its_time_is_cancelled_on_the_stand_in(tmp_path, standin, monkeypatch):
    from qwl import agent

    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(agent, "MANAGED_STANDIN", str(standin))
    (tmp_path / "slow.py").write_text(SLOW)
    (tmp_path / "slow.qwl.yaml").write_text("""
qwl: "0.3"
name: slow
runtime: {type: managed_workflow, title: slow, include: [slow.py]}
tasks:
  w: {compute: {python: "slow:wait"}}
outputs: {w: "${tasks.w.result}"}
""")
    failed, out = tool("qwl_simulate", path=str(tmp_path / "slow.qwl.yaml"), timeout_seconds=3)
    assert failed and "still running on the managed-workflow stand-in after 3 seconds" in out["error"]
    folder, _ = the_job(standin)
    for _ in range(300):
        if json.loads((folder / "job.json").read_text())["status"] == "CANCELED":
            break
        time.sleep(0.1)
    assert json.loads((folder / "job.json").read_text())["status"] == "CANCELED"


def test_the_server_will_not_start_with_a_folder_that_is_not_a_stand_in(tmp_path, monkeypatch, capsys):
    from qwl import agent

    monkeypatch.setattr(agent, "MANAGED_STANDIN", None)
    assert cli.main(["mcp", "--managed-standin", str(tmp_path / "nowhere")]) == 1
    assert "is not a managed-workflow stand-in" in capsys.readouterr().err


# A stand-in for qiskit_ibm_runtime's service, as a stand-in job would meet it: three backends, the least busy of
# which the stand-in was not set up with. Nothing is contacted.
FAKE_RUNTIME = '''
class _Backend:
    def __init__(self, name, pending):
        self.name, self.pending = name, pending


class QiskitRuntimeService:
    _ALL = [_Backend("ibm_kingston", 5), _Backend("ibm_fez", 9), _Backend("ibm_torino", 0)]

    def __init__(self, *args, **kw):
        pass

    def backends(self, name=None, filters=None, **kw):
        found = [b for b in self._ALL if name is None or b.name == name]
        return [b for b in found if filters is None or filters(b)]

    def backend(self, name=None, **kw):
        return next(b for b in self._ALL if b.name == name)

    def least_busy(self, min_num_qubits=None, instance=None, filters=None, **kw):
        found = self.backends(filters=filters)
        if not found:
            raise RuntimeError("no backend matches")
        return min(found, key=lambda b: b.pending)
'''

ASK_FOR_A_BACKEND = '''
import json, sys
import qiskit_serverless
service = qiskit_serverless.get_runtime_service()
seen = {}
for name, call in (("least_busy", lambda: service.least_busy(min_num_qubits=2).name),
                   ("backends", lambda: [b.name for b in service.backends()]),
                   ("by_name", lambda: service.backend("ibm_fez").name),
                   ("allowed", lambda: service.backend("ibm_kingston").name)):
    try:
        seen[name] = call()
    except Exception as exc:
        seen[name] = "refused: " + str(exc)
print(json.dumps(seen))
'''


def test_a_job_on_a_stand_in_with_a_qpu_gets_only_the_backends_it_was_set_up_with(tmp_path):
    """A workflow whose target is least_busy asked IBM's service for the least busy machine of the whole account:
    the stand-in limited backend(name) to the machines it was set up with, and not least_busy."""
    root = tmp_path / "standin"
    managed_standin.install(root, qpus=["ibm_kingston"], python="current")
    fake = tmp_path / "fake" / "qiskit_ibm_runtime"
    fake.mkdir(parents=True)
    (fake / "__init__.py").write_text(FAKE_RUNTIME)
    (tmp_path / "job").mkdir()
    ran = subprocess.run([sys.executable, "-c", ASK_FOR_A_BACKEND], capture_output=True, text=True, timeout=60,
                         env={**os.environ, "PYTHONPATH": os.pathsep.join([str(root / "job-lib"), str(tmp_path / "fake")]),
                              "QWL_STANDIN_JOB": str(tmp_path / "job"), "QWL_STANDIN_QPU": "ibm_kingston"})
    assert ran.returncode == 0, ran.stderr
    seen = json.loads(ran.stdout)
    assert seen["allowed"] == "ibm_kingston"
    assert seen["by_name"].startswith("refused: ") and "allows only ibm_kingston" in seen["by_name"]
    assert seen["least_busy"] == "ibm_kingston"                    # ibm_torino is less busy, and not allowed
    assert seen["backends"] == ["ibm_kingston"]


def test_collect_prints_what_a_runs_expectations_came_to(tmp_path, standin, monkeypatch, capsys):
    """qwl collect printed the outputs of a run and not its expectations, which 'qwl run' prints: a run that failed
    what its workload said to expect read as a success."""
    from qwl import agent

    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "chem.py").write_text(CHEM)
    state = collected(agent.deploy(analyze_text(tmp_path, FAILS_ITS_EXPECTATION), standin=str(standin))["run_id"])
    assert state["expectations_passed"] is False
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    cli._show_run(state, False)
    out = capsys.readouterr().out
    assert "  expect     1 failed" in out
    assert "    failed         enough: ${tasks.e.result} at_least 1000 (value 100)" in out


def test_a_job_says_what_it_used_when_its_workflow_names_no_compute_profile(tmp_path, standin):
    """Without a compute profile the only note was that IBM gives a default one: what the job used was measured
    and never said."""
    _, build = compiled(tmp_path, ON_A_QPU)                   # no compute_profile, and no backend: simulated
    assert deploy(build, standin).returncode == 0
    folder, _ = the_job(standin)
    notes = json.loads((folder / "usage.json").read_text())["notes"]
    assert notes[0].startswith("used ") and " CPU seconds in " in notes[0] and " of memory at most" in notes[0]
    assert "the workflow names no compute profile; IBM gives it its default" in notes
    assert notes[0] in (folder / "log.txt").read_text()


def test_collect_names_the_qpu_jobs_of_a_stand_in_run_and_says_where_they_were_submitted(tmp_path, monkeypatch, capsys):
    """After a stand-in run on ibm_kingston, collect said its jobs were 'submitted at IBM, not from here' (they were
    submitted from this machine) and did not name them; and it put '(reported, not enforced)' after a note that
    reports nothing."""
    from qwl import agent

    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    root = tmp_path / "standin"
    managed_standin.install(root, qpus=["ibm_kingston"], python="current")
    job = root / "jobs" / "standin-x"
    (job / "state").mkdir(parents=True)
    (job / "state" / "events.jsonl").write_text("\n".join(json.dumps(e) for e in [
        {"event": "run_started"}, {"event": "backend_selected", "backend": "ibm_kingston"},
        {"event": "job_submitted", "task": "readout", "job_id": "d1qpujob", "iteration": None},
        {"event": "run_completed"}]) + "\n")
    (job / "usage.json").write_text(json.dumps({"notes": [
        "used 1.82 CPU seconds in 23.15 s (0.08 CPUs on average) and 173 MB of memory at most",
        "the workflow names no compute profile; IBM gives it its default"], "not_tested": ["IBM's queue"]}))
    run = tmp_path / "home" / "runs" / "bell-1"
    run.mkdir(parents=True)
    (run / "run.json").write_text(json.dumps({"run_id": "bell-1", "name": "bell", "kind": "managed workflow",
                                              "backend": "ibm_kingston", "target": "IBM backend ibm_kingston",
                                              "standin": str(root), "tasks": ["readout"]}))
    (run / "managed.json").write_text(json.dumps({"job_id": "standin-x", "job_status": "DONE",
                                                  "result": {"zz": 0.99}}))
    state = agent.collect("bell-1")
    assert state["standin"]["qpu_jobs"] == [{"task": "readout", "job_id": "d1qpujob", "backend": "ibm_kingston"}]
    assert "not from here" not in state["usage_not_reported"]
    assert "submitted from this machine" in state["usage_not_reported"]
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    cli._show_run(state, False)
    out = capsys.readouterr().out
    assert "  QPU job   d1qpujob  (task readout, on ibm_kingston)" in out
    assert "IBM gives it its default (reported" not in out
    assert "173 MB of memory at most (reported, not enforced)" in out
