"""An interrupted loop is continued without paying again for what it had done.

``minimize`` used to keep its evaluations in memory until the loop ended: an interruption lost them
all, and ``--resume`` evaluated every point again (on hardware, a job each).
"""

import importlib.util
import json
import os
import pathlib
import shutil

import numpy as np
import pytest
import yaml

from qwl import agent
from qwl.cli import write
from qwl.loader import load, merge
from qwl.validate import analyze

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data"


def have(*mods):
    return all(importlib.util.find_spec(m) is not None for m in mods)


ideal = pytest.mark.skipif(not have("qiskit", "qiskit_aer", "scipy"), reason="qiskit, qiskit-aer and scipy not installed")

VQE = """
qwl: "0.3"
name: vqe
circuits:
  ansatz:
    qubits: 2
    parameters: [{vector: t, length: 4}]
    ops:
      - ry(t[0]): 0
      - ry(t[1]): 1
      - cx: [0, 1]
      - ry(t[2]): 0
      - ry(t[3]): 1
observables:
  h: {paulis: {ZZ: 1.0, XI: 0.4, IX: 0.4}}
tasks:
  search:
    minimize: h
    circuit: ansatz
    initial: {random: {}}
    optimizer: {method: COBYLA, max_iterations: 60}
outputs:
  energy: ${tasks.search.value}
  parameters: ${tasks.search.parameters}
  evaluations: ${tasks.search.evaluations}
  history: ${tasks.search.history}
"""


def generated(tmp_path, name, text=VQE, **target):
    """The generated script as a module, with a state directory of its own."""
    doc = merge(yaml.safe_load(text), {"target": target}) if target else yaml.safe_load(text)
    a = analyze(doc)
    assert a.ok, a.errors
    write(a, tmp_path / name)
    spec = importlib.util.spec_from_file_location(name, tmp_path / name / "workload.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.STATE_DIR = tmp_path / name / "state"
    return mod


def counted(mod, stop_at=None):
    """Wrap the estimator the script uses: count every evaluation it is asked for, and interrupt at one of them."""
    inner, asked = mod.StatevectorEstimator, []

    class Counting(inner):
        def run(self, pubs, **kw):
            asked.append(np.asarray(pubs[0][2][0], dtype=float).copy())
            if stop_at is not None and len(asked) == stop_at:
                raise KeyboardInterrupt
            return super().run(pubs, **kw)

    mod.StatevectorEstimator = Counting
    return asked


def records(mod, task="search"):
    lines = (mod.STATE_DIR / f"{task}.evals.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines]


@ideal
def test_an_interrupted_minimize_does_only_the_remaining_evaluations(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("QWL_QUIET", "progress")
    whole = generated(tmp_path, "whole")
    everything = counted(whole)
    whole.main(["--seed", "11"])
    expected = json.loads(capsys.readouterr().out)
    assert expected["evaluations"] == len(everything) == len(expected["history"]) > 30

    mod = generated(tmp_path, "cut")
    first = counted(mod, stop_at=20)                       # interrupted while the 20th evaluation was being made
    with pytest.raises(KeyboardInterrupt):
        mod.main(["--seed", "11"])
    said = capsys.readouterr().err
    assert "minimize search: evaluation 1, best value so far" in said          # progress, as the loop runs
    kept = records(mod)
    assert [r["index"] for r in kept] == list(range(1, 20))                    # each was written as it completed
    assert all(set(r) == {"index", "x", "value", "std_error", "job_id", "iteration"} for r in kept)
    assert kept[4]["x"] == everything[4].tolist() and kept[4]["value"] == expected["history"][4]
    events = [json.loads(line) for line in (mod.STATE_DIR / "events.jsonl").read_text().splitlines()]
    assert [e["event"] for e in events][-2:] == ["task_failed", "run_interrupted"]
    assert agent._loops(mod.STATE_DIR) == {"search": {"evaluations": 19, "job_ids": [],
                                                      "best_value": min(expected["history"][:19])}}

    again = counted(mod)                                   # the same script, continued
    mod.main(["--resume"])
    out = capsys.readouterr()
    resumed = json.loads(out.out)
    assert resumed == expected                             # the result of the uninterrupted run, digit for digit
    assert len(again) == expected["evaluations"] - 19      # only what had not been evaluated was evaluated
    assert [x.tolist() for x in again] == [x.tolist() for x in everything[19:]]
    assert "19 evaluation(s) are on record and are not run again" in out.err
    assert f"{expected['evaluations']} evaluation(s), best value" in out.err and "19 answered from the record" in out.err
    assert "diverged" not in out.err
    assert [r["index"] for r in records(mod)] == list(range(1, expected["evaluations"] + 1))   # one line each, no more
    quiet = generated(tmp_path, "quiet")
    monkeypatch.setenv("QWL_QUIET", "1")
    quiet.main(["--seed", "11"])
    assert capsys.readouterr().err == ""                   # -q: no progress either


@ideal
def test_a_replay_that_leaves_the_recorded_path_says_so_and_pays_only_for_new_points(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("QWL_QUIET", "progress")
    whole = generated(tmp_path, "whole")
    counted(whole)
    whole.main(["--seed", "11"])
    expected = json.loads(capsys.readouterr().out)
    mod = generated(tmp_path, "cut")
    counted(mod, stop_at=20)
    with pytest.raises(KeyboardInterrupt):
        mod.main(["--seed", "11"])
    capsys.readouterr()
    path = mod.STATE_DIR / "search.evals.jsonl"            # the record is of some other path from evaluation 8 on
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    for record in lines[7:]:
        record["x"] = [v + 0.25 for v in record["x"]]
    path.write_text("".join(json.dumps(record) + "\n" for record in lines))
    again = counted(mod)
    mod.main(["--resume"])
    out = capsys.readouterr()
    assert json.loads(out.out) == expected                 # it went on from where the paths part, and got there
    assert len(again) == expected["evaluations"] - 7       # the seven that matched were not evaluated again
    assert ("evaluation 8 asks for a point that is not on record, so the replay has diverged from the interrupted "
            "run. Continuing from here: 7 recorded evaluation(s) were reused, 12 are not on this path") in out.err
    events = [json.loads(line) for line in (mod.STATE_DIR / "events.jsonl").read_text().splitlines()]
    assert [(e["evaluation"], e["unused"]) for e in events if e["event"] == "replay_diverged"] == [(8, 12)]


class _Job:
    """A job at a stand-in for IBM: it has an ID, can be fetched again by it, and gives its result when asked."""

    def __init__(self, service, x):
        self.x, self.service = x, service
        self.id = f"job-{len(service.jobs) + 1}"
        service.jobs[self.id] = self

    def job_id(self):
        return self.id

    def result(self):
        self.service.collected.append(self.id)
        if self.service.fail_on == self.id:
            self.service.fail_on = None
            raise KeyboardInterrupt                         # the process is stopped while the job is in the queue

        class Data:
            evs = np.array([float(np.sum((self.x - 0.5) ** 2))])
            stds = np.array([0.01])

        return [type("Pub", (), {"data": Data})]


class _Service:
    """Stands in for IBM's service: every job that is submitted is counted, and can be found again by its ID."""

    def __init__(self, mod, fail_on=None):
        from qiskit.providers.fake_provider import GenericBackendV2

        self.jobs, self.collected, self.fetched, self.fail_on = {}, [], [], fail_on
        self.device = GenericBackendV2(num_qubits=2, seed=1)
        service = self

        class Estimator:
            def __init__(self, mode=None, options=None):
                pass

            def run(self, pubs, **kw):
                return _Job(service, np.asarray(pubs[0][2][0], dtype=float).copy())

        mod.Estimator = Estimator
        mod._service = lambda: self

    def backend(self, name, **options):
        return self.device

    def job(self, job_id):
        self.fetched.append(job_id)
        return self.jobs[job_id]


@pytest.mark.skipif(not have("qiskit_ibm_runtime", "scipy"), reason="qiskit-ibm-runtime and scipy not installed")
def test_on_hardware_no_evaluation_is_paid_for_twice_and_its_jobs_are_on_record(tmp_path, capsys, monkeypatch):
    """A script built for an IBM backend, with a counting stand-in for the service: every job is a paid evaluation."""
    monkeypatch.setenv("QWL_QUIET", "1")
    whole = generated(tmp_path, "whole", backend="ibm_kingston", mode="session")
    monkeypatch.setattr(whole, "_mode", __import__("contextlib").contextmanager(lambda: (yield whole._backend())))
    uninterrupted = _Service(whole)
    whole.main(["--seed", "5"])
    expected = json.loads(capsys.readouterr().out)
    assert len(uninterrupted.jobs) == expected["evaluations"] > 10

    mod = generated(tmp_path, "cut", backend="ibm_kingston", mode="session")
    monkeypatch.setattr(mod, "_mode", __import__("contextlib").contextmanager(lambda: (yield mod._backend())))
    service = _Service(mod, fail_on="job-7")               # stopped while the seventh job is waited for
    with pytest.raises(KeyboardInterrupt):
        mod.main(["--seed", "5"])
    capsys.readouterr()
    lines = [json.loads(line) for line in (mod.STATE_DIR / "search.evals.jsonl").read_text().splitlines()]
    assert [r["job_id"] for r in lines if "value" in r] == [f"job-{n}" for n in range(1, 7)]
    assert lines[-1] == {"index": 7, "x": lines[-1]["x"], "job_id": "job-7", "iteration": None}   # written before the wait
    events = [json.loads(line) for line in (mod.STATE_DIR / "events.jsonl").read_text().splitlines()]
    submitted = [(e["job_id"], e["evaluation"]) for e in events if e["event"] == "job_submitted"]
    assert submitted == [(f"job-{n}", n) for n in range(1, 8)]                # the record lists the jobs as they go
    found = agent._loops(mod.STATE_DIR)["search"]                             # what qwl collect shows meanwhile
    assert found["evaluations"] == 6 and found["job_ids"] == [f"job-{n}" for n in range(1, 8)]

    mod.main(["--resume"])
    assert json.loads(capsys.readouterr().out) == expected
    assert service.fetched == ["job-7"]                                       # the job in the queue: fetched, not sent again
    assert len(service.jobs) == expected["evaluations"]                       # one job per evaluation, in total
    assert service.collected.count("job-7") == 2 and all(service.collected.count(j) == 1 for j in service.jobs if j != "job-7")


TWO_STEPS = """
qwl: "0.3"
name: steps
tasks:
  grow:
    repeat:
      first:
        compute: {{python: 'twice:first'}}
        args: {{index: "${{loop.index}}", log: {log!r}}}
      second:
        compute: {{python: 'flaky:step'}}
        args: {{total: "${{loop.state.total}}", index: "${{tasks.first.result}}", log: {log2!r}, fail_flag: {flag!r}}}
    max_iterations: 10
    state: {{total: 0}}
    update: {{total: "${{tasks.second.result.total}}"}}
    until: ${{tasks.second.result.done}}
outputs:
  total: ${{tasks.grow.state.total}}
  iterations: ${{tasks.grow.iterations}}
"""


@pytest.mark.skipif(not have("qiskit", "numpy"), reason="generated scripts need qiskit and numpy")
def test_an_interrupted_iteration_keeps_the_tasks_it_had_finished(tmp_path, capsys, monkeypatch):
    """A repeat is continued after its last whole iteration; inside the interrupted one, a finished task is kept."""
    monkeypatch.setenv("QWL_QUIET", "1")
    shutil.copy(DATA / "flaky.py", tmp_path / "flaky.py")
    (tmp_path / "twice.py").write_text("def first(index, log):\n    open(log, 'a').write(f'{index}\\n')\n    return index\n")
    log, log2, flag = tmp_path / "first.log", tmp_path / "second.log", tmp_path / "fail.flag"
    path = tmp_path / "steps.qwl.yaml"
    path.write_text(TWO_STEPS.format(log=str(log), log2=str(log2), flag=str(flag)))
    a = analyze(load(path))
    assert a.ok, a.errors
    write(a, tmp_path / "build")
    spec = importlib.util.spec_from_file_location("steps_generated", tmp_path / "build" / "workload.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.STATE_DIR = tmp_path / "state"
    flag.write_text("x")
    with pytest.raises(RuntimeError, match="simulated interruption"):         # fails in 'second' of the third iteration
        mod.main([])
    assert log.read_text().split() == ["0", "1", "2"] and log2.read_text().split() == ["0", "1", "2"]
    flag.unlink()
    mod.main(["--resume"])
    assert json.loads(capsys.readouterr().out) == {"total": 15, "iterations": 5}
    assert log.read_text().split() == ["0", "1", "2", "3", "4"]               # 'first' of iteration three was not run again
    assert log2.read_text().split() == ["0", "1", "2", "2", "3", "4"]         # 'second' of it was: it had not finished
    events = [json.loads(line) for line in (tmp_path / "state" / "events.jsonl").read_text().splitlines()]
    assert [(e["task"], e["iteration"]) for e in events if e["event"] == "task_kept"] == [("first", [2])]
