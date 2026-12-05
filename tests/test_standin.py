"""Tests for the Slurm stand-in: the generated job files, run on this machine by commands named as Slurm's are.

Nothing here contacts IBM Quantum or needs Slurm. The QPU part is tested as far as a job can see it:
the variables QRMI reads are set from a configuration file in the plugin's format.
"""

import json
import os
import subprocess
import sys
import time

import pytest

from qwl import cli, standin
from test_qwl import EX, EXACT_TFIM3, ideal, sqd

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the stand-in runs batch scripts with a POSIX shell")


def have(*mods):
    import importlib.util

    return all(importlib.util.find_spec(m) is not None for m in mods)


@pytest.fixture
def slurm(tmp_path, monkeypatch):
    """A stand-in installed in a fresh directory and put first on PATH, as a person would."""
    made = standin.install(tmp_path / "slurm")
    monkeypatch.setenv("PATH", os.pathsep.join([made["bin"], os.path.dirname(sys.executable), os.environ["PATH"]]))
    monkeypatch.setenv("QWL_SLURM_STANDIN", made["directory"])
    monkeypatch.delenv("SBATCH_WAIT", raising=False)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    return work


def script(path, body, *directives):
    path.write_text("#!/bin/bash\n" + "".join(f"#SBATCH {d}\n" for d in directives) + body + "\n")
    return path.name


def sh(*cmd, expect=0, **env):
    proc = subprocess.run(cmd, capture_output=True, text=True, env={**os.environ, **env})
    assert proc.returncode == expect, proc.stdout + proc.stderr
    return proc


def finished(jid, seconds=20):
    deadline = time.time() + seconds
    while time.time() < deadline:
        job = standin.read(jid)
        if job["state"] not in standin.ACTIVE:
            return job
        time.sleep(0.05)
    raise AssertionError(f"job {jid} still {job['state']} ({job['reason']})")


def test_sbatch_reads_directives_runs_in_the_submit_directory_and_writes_the_output_file(slurm):
    name = script(slurm / "a.sh", 'echo "$SLURM_JOB_ID $SLURM_JOB_NAME $SLURM_CPUS_PER_TASK $PWD $*"',
                  "--job-name=hello", "--output=hello-%j.out", "--cpus-per-task=4", "--partition=hybrid  # a comment")
    out = sh("sbatch", name, "x", "y z").stdout
    assert out == "Submitted batch job 1\n"
    job = finished(1)
    assert (job["state"], job["exit_code"], job["options"]["partition"]) == ("COMPLETED", 0, "hybrid")
    assert (slurm / "hello-1.out").read_text() == f"1 hello 4 {slurm} x y z\n"
    # The command line wins over the script, and --parsable prints the number alone.
    assert sh("sbatch", "--parsable", "-J", "other", "--output", "%x.txt", name).stdout == "2\n"
    finished(2)
    assert (slurm / "other.txt").read_text().startswith("2 other 4 ")
    assert "--qpu=names" in sh("sbatch", "--help").stdout         # how the real plugin's presence is checked


def test_sbatch_copies_the_script_and_refuses_what_is_not_one(slurm):
    name = script(slurm / "a.sh", "sleep 0.3; echo first")
    sh("sbatch", name)
    (slurm / "a.sh").write_text("#!/bin/bash\necho edited\n")      # edited while job 1 is still asleep
    assert finished(1)["state"] == "COMPLETED"
    assert (slurm / "slurm-1.out").read_text() == "first\n"        # the job ran what was submitted
    (slurm / "plain.txt").write_text("echo hi\n")
    assert "does not look like a batch script" in sh("sbatch", "plain.txt", expect=1).stderr
    assert "Unable to open file" in sh("sbatch", "missing.sh", expect=1).stderr
    assert "job arrays" in sh("sbatch", "--array=1-3", name, expect=1).stderr
    assert "Invalid --time" in sh("sbatch", "--time=soon", name, expect=1).stderr


def test_a_job_waits_for_the_jobs_it_depends_on_and_never_runs_if_one_fails(slurm):
    first = script(slurm / "first.sh", "sleep 0.4; date +%s%N > first.done")
    second = script(slurm / "second.sh", "test -f first.done && date +%s%N > second.done")
    a = sh("sbatch", "--parsable", first).stdout.strip()
    b = sh("sbatch", "--parsable", f"--dependency=afterok:{a}", second).stdout.strip()
    assert standin.read(b)["state"] == "PENDING" and standin.read(b)["reason"] == "Dependency"
    assert "(Dependency)" in sh("squeue").stdout
    assert finished(b)["state"] == "COMPLETED"
    assert int((slurm / "first.done").read_text()) < int((slurm / "second.done").read_text())
    assert sh("squeue", "-h").stdout == ""                          # nothing active is left to list

    bad = script(slurm / "bad.sh", "exit 3")
    c = sh("sbatch", "--parsable", bad).stdout.strip()
    d = sh("sbatch", "--parsable", f"--dependency=afterok:{c}", script(slurm / "never.sh", "touch never.done"))
    e = sh("sbatch", "--parsable", f"--dependency=afterany:{c}", script(slurm / "any.sh", "touch any.done"))
    assert (finished(c)["state"], finished(c)["exit_code"]) == ("FAILED", 3)
    assert finished(e.stdout.strip())["state"] == "COMPLETED" and (slurm / "any.done").exists()
    deadline = time.time() + 10
    while standin.read(d.stdout.strip())["reason"] != "DependencyNeverSatisfied" and time.time() < deadline:
        time.sleep(0.05)
    stuck = standin.read(d.stdout.strip())                          # as Slurm leaves it: pending, for ever
    assert (stuck["state"], stuck["reason"]) == ("PENDING", "DependencyNeverSatisfied")
    assert not (slurm / "never.done").exists()
    # A job that waits for one that will never start is in the same position, and says so instead of waiting on.
    f = sh("sbatch", "--parsable", f"--dependency=afterok:{d.stdout.strip()}", script(slurm / "later.sh", "touch later.done"))
    deadline = time.time() + 10
    while standin.read(f.stdout.strip())["reason"] != "DependencyNeverSatisfied" and time.time() < deadline:
        time.sleep(0.05)
    assert standin.read(f.stdout.strip())["reason"] == "DependencyNeverSatisfied" and not (slurm / "later.done").exists()
    rows = sh("sacct", "-n", "-P", "-j", f"{c},{d.stdout.strip()}").stdout.split()
    assert rows == [f"{c}|bad.sh|FAILED|3:0", f"{d.stdout.strip()}|never.sh|PENDING|0:0"]
    sh("scancel", d.stdout.strip())
    assert standin.read(d.stdout.strip())["state"] == "CANCELLED"
    assert "Job dependency problem" in sh("sbatch", "--dependency=afterok:999", bad, expect=1).stderr


def test_wait_returns_the_exit_code_and_the_time_limit_ends_a_job(slurm):
    sh("sbatch", "--wait", script(slurm / "bad.sh", "exit 7"), expect=7)
    sh("sbatch", script(slurm / "good.sh", "true"), SBATCH_WAIT="1")
    assert standin.read(2)["state"] == "COMPLETED"                  # no waiting needed: sbatch returned after the job
    started = time.time()
    sh("sbatch", "--wait", "--time=0:01", script(slurm / "slow.sh", "echo started; sleep 30"), expect=1)
    job = standin.read(3)
    assert (job["state"], job["reason"]) == ("TIMEOUT", "TimeLimit") and time.time() - started < 15
    assert "DUE TO TIME LIMIT" in (slurm / "slurm-3.out").read_text()
    assert [standin.seconds(t) for t in ("90", "1:30", "01:00:00", "1-0", "1-01:30", "2-00:00:05")] == [
        5400, 90, 3600, 86400, 91800, 172805]


HUNGRY = "python -c \"x = b'x' * (200 << 20); import time; time.sleep(1.5); print(len(x))\""     # holds 200 MB


def test_a_job_that_uses_more_memory_than_it_asked_for_is_ended_as_slurm_would(slurm):
    """It used to complete, which reads as 'this will work on the cluster'. A real cluster kills it."""
    sh("sbatch", "--wait", "--mem=100M", script(slurm / "hungry.sh", HUNGRY), expect=1)
    job = standin.read(1)
    assert (job["state"], job["reason"]) == ("OUT_OF_MEMORY", "OutOfMemory")
    usage = job["usage"]
    assert usage["requested"] == {"memory_bytes": 100 << 20, "cpus": 1, "seconds": None}
    assert usage["peak_memory_bytes"] > 100 << 20 and usage["wall_seconds"] < 10
    assert usage["over_memory"].startswith("peak ") and usage["over_memory"].endswith(
        "of 100 MB requested: a real cluster would kill this job")
    said = (slurm / "slurm-1.out").read_text()
    assert "oom_kill event in StepId=1.batch" in said and "asked for 100 MB" in said and "209715200" not in said
    assert "1|hungry.sh|OUT_OF_MEMORY|0:125" in sh("sacct", "-n", "-P").stdout          # the name Slurm gives it
    # A job that waits for it never starts, as after any failure.
    sh("sbatch", "--dependency=afterok:1", script(slurm / "next.sh", "echo next"))
    time.sleep(1)
    assert standin.read(2)["reason"] == "DependencyNeverSatisfied"

    # With the flag, the job is left to finish and the overrun is only reported.
    sh("sbatch", "--wait", "--mem=100M", "hungry.sh", QWL_STANDIN_MEMORY="warn")
    warned = standin.read(3)
    assert warned["state"] == "COMPLETED" and warned["usage"]["peak_memory_bytes"] > 200 << 20
    assert "a real cluster would kill this job" in warned["usage"]["over_memory"]
    # Within its request, a job completes, and what it used is on record beside what it asked for.
    sh("sbatch", "--wait", "--mem=1G", "--time=5:00", "-c", "2", "hungry.sh")
    fine = standin.read(4)
    assert fine["state"] == "COMPLETED" and "over_memory" not in fine["usage"]
    assert fine["usage"]["requested"] == {"memory_bytes": 1 << 30, "cpus": 2, "seconds": 300}
    assert 200 << 20 < fine["usage"]["peak_memory_bytes"] < 1 << 30 and 1.4 < fine["usage"]["wall_seconds"] < 10
    assert fine["usage"]["cpu_seconds"] >= 0
    # A job with no memory request has nothing to exceed; its use is recorded all the same.
    sh("sbatch", "--wait", script(slurm / "plain.sh", "true"))
    assert standin.read(5)["usage"]["requested"]["memory_bytes"] is None and standin.read(5)["state"] == "COMPLETED"
    assert [standin.memory_bytes(t) for t in ("512", "512M", "8G", "1.5G", "2048K", "1T")] == [
        512 << 20, 512 << 20, 8 << 30, 3 << 29, 2 << 20, 1 << 40]
    assert "Invalid --mem specification" in sh("sbatch", "--mem=lots", "plain.sh", expect=1).stderr
    assert standin.requested({"mem-per-cpu": "2G", "cpus-per-task": "4", "ntasks": "2"}) == {
        "cpus": 8, "memory_bytes": 16 << 30}


def test_jobs_whose_dependencies_are_met_run_at_the_same_time(slurm):
    """Two independent jobs used to run one after the other. A cluster runs them side by side."""
    nap = script(slurm / "nap.sh", "sleep 2")
    for _ in range(2):
        sh("sbatch", nap)
    sh("sbatch", "--dependency=afterok:1:2", script(slurm / "after.sh", "true"))
    a, b, after = finished(1), finished(2), finished(3)
    assert a["started"] < b["ended"] and b["started"] < a["ended"]              # their running times overlap
    assert after["started"] >= max(a["ended"], b["ended"])                      # and what depends on both still waits
    # Not more at once than the machine has CPUs for: with one CPU, one job at a time.
    for _ in range(2):
        sh("sbatch", nap, QWL_STANDIN_CPUS="1")
    time.sleep(0.5)
    states = sorted((standin.read(j)["state"], standin.read(j)["reason"]) for j in (4, 5))
    assert states == [("PENDING", "Resources"), ("RUNNING", "None")]
    c, d = finished(4), finished(5)
    first, second = sorted((c, d), key=lambda job: job["started"])
    assert second["started"] >= first["ended"]
    # A job that asks for more CPUs than are free waits for them.
    sh("sbatch", "-c", "2", nap, QWL_STANDIN_CPUS="2")
    sh("sbatch", "-c", "1", nap, QWL_STANDIN_CPUS="2")
    time.sleep(0.5)
    assert standin.read(7)["reason"] == "Resources" and standin.read(6)["cpus"] == 2
    finished(6), finished(7)


def test_scancel_stops_a_running_job(slurm):
    jid = sh("sbatch", "--parsable", script(slurm / "slow.sh", "sleep 30; touch finished")).stdout.strip()
    deadline = time.time() + 10
    while standin.read(jid)["state"] != "RUNNING" and time.time() < deadline:
        time.sleep(0.05)
    sh("scancel", jid)
    time.sleep(0.5)
    job = standin.read(jid)
    assert job["state"] == "CANCELLED" and not (slurm / "finished").exists()
    sh("scancel", "999", expect=1)


def test_qpu_sets_what_qrmi_reads_from_a_configuration_in_the_plugins_format(slurm, tmp_path, capsys):
    assert cli.main(["slurm-standin", str(tmp_path / "slurm"), "--qpu", "ibm_kingston,ibm_boston"]) == 0
    said = capsys.readouterr().out
    assert "use QPU time" in said and "not Slurm" in said
    config = tmp_path / "slurm" / "qrmi_config.json"
    assert oct(config.stat().st_mode & 0o777) == "0o600"
    doc = json.loads(config.read_text())
    assert [r["name"] for r in doc["resources"]] == ["ibm_kingston", "ibm_boston"]
    assert "stand-in-key" not in config.read_text()                 # the file names the variable, not the key
    cli.main(["slurm-standin", str(tmp_path / "slurm"), "--qpu", "ibm_boston,ibm_fez"])       # adds, keeps
    assert [r["name"] for r in json.loads(config.read_text())["resources"]] == ["ibm_kingston", "ibm_boston", "ibm_fez"]

    body = ('echo "$QRMI_JOB_QPU_RESOURCES|$QRMI_JOB_QPU_TYPES|$SLURM_JOB_QPU_RESOURCES|$SLURM_JOB_QPU_TYPES"\n'
            'echo "$ibm_kingston_QRMI_IBM_QCS_IAM_APIKEY|$ibm_kingston_QRMI_IBM_QCS_SERVICE_CRN|'
            '$ibm_kingston_QRMI_IBM_QCS_ENDPOINT|${ibm_boston_QRMI_IBM_QCS_ENDPOINT:-unset}"')
    name = script(slurm / "q.sh", body, "--qpu=ibm_kingston,ibm_nowhere")
    keys = {"QISKIT_IBM_TOKEN": "stand-in-key-for-this-test", "QISKIT_IBM_INSTANCE": "crn:stand-in"}
    sh("sbatch", "--wait", name, **keys)
    kind = "ibm-quantum-compute-service"
    assert (slurm / "slurm-1.out").read_text().splitlines() == [
        f"ibm_kingston|{kind}|ibm_kingston|{kind}",                 # the resource nobody configured is dropped
        "stand-in-key-for-this-test|crn:stand-in|https://quantum.cloud.ibm.com/api/v1|unset"]
    record = (tmp_path / "slurm" / "jobs" / "1" / "job.json").read_text()
    assert json.loads(record)["qpu_resources"] == ["ibm_kingston"] and json.loads(record)["qpu_ignored"] == ["ibm_nowhere"]
    assert "stand-in-key-for-this-test" not in record

    sh("sbatch", "--wait", name, expect=1, QISKIT_IBM_INSTANCE="crn:stand-in", QISKIT_IBM_TOKEN="")    # no key
    assert standin.read(2)["state"] == "FAILED"
    assert "needs the variable QISKIT_IBM_TOKEN" in (slurm / "slurm-2.out").read_text()
    # A job that asks for no QPU is given none of this.
    sh("sbatch", "--wait", script(slurm / "plain.sh", 'echo "${QRMI_JOB_QPU_RESOURCES:-none}"'), **keys)
    assert (slurm / "slurm-3.out").read_text() == "none\n"


def test_srun_starts_the_program_passes_stdin_and_can_hand_over_to_an_mpi_launcher(slurm):
    proc = subprocess.run(["srun", "--kill-on-bad-exit=1", "--input=0", "-n", "4", sys.executable, "-c",
                           "import sys; print(sys.stdin.read().upper(), sys.argv[1:])", "--bits=x", "-n"],
                          input="request", capture_output=True, text=True)
    assert proc.returncode == 0 and proc.stdout == "REQUEST ['--bits=x', '-n']\n"     # the program's own options are its own
    assert "1 process in place of 4 tasks" in proc.stderr
    assert subprocess.run(["srun", "sh", "-c", "exit 5"]).returncode == 5
    assert "execve()" in sh("srun", "no-such-program", expect=1).stderr
    (slurm / "launcher").write_text('#!/bin/sh\necho "launcher $1 $2"; shift 2; exec "$@"\n')
    (slurm / "launcher").chmod(0o755)
    out = sh("srun", "-n", "4", "echo", "ran", QWL_STANDIN_MPIRUN=str(slurm / "launcher")).stdout
    assert out == "launcher -n 4\nran\n"


@ideal
@sqd
def test_the_pipelines_generated_slurm_files_run_unchanged(slurm, tmp_path):
    """submit.sh and the three .sbatch files, exactly as compiled for a cluster, with the ideal simulator behind them."""
    profile = tmp_path / "cluster.yaml"
    profile.write_text("runtime: {type: slurm, coupling: loose, state_dir: state}\n"
                       "tasks: {diagonalize: {mpi: true, resources: {mpi_tasks: 4, cpus: 2, walltime: 10m}}}\n")
    build = slurm / "build"
    assert cli.main(["compile", str(EX / "11-diagonalization-pipeline.qwl.yaml"), "-f", str(profile),
                     "--simulator", "ideal", "-o", str(build)]) == 0
    os.symlink(EX / "lib", build / "lib")
    assert "srun --kill-on-bad-exit=1" in (build / "workload.py").read_text()
    out = sh(str(build / "submit.sh")).stdout                       # returns at once; Slurm's order does the rest
    where, jobs = out.splitlines()[0], out.splitlines()[1:]
    assert " ".join(jobs).split() == ["preflight:", "job", "1", "sample:", "job", "2", "diagonalize:", "job", "3",
                                      "summary:", "job", "4"]
    assert finished(4, seconds=120)["state"] == "COMPLETED"
    assert [standin.read(j)["state"] for j in (1, 2, 3)] == ["COMPLETED"] * 3
    assert "preflight: ready" in (build / "diagonalization-pipeline-preflight-1.out").read_text()
    assert standin.read(2)["dependency"] == [{"type": "afterok", "jobs": [1]}]         # every task waits for the preflight
    # The submission made a run of its own under the state directory, and its three jobs shared it.
    run_dir = build / where.removeprefix("run directory: ")
    assert run_dir.parent == build / "state" / "runs" and (build / "state" / "latest").resolve() == run_dir.resolve()
    result = json.loads((run_dir / "outputs.json").read_text())["result"]
    assert abs(result["energy"] - EXACT_TFIM3) < 1e-9
    assert json.loads((run_dir / "run.json").read_text())["status"] == "completed"
    assert not (build / "state" / "outputs.json").exists()
    sh(str(build / "submit.sh"))                                    # submitted again: a second run beside the first
    assert finished(8, seconds=120)["state"] == "COMPLETED"
    assert len(list((build / "state" / "runs").iterdir())) == 2
    assert json.loads((run_dir / "outputs.json").read_text())["result"] == result
    assert "task diagonalize: done" in (build / "diagonalization-pipeline-diagonalize-3.out").read_text()
    assert standin.read(3)["options"]["ntasks"] == "4"


@ideal
@sqd
def test_the_loops_generated_job_file_runs_unchanged_and_resumes(slurm, tmp_path):
    """job.sbatch for the closed loop, one allocation: run, then resubmitted with --resume as on a cluster."""
    profile = tmp_path / "cluster.yaml"
    profile.write_text("runtime: {type: slurm, coupling: tight, state_dir: state, resources: {walltime: 10m}}\n")
    build = slurm / "build"
    assert cli.main(["compile", str(EX / "10-diagonalization.qwl.yaml"), "-f", str(profile),
                     "--simulator", "ideal", "-o", str(build)]) == 0
    os.symlink(EX / "lib", build / "lib")
    os.chdir(build)
    sh("sbatch", "--wait", "job.sbatch")
    run_dir = (build / "state" / "latest").resolve()                # the script made a directory for its run
    out = json.loads((run_dir / "outputs.json").read_text())
    assert abs(out["energy"] - EXACT_TFIM3) < 1e-9 and out["converged"] is True
    before = (run_dir / "refine.pkl").stat().st_mtime_ns
    sh("sbatch", "--wait", "job.sbatch", "--resume")                # the script's own arguments reach workload.py
    assert (run_dir / "refine.pkl").stat().st_mtime_ns == before
    assert [p.name for p in (build / "state" / "runs").iterdir()] == [run_dir.name]     # continued, not run anew
    sh("sbatch", "--wait", "job.sbatch")                            # the job file again: a second run
    assert len(list((build / "state" / "runs").iterdir())) == 2 and (run_dir / "outputs.json").exists()
    assert "#SBATCH --time=00:10:00" in (build / "job.sbatch").read_text() and standin.read(1)["time_limit"] == 600


# ------------------------------------------- qwl run and qwl_simulate on a Slurm workload
JOBS = """
qwl: "0.3"
name: bell-jobs
runtime:
  type: slurm
  coupling: loose
  resources: {cpus: 4, memory: 8G, walltime: 10m}
circuits:
  measured: {qubits: 2, ops: [{h: 0}, {cx: [0, 1]}, measure_all]}
  bell: {qubits: 2, ops: [{h: 0}, {cx: [0, 1]}]}
observables:
  zz: {paulis: {ZZ: 1.0}}
  xx: {paulis: {XX: 1.0}}
tasks:
  count: {sample: measured, shots: 1000}
  check: {estimate: bell, observables: [zz, xx], needs: [count]}
outputs:
  histogram: ${tasks.count.counts}
  zz: ${tasks.check.values.zz}
"""


@pytest.fixture
def no_slurm(tmp_path, monkeypatch):
    """A machine with no Slurm of its own: the stand-in is set up where QWL is told to keep it."""
    import shutil

    assert shutil.which("sbatch") is None, "these tests are for a machine without Slurm"
    monkeypatch.setenv("QWL_SLURM_STANDIN", str(tmp_path / "standin"))
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    return tmp_path


@ideal
def test_qwl_run_runs_a_slurm_workload_as_its_jobs(no_slurm, capsys):
    (no_slurm / "w.qwl.yaml").write_text(JOBS)
    assert cli.main(["run", "w.qwl.yaml", "--json"]) == 0
    said = capsys.readouterr()
    out = json.loads(said.out)
    assert set(out["histogram"]) == {"00", "11"} and abs(out["zz"] - 1) < 1e-9
    assert "stand-in" in said.err and "count" in said.err and "check" in said.err         # it says what ran the jobs
    monkeypatch_root = os.environ["QWL_SLURM_STANDIN"]
    checked, first, second = (json.load(open(os.path.join(monkeypatch_root, "jobs", n, "job.json"))) for n in "123")
    assert (checked["state"], first["state"], second["state"]) == ("COMPLETED", "COMPLETED", "COMPLETED")
    assert checked["name"] == "bell-jobs-preflight" and first["dependency"] == [{"type": "afterok", "jobs": [1]}]
    assert second["dependency"] == [{"type": "afterok", "jobs": [1, 2]}]                    # chained, as submit.sh says
    assert first["options"]["cpus-per-task"] == "4" and first["options"]["mem"] == "8G"     # the requests reached it
    # One job for the whole workload, and options for the script passed through it.
    (no_slurm / "t.qwl.yaml").write_text(JOBS.replace("coupling: loose", "coupling: tight"))
    assert cli.main(["run", "t.qwl.yaml", "--json"]) == 0
    assert "(all tasks)" in capsys.readouterr().err
    assert cli.main(["run", "t.qwl.yaml", "--resume", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["zz"] == out["zz"]
    assert cli.main(["run", "w.qwl.yaml", "--resume"]) == 1                                 # per-task jobs take no options
    assert "coupling: loose" in capsys.readouterr().err
    # Every run has a directory of its own, and its jobs read and write only there.
    kept = sorted((no_slurm / ".qwl" / "bell-jobs" / "runs").iterdir(), key=lambda d: json.load(open(d / "run.json"))["started"])
    assert len(kept) == 2                                                                   # w and t; t again was a resume
    for run_dir in kept:
        assert json.load(open(run_dir / "outputs.json"))["zz"] == out["zz"]
        assert {"count.pkl", "check.pkl", "events.jsonl", "run.json"} <= {p.name for p in run_dir.iterdir()}
        assert json.load(open(run_dir / "run.json"))["run_id"] == run_dir.name
    assert json.load(open(kept[0] / "outputs.json")) == out                                 # the first run's own results
    assert not (no_slurm / ".qwl" / "bell-jobs" / "outputs.json").exists()
    assert (no_slurm / ".qwl" / "bell-jobs" / "latest").resolve() == kept[-1].resolve()


@ideal
def test_the_simulate_tool_runs_a_slurm_workload_and_returns_its_jobs(no_slurm):
    from qwl import agent

    out = agent.simulate(document=JOBS)
    assert out["ok"] and set(out["outputs"]["histogram"]) == {"00", "11"}
    ran = out["slurm"]
    assert ran["scheduler"] == "stand-in"
    assert [(j["task"], j["state"]) for j in ran["jobs"]] == [
        ("preflight", "COMPLETED"), ("count", "COMPLETED"), ("check", "COMPLETED")]
    assert set(ran["job_files"]) == {"qwl-preflight.sbatch", "count.sbatch", "check.sbatch", "submit.sh"}
    assert "#SBATCH --cpus-per-task=4" in ran["job_files"]["check.sbatch"]
    assert "--dependency=afterok:${jid__preflight}:${jid_count} check.sbatch" in ran["job_files"]["submit.sh"]
    tight = agent.simulate(document=JOBS.replace("coupling: loose", "coupling: tight"))
    assert set(tight["slurm"]["job_files"]) == {"job.sbatch"} and len(tight["slurm"]["jobs"]) == 1
    # A workload that names a backend is simulated all the same, and never reaches for a QPU.
    on_hardware = agent.simulate(document=JOBS.replace("runtime:", "target: {backend: ibm_kingston}\nruntime:"))
    assert on_hardware["ok"] and "--qpu" not in "".join(on_hardware["slurm"]["job_files"].values())


@ideal
def test_the_jobs_of_a_slurm_run_share_one_seed_and_a_run_repeats_with_it(no_slurm):
    from qwl import agent

    loose = JOBS.replace("shots: 1000", "shots: 4000")
    assert loose != JOBS and "seed" not in loose
    first, second = agent.simulate(document=loose), agent.simulate(document=loose)
    assert first["seed"] != second["seed"] and first["outputs"] != second["outputs"]
    assert agent.simulate(document=loose, seed=first["seed"])["outputs"] == first["outputs"]
    tight = loose.replace("coupling: loose", "coupling: tight")
    one = agent.simulate(document=tight)
    assert agent.simulate(document=tight, seed=one["seed"])["outputs"] == one["outputs"]


PAIR = """
qwl: "0.3"
name: pair
runtime: {type: slurm, coupling: loose, resources: {memory: 2G, walltime: 5m}}
tasks:
  a: {launch: [python, -c, "import time; time.sleep(3); print(1)"], capture: json}
  b: {launch: [python, -c, "import time; time.sleep(3); print(2)"], capture: json}
outputs: {a: "${tasks.a.result}", b: "${tasks.b.result}"}
"""
HUNGRY_WORKLOAD = """
qwl: "0.3"
name: hungry
runtime: {type: slurm, coupling: loose}
tasks:
  big:
    launch: [python, -c, "x = b'x' * (900 << 20); import time; time.sleep(1); print(1)"]
    capture: json
    resources: {memory: 400M, walltime: 5m}
  after: {launch: [python, -c, "print(2)"], capture: json, needs: [big]}
outputs: {r: "${tasks.big.result}"}
"""


@pytest.mark.skipif(not have("qiskit", "numpy"), reason="generated scripts need qiskit and numpy")
def test_a_run_on_the_stand_in_says_what_each_job_used_and_what_was_not_tested(no_slurm, capsys):
    """The summary used to say only 'stand-in' and COMPLETED, which reads as 'this will work on the cluster'."""
    from qwl import agent

    (no_slurm / "pair.qwl.yaml").write_text(PAIR)
    started = time.time()
    assert cli.main(["run", "pair.qwl.yaml", "--json"]) == 0
    took = time.time() - started
    said = capsys.readouterr()
    assert json.loads(said.out) == {"a": 1, "b": 2}
    lines = said.err.splitlines()
    rows = [line for line in lines if line.startswith("job ")]
    assert len(rows) == 3 and all("COMPLETED" in row for row in rows)                 # the preflight, a and b
    for row in rows:                                                                  # used beside requested, for every job
        assert " wall " in row and " cpu " in row and " memory " in row, row
    assert "of 5m" in rows[1] and "MB of 2.0 GB requested" in rows[1] and "on 1 CPU requested" in rows[1]
    (note,) = [line for line in lines if line.startswith("not tested by the stand-in: ")]
    for what in ("queueing and scheduling", "CPU and GPU limits", "nodes and MPI", "acquiring the QPU"):
        assert what in note, what
    assert "Memory requests and time limits are enforced" in note and "not that a cluster will run them" in note
    jobs = {standin.read(n)["name"]: standin.read(n) for n in (1, 2, 3)}
    a, b = jobs["pair-a"], jobs["pair-b"]
    assert a["started"] < b["ended"] and b["started"] < a["ended"]                    # the two ran side by side
    assert took < a["usage"]["wall_seconds"] + b["usage"]["wall_seconds"] + 2         # so the run took one job's time

    out = agent.simulate(document=PAIR)                                               # the tool says the same
    assert out["slurm"]["not_tested"] == list(standin.NOT_TESTED) and out["slurm"]["memory_requests"] == "enforced"
    for job in out["slurm"]["jobs"]:
        assert job["state"] == "COMPLETED" and job["usage"]["peak_memory_bytes"] > 0 and job["usage"]["wall_seconds"] > 0
        assert set(job["usage"]["requested"]) == {"memory_bytes", "cpus", "seconds"}

    # A job that goes over its memory request fails the run, by the name Slurm gives it, and says by how much.
    (no_slurm / "hungry.qwl.yaml").write_text(HUNGRY_WORKLOAD)
    assert cli.main(["run", "hungry.qwl.yaml", "--json"]) == 1
    said = capsys.readouterr().err
    assert "big              OUT_OF_MEMORY" in said and "after            NEVER STARTED" in said
    assert "of 400 MB requested: a real cluster would kill this job" in said
    assert "not tested by the stand-in" in said
    with pytest.raises(agent.ToolError, match="OUT_OF_MEMORY.*a real cluster would kill this job"):
        agent.simulate(document=HUNGRY_WORKLOAD)
    os.environ["QWL_STANDIN_MEMORY"] = "warn"                                         # the flag: report, do not fail
    try:
        warned = agent.simulate(document=HUNGRY_WORKLOAD)
    finally:
        del os.environ["QWL_STANDIN_MEMORY"]
    big = [j for j in warned["slurm"]["jobs"] if j["task"] == "big"][0]
    assert warned["outputs"] == {"r": 1} and big["state"] == "COMPLETED" and warned["slurm"]["memory_requests"] == "reported only"
    assert "a real cluster would kill this job" in big["usage"]["over_memory"]


def test_a_slurm_run_on_hardware_needs_its_plans_approval_code(no_slurm, capsys, monkeypatch):
    (no_slurm / "w.qwl.yaml").write_text(JOBS.replace("runtime:", "target: {backend: ibm_kingston}\nruntime:"))
    submitted = []
    monkeypatch.setattr("qwl.slurm_run.run", lambda *a, **k: submitted.append(a) or {})
    assert cli.main(["run", "w.qwl.yaml"]) == 1 and not submitted                           # no code: nothing is submitted
    assert "needs the approval code of its plan" in capsys.readouterr().err
    assert cli.main(["run", "w.qwl.yaml", "--approve", "000000000000"]) == 1 and not submitted
    assert cli.main(["plan", "w.qwl.yaml"]) == 0
    plan = capsys.readouterr().out
    assert "via QRMI" in plan and "approval:  " in plan
