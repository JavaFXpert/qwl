"""Tests for the QWL 0.3 reference implementation.

Static tests need only pyyaml and jsonschema. Tests marked ``ideal`` run
generated scripts on the ideal simulator (qiskit + qiskit-aer); tests marked
``device`` use the IBM primitives in local testing mode on a simulated device.
Nothing here contacts IBM Quantum: cloud behavior is tested with stand-in jobs.
"""

import copy
import glob
import importlib.util
import json
import math
import os
import pathlib
import py_compile
import shutil
import subprocess
import sys

import pytest
import yaml

from qwl import cli, refs
from qwl.cli import write
from qwl.loader import VERBS, QwlError, load, merge, parse_sets
from qwl.pretty import render
from qwl.schema import SCHEMA
from qwl.validate import analyze

ROOT = pathlib.Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
DATA = ROOT / "tests" / "data"
EXAMPLES = sorted(glob.glob(str(EX / "*.qwl.yaml")))
PROFILE = lambda name: str(EX / "profiles" / f"{name}.yaml")  # noqa: E731
COMBOS = [(os.path.basename(p), ()) for p in EXAMPLES] + [
    ("01-bell.qwl.yaml", ("ibm",)),
    ("01-bell.qwl.yaml", ("ibm-hpc-try",)),
    ("03-estimate.qwl.yaml", ("device",)),
    ("09-active-correction.qwl.yaml", ("nighthawk-qec",)),
    ("10-diagonalization.qwl.yaml", ("ibm-hpc",)),
    ("10-diagonalization.qwl.yaml", ("ibm-managed",)),
    ("11-diagonalization-pipeline.qwl.yaml", ("ibm-hpc-pipeline",)),
    ("15-maxcut-vqe.qwl.yaml", ("maxcut-managed",)),
]
EXACT_TFIM3 = -2.786586850674375      # open 3-site chain, j = 1, h = 0.7


def have(*mods):
    return all(importlib.util.find_spec(m) is not None for m in mods)


ideal = pytest.mark.skipif(not have("qiskit", "qiskit_aer"), reason="qiskit and qiskit-aer not installed")
device = pytest.mark.skipif(not have("qiskit_ibm_runtime", "qiskit_aer", "samplomatic"),
                            reason="IBM primitives for local testing not installed")
scripts = pytest.mark.skipif(not have("qiskit", "numpy"), reason="generated scripts need qiskit and numpy")
sqd = pytest.mark.skipif(not have("qiskit_addon_sqd"), reason="qiskit-addon-sqd not installed")


def check(text, *overlays):
    doc = yaml.safe_load(text)
    for o in overlays:
        doc = merge(doc, yaml.safe_load(o))
    return analyze(doc)


def errors(text, *overlays):
    return "\n".join(check(text, *overlays).errors)


def warnings_of(text, *overlays):
    a = check(text, *overlays)
    assert a.ok, a.errors
    return "\n".join(a.warnings)


BASE = """
qwl: "0.3"
name: t
circuits:
  c:
    qubits: 2
    parameters: [theta]
    ops:
      - ry(theta): 0
      - cx: [0, 1]
      - measure_all
observables:
  zz: {paulis: {ZZ: 1.0}}
  xx: {paulis: {XX: 1.0}}
tasks:
  s:
    sample: c
    bind: {theta: 0.1}
"""
CLOUD = "target: {backend: ibm_kingston}"
FAKE = "target: {simulator: FakeManilaV2}"


# ----------------------------------------------------------------- examples
@pytest.mark.parametrize("example,profiles", COMBOS, ids=[f"{e}+{'+'.join(p) or 'as-written'}" for e, p in COMBOS])
def test_example_validates_and_compiles(example, profiles, tmp_path):
    a = analyze(load(EX / example, profiles=[PROFILE(p) for p in profiles]))
    assert a.ok, a.errors
    files = write(a, tmp_path)
    for rel in files:
        if rel.endswith(".py"):
            py_compile.compile(str(tmp_path / rel), doraise=True)
        if rel.endswith((".sh", ".sbatch")):
            subprocess.run(["bash", "-n", str(tmp_path / rel)], check=True)
    assert "requirements.txt" in files and "plan.txt" in files


@pytest.mark.skipif(not have("qrmi", "qiskit_ibm_runtime"), reason="qrmi[ibm] not installed")
def test_the_qrmi_calls_in_generated_code_exist_in_the_installed_qrmi(tmp_path):
    """The Slurm path is written from QRMI's interface, so check that interface where QRMI is installed."""
    import ast
    import inspect

    import qrmi.primitives
    import qrmi.primitives.ibm

    text = BASE + "  e:\n    estimate: c\n    bind: {theta: 0.1}\n    observables: [zz]\n"
    a = check(text, "target: {backend: ibm_kingston, use_fractional_gates: true}\nruntime: {type: slurm}")
    assert a.ok and a.access == "qrmi" and a.packages["qrmi[ibm]"] == ">=0.27"
    from qwl.codegen import generate

    used = set()
    for node in ast.walk(ast.parse(generate(a))):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("qrmi"):
            used |= {(node.module, alias.name) for alias in node.names}
    assert used == {("qrmi.primitives", "QRMIService"), ("qrmi.primitives.ibm", "get_backend"),
                    ("qrmi.primitives.ibm", "ExecutorSampler"), ("qrmi.primitives.ibm", "ExecutorEstimator"),
                    ("qrmi.primitives.ibm", "ExecutorJob"), ("qrmi.primitives.ibm", "executor")}
    for module, name in used | {("qrmi.primitives.ibm", "Executor")}:
        exec(f"from {module} import {name}", {})                    # as the generated script imports it
    from qrmi.primitives.ibm import executor

    for decoder in ("ClientSideSamplerResultDecoder", "ClientSideEstimatorDecoder"):       # used when re-attaching
        assert hasattr(executor, decoder), decoder
    assert "use_fractional_gates" in inspect.signature(qrmi.primitives.ibm.get_backend).parameters
    for cls in ("ExecutorSampler", "ExecutorEstimator", "Executor"):
        assert "mode" in inspect.signature(getattr(qrmi.primitives.ibm, cls).__init__).parameters
    assert "post_processor" in inspect.signature(qrmi.primitives.ibm.ExecutorJob.__init__).parameters


@pytest.mark.skipif(not have("qrmi", "qiskit_ibm_runtime"), reason="qrmi[ibm] not installed")
def test_a_job_through_qrmi_is_left_running_and_found_again_by_its_id(tmp_path):
    """QRMI's own job class with a stand-in resource: the handle is rebuilt from an ID and does not stop its job."""
    import gc

    from qrmi import TaskStatus
    from qrmi.primitives.ibm import ExecutorJob

    stopped = []

    class Resource:                       # what a job handle asks of a QRMI resource
        def task_status(self, job_id):
            return TaskStatus.Queued

        def task_stop(self, job_id):
            stopped.append(job_id)

    before = ExecutorJob.__dict__.get("__del__")
    try:
        ExecutorJob(Resource(), "lost")
        gc.collect()
        assert stopped == ["lost"]        # as QRMI ships it: letting go of the handle stops a queued job

        a = check(BASE + "  e:\n    estimate: c\n    bind: {theta: 0.1}\n    observables: [zz]\n",
                  "target: {backend: ibm_kingston}\nruntime: {type: slurm}")
        write(a, tmp_path)
        text = (tmp_path / "workload.py").read_text()
        assert ("job = _attach('s', _loop, lambda job_id: _qrmi_job(job_id, 'sample')) or _keep(sampler.run(" in text
                and "lambda job_id: _qrmi_job(job_id, 'estimate')) or _keep(estimator.run(" in text
                and "result = _result('s', job)" in text)                 # so --detach need not wait for it
        mod = module(tmp_path / "workload.py", "generated_qrmi")
        mod._resource = lambda: Resource()
        job = mod._qrmi_job("d1abc", "sample")
        assert isinstance(job, ExecutorJob) and job.job_id() == "d1abc" and not mod._finished(job)
        kinds = {k: mod._qrmi_job("x", k)._post_processor for k in ("sample", "estimate", "execute")}
        assert kinds["sample"].__name__ == "ClientSideSamplerResultDecoder"
        assert kinds["estimate"].__name__ == "ClientSideEstimatorDecoder" and kinds["execute"] is None
        del job, kinds
        gc.collect()
        assert stopped == ["lost"]        # the generated script's jobs stay at IBM for --resume to collect
    finally:
        if before is not None:
            ExecutorJob.__del__ = before


@pytest.mark.skipif(not have("qrmi"), reason="qrmi[ibm] not installed")
@device
@sqd
def test_a_loop_through_qrmi_stops_at_each_job_and_goes_on_from_it(tmp_path, capsys, monkeypatch):
    """The closed loop built for Slurm and QRMI, with a simulated device where QRMI would be: every quantum job is
    submitted once, the run stops rather than wait, and each later call collects one job and submits the next."""
    import qiskit_ibm_runtime

    monkeypatch.setenv("QWL_QUIET", "1")
    monkeypatch.syspath_prepend(str(EX))
    a = analyze(load(EX / "10-diagonalization.qwl.yaml", profiles=[PROFILE("ibm-hpc-try")]))
    assert a.ok and a.access == "qrmi", a.errors
    write(a, tmp_path / "build")
    mod = module(tmp_path / "build" / "workload.py", "generated_qrmi_loop")
    mod.STATE_DIR = tmp_path / "state"
    service = _StandInService(mod, queued=[True, False] * 8)
    kept = []
    mod._backend = lambda: service.device
    mod.Sampler = qiskit_ibm_runtime.SamplerV2                      # runs on the simulated device, as a job would
    mod._keep = lambda job: kept.append(job) or job
    mod._qrmi_job = lambda job_id, kind: service.jobs[job_id]

    mod.main(["--detach"])
    waiting = json.loads(capsys.readouterr().out)["waiting"]
    assert waiting["task"] == "sample" and list(service.jobs) == [waiting["job_id"]] and len(kept) == 1
    assert waiting["job_status"].isupper() and "." not in waiting["job_status"]      # a word such as QUEUED
    for calls in range(1, 9):
        mod.main(["--resume", "--detach"])
        out = json.loads(capsys.readouterr().out)
        if "waiting" not in out:
            break
        assert len(service.jobs) == calls + 1                        # the last job collected, the next one submitted
    assert out["converged"] is True and out["subspace_dimension"] == 8
    assert abs(out["energy"] - EXACT_TFIM3) < 1e-9
    assert len(service.jobs) == out["iterations"] == len(kept)      # one job per iteration, none submitted twice
    events = [json.loads(line) for line in (tmp_path / "state" / "events.jsonl").read_text().splitlines()]
    assert [e["event"] for e in events].count("job_submitted") == out["iterations"]


def test_examples_cover_every_verb():
    seen = set()
    for path in EXAMPLES:
        seen |= {t["type"] for t in analyze(load(path)).tasks.values()}
    assert set(VERBS) - seen <= {"calibrate"}, set(VERBS) - seen


def test_the_first_example_needs_nothing_but_a_circuit_and_a_task():
    doc = yaml.safe_load((EX / "01-bell.qwl.yaml").read_text())
    assert set(doc) == {"qwl", "name", "target", "circuits", "tasks", "outputs"}
    assert doc["tasks"] == {"readout": {"sample": "bell", "shots": 1024}}
    a = analyze(load(EX / "01-bell.qwl.yaml"))
    assert a.packages.keys() == {"numpy", "qiskit", "qiskit-aer"}      # no IBM packages, no account


def test_moving_to_ibm_plus_hpc_is_only_a_profile(tmp_path):
    """The workload is untouched; the profile changes target, runtime, sizes and one task's resources."""
    local_doc = load(EX / "10-diagonalization.qwl.yaml")
    hpc_doc = load(EX / "10-diagonalization.qwl.yaml", profiles=[PROFILE("ibm-hpc")])
    changed = {k for k in set(local_doc) | set(hpc_doc) if local_doc.get(k) != hpc_doc.get(k)}
    assert changed == {"target", "runtime", "inputs", "tasks"}
    assert hpc_doc["tasks"]["refine"]["repeat"]["solve"]["resources"] == {"cpus": 48, "memory": "180G"}
    assert hpc_doc["tasks"]["refine"]["repeat"]["solve"]["compute"] == {"python": "lib.ising:merge_and_solve"}   # merged, not replaced
    a_local, a_hpc = analyze(local_doc), analyze(hpc_doc)
    assert (a_local.access, a_local.runtime) == ("ideal", "client")
    assert (a_hpc.access, a_hpc.runtime) == ("qrmi", "slurm")
    write(a_hpc, tmp_path)
    job = (tmp_path / "job.sbatch").read_text()
    assert "#SBATCH --qpu=ibm_kingston" in job and "#SBATCH --cpus-per-task=48" in job and "--mem=180G" in job
    script = (tmp_path / "workload.py").read_text()
    assert "from qrmi.primitives.ibm import ExecutorSampler as Sampler" in script
    assert "QRMIService().resource('ibm_kingston')" in script
    assert "BackendSamplerV2" not in script and "qiskit_ibm_runtime" not in script


def test_loose_coupling_gives_one_job_per_task(tmp_path):
    a = analyze(load(EX / "11-diagonalization-pipeline.qwl.yaml", profiles=[PROFILE("ibm-hpc-pipeline")]))
    write(a, tmp_path)
    submit = (tmp_path / "submit.sh").read_text()
    assert "--dependency=afterok:${jid__preflight}:${jid_sample} diagonalize.sbatch" in submit
    assert "jid__preflight=$(sbatch --parsable qwl-preflight.sbatch)" in submit           # every job waits for it
    assert "--dependency=afterok:${jid__preflight} sample.sbatch" in submit
    preflight = (tmp_path / "qwl-preflight.sbatch").read_text()
    assert "python workload.py --preflight" in preflight and "--qpu" not in preflight
    assert "module load python/3.12" in preflight and "source $HOME/.venvs/qwl/bin/activate" in preflight   # the jobs' environment
    assert "--qpu=ibm_kingston" in (tmp_path / "sample.sbatch").read_text()
    solver = (tmp_path / "diagonalize.sbatch").read_text()
    assert "--qpu" not in solver and "#SBATCH --nodes=4" in solver and "#SBATCH --ntasks=128" in solver
    assert "'srun --kill-on-bad-exit=1'" in (tmp_path / "workload.py").read_text()


def test_managed_workflow_artifacts(tmp_path):
    a = analyze(load(EX / "10-diagonalization.qwl.yaml", profiles=[PROFILE("ibm-managed")]))
    write(a, tmp_path)
    assert (tmp_path / "source" / "lib" / "ising.py").exists()
    entry = (tmp_path / "source" / "entrypoint.py").read_text()
    assert "qiskit_serverless.save_result" in entry and "get_runtime_service" in entry
    assert "client.compute_profile(cpu=24, memory=120)" in (tmp_path / "deploy.py").read_text()


# ------------------------------------------------------------------ loading
def test_profiles_merge_mappings_replace_the_rest_and_delete_with_null():
    base = {"a": {"x": 1, "y": 2}, "tasks": {"s": {"sample": "c", "shots": 1}, "t": {"sample": "c"}}, "l": [1, 2]}
    over = {"a": {"y": None, "z": 3}, "tasks": {"s": {"shots": 9}, "u": {"sample": "d"}}, "l": [3],
            "new": {"keep": 1, "drop": None}}
    out = merge(base, over)
    assert out["a"] == {"x": 1, "z": 3}
    assert out["tasks"] == {"s": {"sample": "c", "shots": 9}, "t": {"sample": "c"}, "u": {"sample": "d"}}
    assert out["l"] == [3] and out["new"] == {"keep": 1}
    assert base["a"] == {"x": 1, "y": 2}


def test_naming_a_backend_replaces_the_simulator_and_keeps_the_rest():
    base = {"target": {"simulator": "FakeManilaV2", "seed": 7, "mode": "batch"}}
    assert merge(base, {"target": {"backend": "ibm_kingston"}})["target"] == {
        "backend": "ibm_kingston", "seed": 7, "mode": "batch"}
    back = merge({"target": {"backend": "ibm_kingston", "mode": "batch"}}, {"target": {"simulator": "aer"}})
    assert back["target"] == {"simulator": "aer", "mode": "batch"}
    assert "name a simulator or a backend, not both" in errors(BASE + "target: {simulator: aer, backend: ibm_x}\n")


def test_set_overrides_and_rejects_unknown(tmp_path):
    p = tmp_path / "w.yaml"
    p.write_text(BASE + "inputs: {shots: 10}\n")
    assert load(p, sets=parse_sets(["shots=99"]))["inputs"]["shots"] == 99
    with pytest.raises(QwlError, match="no input 'nope'"):
        load(p, sets=parse_sets(["nope=1"]))
    with pytest.raises(QwlError, match="expected a number, got 'many'"):
        load(p, sets=parse_sets(["shots=many"]))
    p.write_text(BASE + "inputs: {tol: 1e-6, tag: run, n: {type: integer, default: 3}}\n")
    doc = load(p, sets=parse_sets(["tol=1e-9", "tag=007"]))
    assert doc["inputs"]["tol"] == 1e-9 and doc["inputs"]["tag"] == "007"      # 1e-6 is a number, not a string
    assert load(p)["inputs"]["tol"] == 1e-6
    assert "inputs.n: 'x' is not an integer" in "\n".join(analyze(load(p, sets=parse_sets(["n=x"]))).errors)


def test_inputs_written_as_expressions_are_numbers(tmp_path):
    p = tmp_path / "w.yaml"
    p.write_text(BASE + "inputs: {angle: pi/3, n: 2**3, tag: run, half: {type: number, default: pi/2},\n"
                        "         k: {type: integer, default: 4/2}, label: {type: text, default: pi/3}}\n")
    ins = analyze(load(p)).doc["inputs"]
    assert ins["angle"] == {"type": "number", "default": math.pi / 3}
    assert ins["n"] == {"type": "integer", "default": 8} and ins["k"] == {"type": "integer", "default": 2}
    assert ins["half"]["default"] == math.pi / 2
    assert ins["tag"]["default"] == "run" and ins["label"] == {"type": "text", "default": "pi/3"}   # text stays text
    p.write_text(BASE + "inputs: {bad: {type: number, default: pie}, safe: '__import__(\"os\")'}\n")
    a = analyze(load(p))
    assert "inputs.bad: 'pie' is not a number" in "\n".join(a.errors)
    assert a.doc["inputs"]["safe"]["type"] == "text"                                # never evaluated as code
    p.write_text(BASE + "inputs: {tol: 1e-6, angle: pi/3, tag: run}\n")
    sets = load(p, sets=parse_sets(["tol=pi/4", "angle=pi/6", "tag=pi/3"]))["inputs"]
    assert sets == {"tol": math.pi / 4, "angle": math.pi / 6, "tag": "pi/3"}
    with pytest.raises(QwlError, match="expected a number, got 'many'"):
        load(p, sets=parse_sets(["angle=many"]))


@ideal
def test_generated_script_takes_expressions_for_number_inputs(tmp_path):
    path = workload(tmp_path, BASE.replace("bind: {theta: 0.1}", 'bind: {theta: "${inputs.angle}"}')
                    + "inputs: {angle: pi - pi}\noutputs: {counts: '${tasks.s.counts}'}\n")
    script = build(path, tmp_path)
    execute(script, tmp_path, ["--set", "angle=pi"])
    assert set(outputs(tmp_path)["counts"]) == {"11"}                 # ry(pi) then cx: always 11
    shutil.rmtree(tmp_path / "state")
    execute(script, tmp_path)
    assert set(outputs(tmp_path)["counts"]) == {"00"}                 # the default, pi - pi, is 0
    proc = execute(script, tmp_path, ["--set", "angle=lots"], expect=2)
    assert "input angle: expected a number, got 'lots'" in proc.stderr and "Traceback" not in proc.stderr


def test_tasks_inside_a_repeat_are_ordered_by_reference_too():
    a = check(BASE, """
tasks:
  r:
    repeat:
      second: {compute: {python: 'm:f'}, args: {x: '${tasks.first.result}'}}
      first: {compute: {python: 'm:f'}}
    max_iterations: 2
""")
    assert a.ok and [t["name"] for t in a.tasks["r"]["tasks"]] == ["first", "second"]
    e = errors(BASE, """
tasks:
  r:
    repeat:
      a: {compute: {python: 'm:f'}, args: {x: '${tasks.b.result}'}}
      b: {compute: {python: 'm:f'}, args: {x: '${tasks.a.result}'}}
    max_iterations: 2
""")
    assert "dependency cycle" in e and "carried in the repeat's 'state'" in e


def test_three_targets_from_one_document(tmp_path):
    a = check(BASE)
    assert a.ok and a.access == "ideal" and a.local and "qiskit-ibm-runtime" not in a.packages
    p = tmp_path / "w.yaml"
    p.write_text(BASE + "target: {seed: 3}\n")
    a = analyze(load(p, simulator="FakeManilaV2"))
    assert a.ok and a.access == "device" and a.local and "qiskit-ibm-runtime" in a.packages
    assert analyze(load(p, simulator="aer")).access == "device"
    a = analyze(load(p, backend="ibm_kingston"))
    assert a.ok and a.access == "cloud" and not a.local and a.surface["target"] == {"backend": "ibm_kingston", "seed": 3}
    with pytest.raises(QwlError, match="not both"):
        load(p, backend="ibm_kingston", simulator="ideal")


def test_duplicate_keys_are_an_error(tmp_path):
    """PyYAML keeps the last of two equal keys without a word; a doubled gate or task field must not vanish."""
    p = tmp_path / "w.yaml"
    p.write_text(BASE.replace("    bind: {theta: 0.1}\n", "    bind: {theta: 0.1}\n    shots: 10\n    shots: 99\n"))
    with pytest.raises(QwlError, match="duplicate key 'shots'"):
        load(p)
    p.write_text(BASE.replace("- measure_all", "- measure: {0: 0, 0: 1}"))
    with pytest.raises(QwlError, match="duplicate key 0"):
        load(p)
    p.write_text(BASE + "  s:\n    sample: c\n")
    with pytest.raises(QwlError, match="duplicate key 's'"):
        load(p)


def test_json_documents_are_accepted(tmp_path):
    p = tmp_path / "w.json"
    p.write_text(json.dumps(yaml.safe_load(BASE)))
    assert analyze(load(p)).ok


def test_other_language_versions_are_rejected():
    assert "this compiler reads QWL 0.3, not '0.2'" in errors(BASE.replace('"0.3"', '"0.2"'))


def test_unquoted_reference_in_flow_collection_gets_a_hint(tmp_path):
    p = tmp_path / "w.yaml"
    p.write_text(BASE.replace("bind: {theta: 0.1}", "bind: {theta: ${inputs.x}}"))
    with pytest.raises(QwlError, match="must be quoted"):
        load(p)


# --------------------------------------------------------------- references
def test_reference_lowering():
    assert refs.emit("${inputs.n}") == "INPUTS['n']"
    assert refs.emit("${tasks.s.counts}") == "S['s']['counts']"
    assert refs.emit("${tasks.e.values.zz}") == "_get(S['e']['values'], 'zz')"
    assert refs.emit("a/${inputs.n}/b") == "'a/' + str(INPUTS['n']) + '/b'"
    assert refs.emit({"k": ["${circuits.c.isa}", 1]}) == "{'k': [_isa('c'), 1]}"
    assert refs.emit("${task.dir}/bits.npy") == "str(_dir) + '/bits.npy'"
    assert refs.emit("${loop.state.angle}") == "_loop['state']['angle']"


@pytest.mark.parametrize("bad", ["${tasks.s.result.get()}", "${nothing.x}", "${tasks.s.result[a]}", "${inputs}",
                                 "${params.n}"])
def test_reference_rejects_anything_but_selection(bad):
    with pytest.raises(refs.RefError):
        refs.emit(bad)


def test_gate_expressions_are_sandboxed():
    assert refs.compile_param_expr("2*theta + pi/4", {"theta"}, {}) == "2 * P['theta'] + np.pi / 4"
    assert refs.compile_param_expr("g[1]", set(), {"g": 2}) == "P['g'][1]"
    for bad in ["__import__('os')", "theta.real", "undeclared", "g", "g[5]", "'text'"]:
        with pytest.raises(refs.RefError):
            refs.compile_param_expr(bad, {"theta"}, {"g": 2})


# --------------------------------------------------------------- validation
def test_base_document_is_valid():
    a = check(BASE)
    assert a.ok and not a.warnings


def test_schema_is_a_valid_json_schema_and_matches_the_shipped_copy():
    import jsonschema

    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    shipped = json.loads((ROOT / "schema" / "qwl-0.3.schema.json").read_text())
    assert shipped == json.loads(json.dumps(SCHEMA))


def test_unknown_keys_get_suggestions():
    assert "unknown key 'shotz' (did you mean 'shots'?)" in errors(BASE, "tasks: {s: {shotz: 3}}")
    assert "unknown key 'taskz' (did you mean 'tasks'?)" in errors(BASE + "taskz: {}\n")
    assert check(BASE + "x-notes: anything\n").ok                          # x- keys are free for users


def test_a_task_has_exactly_one_verb():
    e = errors(BASE, "tasks: {s: {estimate: c}}")
    assert "a task has exactly one verb" in e and "found ['sample', 'estimate']" in e and e.count("\n") == 0
    assert "found none" in errors(BASE, "tasks: {q: {shots: 3}}")
    assert "'loop' is a reference root and cannot name a task" in errors(BASE, "tasks: {loop: {sample: c, bind: {theta: 1}}}")


def test_option_names_are_checked_against_the_primitive():
    e = errors(BASE, FAKE, "tasks: {s: {options: {twirlingg: {}}}}")
    assert "not an option of the sampler primitive" in e and "did you mean 'twirling'" in e
    assert check(BASE, FAKE, "tasks: {s: {options: {twirling: {enable_gates: true}}}}").ok


def test_options_are_type_checked_by_the_installed_client():
    if not have("qiskit_ibm_runtime"):
        pytest.skip("qiskit-ibm-runtime not installed")
    e = errors(BASE, FAKE, "tasks: {s: {options: {default_shots: many}}}")
    assert "rejected by the installed qiskit-ibm-runtime" in e and "default_shots" in e
    assert check(BASE, FAKE, "tasks: {s: {options: {default_shots: 128}}}").ok


def test_misshapen_executor_options_are_reported_not_raised():
    x = "tasks: {x: {execute: c, shots: 10, bind: {theta: 1}, options: %s}}"
    assert "expected a mapping of options" in errors(BASE, FAKE, x % "{environment: 5}")
    assert "is not of type 'object'" in errors(BASE, FAKE, x % "5")
    assert "max_execution_time must be within 1..10800" in errors(BASE, FAKE, x % "{environment: {max_execution_time: 20000}}")


def test_the_ideal_simulator_says_what_it_does_not_apply():
    w = warnings_of(BASE, "tasks: {s: {options: {default_shots: 10}}}")
    assert "'options' and 'precision' are not applied" in w
    assert not check(BASE, FAKE, "tasks: {s: {options: {default_shots: 10}}}").warnings
    assert "the ideal simulator does not model" in errors(BASE, "tasks: {x: {execute: c, shots: 10, bind: {theta: 1}}}")
    dyn = ("circuits: {d: {qubits: 2, clbits: 1, ops: [{h: 0}, {measure: {0: 0}}, {if: 'c[0] == 1', then: [{x: 1}]}]}}\n"
           "tasks: {e: {estimate: d, observables: zz}}")
    assert "cannot branch on measurements there" in errors(BASE, dyn)
    assert check(BASE, FAKE, dyn).ok


def test_circuit_checks():
    assert "unknown gate" in errors(BASE.replace("- cx: [0, 1]", "- cxx: [0, 1]"))
    assert "unknown name 'phi' (declare it under the circuit's 'parameters')" in errors(BASE.replace("ry(theta)", "ry(phi)"))
    assert "out of range" in errors(BASE.replace("- cx: [0, 1]", "- cx: [0, 5]"))


def test_sweeps_are_written_as_lists_or_ranges():
    from qwl.codegen import generate

    def bound(bind, extra=""):
        a = check(BASE, f"tasks: {{s: {{bind: {bind}}}}}{extra}")
        assert a.ok, a.errors
        return next(line.strip() for line in generate(a).splitlines() if "_bind(_isa('c')" in line)

    assert "{'theta': _span(0, np.pi, points=5)}" in bound("{theta: {from: 0, to: pi, points: 5}}")
    assert "{'theta': _span(0, 1, step=0.25)}" in bound("{theta: {from: 0, to: 1, step: 0.25}}")
    assert "_span(0.001, 1, points=4, log=True)" in bound("{theta: {from: 0.001, to: 1, points: 4, spacing: log}}")
    assert "{'theta': [0, np.pi / 2, 2 * np.pi]}" in bound("{theta: [0, pi/2, 2*pi]}")
    assert "{'theta': INPUTS['a'] * np.pi}" in bound("{theta: '${inputs.a} * pi'}", "\ninputs: {a: 0.5}")
    for bad, message in (("{linspace: [0, 1, 5]}", "a range is written {from, to, points} or {from, to, step}"),
                         ("{from: 0, to: 1}", "a range is written"),
                         ("{from: 0, to: 1, points: 3, step: 1}", "a range is written"),
                         ("{from: 1, to: 9, step: 2, spacing: log}", "log spacing is given by 'points'"),
                         ("'tau/2'", "unknown name 'tau'"),
                         ("'__import__(1)'", "not allowed in an expression")):
        assert message in errors(BASE, f"tasks: {{s: {{bind: {{theta: {bad}}}}}}}"), bad


def test_several_swept_parameters_advance_together_or_form_a_grid():
    two = """
circuits:
  c2:
    qubits: 1
    parameters: [a, b, {vector: v, length: 2}]
    ops:
      - rx(a): 0
      - rz(b): 0
      - rx(v[0] + v[1]): 0
      - measure_all
tasks:
  g: {sample: c2, bind: {a: [0, 1, 2], b: {from: 0, to: 1, points: %d}, v: [0.1, 0.2]}%s}
"""
    assert check(BASE, two % (3, "")).ok                                         # same length: point by point
    e = errors(BASE, two % (2, ""))
    assert "advance together and need the same number of points (a: 3, b: 2)" in e and "sweep: grid" in e
    a = check(BASE, two % (2, ", sweep: grid"), "outputs: {x: '${tasks.g.counts[2][1]}'}")
    assert a.ok, a.errors
    from qwl.codegen import generate

    assert "grid=True" in generate(a)
    assert "applies to parameter values written under 'bind'" in errors(BASE, "tasks: {s: {bind: '${inputs.t}', sweep: grid}}\ninputs: {t: [[1]]}")


def test_hand_written_boxes_belong_to_execute():
    boxed = "circuits: {b: {qubits: 2, ops: [{h: 0}, {box: [{cx: [0, 1]}], annotations: [twirl]}, measure_all]}}\n"
    assert "only 'execute' and 'learn_noise' run" in errors(BASE, boxed + "tasks: {q: {sample: b}}")
    assert check(BASE, FAKE, boxed + "tasks: {q: {execute: b, shots: 8, randomizations: 2}}").ok
    assert check(BASE, "circuits: {c: {boxing: {enable_gates: true}}}").ok      # boxing leaves the circuit samplable


def test_bind_must_cover_declared_parameters():
    assert "has parameters ['theta']; add 'bind'" in errors(BASE, "tasks: {s: {bind: null}}")
    assert "has no parameter 'phi'" in errors(BASE, "tasks: {s: {bind: {theta: 1, phi: 2}}}")


def test_result_shapes_are_checked_where_they_are_used():
    est = "tasks: {e: {estimate: c, observables: [zz, xx], bind: {theta: [0.1, 0.2]}}}\n"
    assert check(BASE, est + "outputs: {a: '${tasks.e.values.zz}', b: '${tasks.e.values.zz[0]}'}").ok
    assert "has no observable 'yy'" in errors(BASE, est + "outputs: {a: '${tasks.e.values.yy}'}")
    assert "keyed by observable name" in errors(BASE, est + "outputs: {a: '${tasks.e.values[0]}'}")
    assert "drop the [0]" in errors(BASE + "outputs: {a: '${tasks.s.counts[0]}'}\n")
    assert check(BASE, "tasks: {s: {bind: {theta: [0.1, 0.2]}}}\noutputs: {a: '${tasks.s.counts[1]}'}").ok
    listed = "tasks: {s: {sample: [{circuit: c, bind: {theta: 1}}], bind: null}}\n"
    assert check(BASE, listed + "outputs: {a: '${tasks.s.counts[0]}'}").ok
    assert "samples a list" in errors(BASE, listed + "outputs: {a: '${tasks.s.registers.meas}'}")
    assert "a 'sample' task publishes" in errors(BASE + "outputs: {a: '${tasks.s.values}'}\n")


def test_an_index_past_the_end_of_a_sweep_is_refused_before_the_run():
    """counts[20] on a 5-point sweep was valid, and failed with an IndexError once the run had ended: on a QPU,
    after its time was spent. The sweep's length is known from the document and the run's inputs."""
    two = "tasks: {s: {bind: {theta: [0.1, 0.2]}}}\n"
    past = errors(BASE, two + "outputs: {a: '${tasks.s.counts[2]}'}")
    assert "task 's' has 2 sweep point(s) with the inputs this run has, so the index runs from -2 to 1" in past
    assert "runs from -2 to 1" in errors(BASE, two + "outputs: {a: '${tasks.s.counts[-3]}'}")
    assert check(BASE, two + "outputs: {a: '${tasks.s.counts[-2]}', b: '${tasks.s.samples[1]}'}").ok
    assert "runs from -2 to 1" in errors(BASE, two + "outputs: {a: '${tasks.s.registers.meas[2]}'}")
    est = "tasks: {e: {estimate: c, observables: [zz], bind: {theta: [0.1, 0.2]}}}\n"
    assert "runs from -2 to 1" in errors(BASE, est + "outputs: {a: '${tasks.e.values.zz[2]}'}")
    assert check(BASE, est + "outputs: {a: '${tasks.e.std_errors.zz[1]}'}").ok

    # the length comes from an input: the run's value of it decides, as in examples/02-sweep.qwl.yaml
    swept = "inputs: {n: 5}\ntasks: {s: {bind: {theta: {from: 0, to: pi, points: '${inputs.n}'}}}}\n"
    assert "has 5 sweep point(s)" in errors(BASE, swept + "outputs: {a: '${tasks.s.counts[20]}'}")
    assert check(BASE, swept, "inputs: {n: 30}\noutputs: {a: '${tasks.s.counts[20]}'}").ok
    assert check(BASE, swept + "outputs: {a: '${tasks.s.counts[-1]}'}").ok

    grid = """
circuits:
  c2:
    qubits: 1
    parameters: [a, b]
    ops: [{rx(a): 0}, {rz(b): 0}, measure_all]
tasks:
  g: {sample: c2, bind: {a: [0, 1, 2], b: {from: 0, to: 1, points: 2}}, sweep: grid}
"""
    assert check(BASE, grid, "outputs: {x: '${tasks.g.counts[2][1]}'}").ok
    assert "2 sweep point(s) along swept level 2" in errors(BASE, grid, "outputs: {x: '${tasks.g.counts[2][2]}'}")
    assert "3 sweep point(s) along swept level 1" in errors(BASE, grid, "outputs: {x: '${tasks.g.counts[3][0]}'}")

    # a sweep only the run knows is left to the run
    assert check(BASE, "inputs: {t: [0.1]}\ntasks: {s: {bind: '${inputs.t}'}}\noutputs: {a: '${tasks.s.counts[9]}'}").ok


def test_sample_needs_measurements_and_estimate_matching_width():
    assert "has no measurements" in errors(BASE, "circuits: {n: {qubits: 1, ops: [{h: 0}]}}\ntasks: {q: {sample: n}}")
    assert "acts on 2 qubits but circuit 'n' has 3" in errors(
        BASE, "circuits: {n: {qubits: 3, ops: [{h: 0}]}}\ntasks: {q: {estimate: n, observables: zz}}")


def test_reference_targets_and_cycles():
    e = errors(BASE, """
tasks:
  p: {compute: {python: 'm:f'}, args: {x: '${tasks.q.result}', z: '${loop.index}', d: '${task.dir}', u: '${tasks.zzz.result}'}}
  q: {compute: {python: 'm:f'}, args: {x: '${tasks.p.result}'}}
""")
    assert "only valid inside a 'repeat' task" in e and "only a 'launch' task has a task directory" in e
    assert "no task 'zzz'" in e and "dependency cycle" in e


def test_execution_order_follows_references_not_position():
    doc = yaml.safe_load(BASE)
    doc["tasks"] = {"late": {"compute": {"python": "m:f"}, "args": {"x": "${tasks.s.counts}"}}, **doc["tasks"]}
    a = analyze(doc)
    assert a.ok and a.order == ["s", "late"]
    assert check(BASE, "tasks: {first: {compute: {python: 'm:f'}}, s: {needs: [first]}}").order == ["first", "s"]


def test_repeat_rules():
    loop = """
tasks:
  r:
    repeat:
      a: {compute: {python: 'm:f'}, args: {x: '${loop.state.v}'}}
    max_iterations: 3
    state: {v: 1}
"""
    assert check(BASE, loop, "tasks: {r: {update: {v: '${tasks.a.result}'}, until: '${tasks.a.result.done}'}}").ok
    assert check(BASE, loop, "tasks: {r: {until: {value: '${tasks.a.result}', at_most: 0.5}}}").ok
    assert check(BASE, loop, "tasks: {r: {until: {change_in: '${tasks.a.result}', below: 1.0e-6}}}").ok
    assert "give a reference that is true when the loop should stop" in errors(
        BASE, loop, "tasks: {r: {until: {value: '${tasks.a.result}', below: 1, above: 2}}}")
    assert "state" in errors(BASE, loop, "tasks: {r: {update: {w: 1}}}")
    assert "state" in errors(BASE, loop, "tasks: {r: {repeat: {a: {args: {y: '${loop.state.nope}'}}}}}")
    assert "max_iterations" in errors(BASE, loop, "tasks: {r: {max_iterations: null}}")
    nested = """
tasks:
  outer:
    repeat:
      inner:
        repeat:
          a: {compute: {python: 'm:f'}, args: {x: '${loop.index}'}}
        max_iterations: 2
        until: {change_in: '${tasks.a.result}', below: 0.1}
      b: {compute: {python: 'm:f'}, args: {x: '${tasks.inner.iterations}', i: '${loop.index}'}}
    max_iterations: 3
outputs: {x: '${tasks.a.result}', n: '${tasks.outer.iterations}', c: '${tasks.inner.converged}'}
"""
    a = check(BASE, nested)
    assert a.ok and a.order == ["s", "outer"] and a.descendants("outer") == ["inner", "a", "b"]


def test_placement_rules():
    loop = "tasks: {l: {repeat: {inner: {compute: {python: 'm:f'}}}, max_iterations: 2}}"
    hpc = "target: {backend: ibm_kingston}\nruntime: {type: slurm, coupling: %s}"
    assert "use runtime.coupling: tight" in errors(BASE, loop, hpc % "loose")
    assert check(BASE, loop, hpc % "tight").ok
    assert "set target.mode: session" in errors(BASE, CLOUD, "tasks: {cal: {calibrate: target}}")
    assert check(BASE, "target: {backend: ibm_kingston, mode: session}", "tasks: {cal: {calibrate: target}}").ok
    assert "at most 24 hours" in errors(
        BASE, "tasks: {big: {compute: {python: 'm:f'}, resources: {walltime: 2d}}}\nruntime: {type: managed_workflow}")
    assert "dry runs are not available through QRMI" in errors(BASE, hpc % "tight", "target: {dry_run: true}")
    w = warnings_of(BASE, "target: {backend: ibm_kingston, mode: session}\nruntime: {type: slurm, qpu_access: qrmi}")
    assert "the workload's mode is not applied" in w


def test_dry_run_rules_from_the_ibm_documentation():
    assert "job and batch modes only" in errors(BASE, "target: {backend: ibm_kingston, mode: session, dry_run: true}")
    assert check(BASE, "target: {backend: ibm_kingston, mode: batch, dry_run: true}").ok
    assert "nothing to price on the ideal simulator" in errors(BASE, "target: {dry_run: true}")
    assert "every quantum task will run as a dry run" in warnings_of(BASE, "target: {backend: mock_kingston}")


def test_fractional_gates_with_gate_twirling_warns(tmp_path):
    over = "target: {backend: ibm_kingston, use_fractional_gates: true}\n"
    assert "local_pauli" in warnings_of(BASE, over + "tasks: {s: {options: {twirling: {enable_gates: true}}}}")
    a = check(BASE, over)
    write(a, tmp_path)
    script = (tmp_path / "workload.py").read_text()
    assert "use_fractional_gates=True" in script
    assert "pubs = [convert_to_rzz_valid_pub(sampler, pub) for pub in pubs]" in script


def test_batch_mode_groups_independent_tasks_into_layers():
    a = check(BASE, "target: {backend: ibm_kingston, mode: batch}", """
tasks:
  s2: {sample: c, bind: {theta: 0.2}}
  p: {compute: {python: 'm:f'}, args: {a: '${tasks.s.counts}', b: '${tasks.s2.counts}'}}
""")
    assert a.ok and a.layers == [["s", "s2"], ["p"]]


def test_noise_learning_rules():
    learn = "tasks: {n: {learn_noise: c}}"
    assert "add 'boxing'" in errors(BASE, FAKE, learn)
    boxed = "circuits: {c: {boxing: {inject_noise_targets: gates}}}"
    assert check(BASE, FAKE, learn, boxed).ok
    assert "does not run on a simulator; use implementation: client" in errors(
        BASE, FAKE, learn, boxed, "tasks: {n: {implementation: server}}")
    assert "use a fake backend" in errors(BASE, "target: {simulator: aer}", learn, boxed)
    assert "needs gate durations" in errors(
        BASE, "target: {simulator: aer}", "tasks: {s: {options: {dynamical_decoupling: {enable: true}}}}")


def test_invoke_services():
    fn = "tasks: {f: {invoke: %s, args: {}%s}}"
    assert check(BASE, CLOUD, fn % ("ibm/some-function", "")).ok
    assert "add service: managed_workflow" in errors(BASE, CLOUD, fn % ("my-workflow", ""))
    assert check(BASE, CLOUD, fn % ("my-workflow", ", service: managed_workflow")).ok
    assert "calls IBM Quantum Platform even though the target is a local simulator" in warnings_of(
        BASE, fn % ("ibm/some-function", ""))


def test_secrets_cannot_be_written_in_a_workload():
    assert "unknown key 'token'" in errors(BASE, "target: {backend: ibm_kingston, account: {token: abc}}")
    a = check(BASE, "target: {backend: ibm_kingston, account: {token_env: QISKIT_IBM_TOKEN, instance: my-crn}}")
    assert a.ok
    from qwl.codegen import generate

    script = generate(a)
    assert "token=os.environ['QISKIT_IBM_TOKEN']" in script and "instance='my-crn'" in script


def test_code_is_named_under_its_language():
    """Wherever a workload names code or packages of a particular language, the language is written down."""
    e = errors(BASE, "tasks: {p: {compute: 'm:f'}}")
    assert "compute: {python: module:function}" in e and "use 'launch'" in e
    assert check(BASE, "tasks: {p: {compute: {python: 'm:f'}}}").ok
    assert "unknown key 'numpy'" in errors(BASE + "requires: {numpy: '>=2'}\n")
    a = check(BASE + "requires: {python: {mypkg: '>=2'}}\n")
    assert a.ok and a.packages["mypkg"] == ">=2"
    inst = "circuits: {c: {parameters: null, ops: [{instruction: {%s: 'qiskit.circuit.library:XGate', qubits: [0]}}, measure_all]}}\ntasks: {s: {bind: null}}"
    assert check(BASE, inst % "python").ok
    assert "instruction takes {python: 'module:Class'" in errors(BASE, inst % "class")
    assert "unknown key(s) ['arg']" in errors(BASE, (inst % "python").replace("qubits: [0]", "qubits: [0], arg: {a: 1}"))
    assert check(BASE, (inst % "python").replace("qubits: [0]", "qubits: [0], args: {label: a}, clbits: null")).ok


def test_declared_requirements_reach_requirements_txt(tmp_path):
    a = analyze(load(EX / "10-diagonalization.qwl.yaml"))
    write(a, tmp_path)
    assert "qiskit-addon-sqd>=0.12" in (tmp_path / "requirements.txt").read_text().split()


def test_option_snapshot_matches_installed_runtime():
    if not have("qiskit_ibm_runtime"):
        pytest.skip("qiskit-ibm-runtime not installed")
    import qiskit_ibm_runtime

    snap = json.loads((ROOT / "src" / "qwl" / "data" / "options.json").read_text())
    if snap["qiskit_ibm_runtime"] != qiskit_ibm_runtime.__version__:
        pytest.skip("snapshot is for another qiskit-ibm-runtime version")
    from qiskit_ibm_runtime.options_models import EstimatorOptions

    assert set(snap["models"]["estimator"]) == set(EstimatorOptions.model_fields)
    # the whole snapshot, with each option's type, limits and default, is what the tool would write today
    import importlib.util

    spec = importlib.util.spec_from_file_location("snapshot_options", ROOT / "tools" / "snapshot_options.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    assert tool.build() == snap


def test_option_snapshot_describes_every_option():
    """Each option is a group of options or says what kind of value it takes; the bench builds its editors from this."""
    snap = json.loads((ROOT / "src" / "qwl" / "data" / "options.json").read_text())
    kinds = {"boolean", "integer", "number", "text", "choice", "list", "mapping", "object"}

    def walk(node, path):
        for key, spec in node.items():
            if "fields" in spec:
                walk(spec["fields"], f"{path}.{key}")
                continue
            assert spec.get("type") in kinds, f"{path}.{key}"
            assert (spec["type"] == "choice") == ("choices" in spec), f"{path}.{key}"
            if spec["type"] == "list":
                assert spec["items"]["type"] in kinds - {"list", "object"}, f"{path}.{key}"

    for model, tree in snap["models"].items():
        walk(tree, model)
    zne = snap["models"]["estimator"]["resilience"]["fields"]["zne"]["fields"]
    assert zne["noise_factors"] == {"type": "list", "items": {"type": "number", "min": 1}, "min_items": 2,
                                    "or": ["auto"], "default": "auto"}
    assert zne["extrapolator"]["or_one"] and "linear" in zne["extrapolator"]["items"]["choices"]


def test_defaults_that_no_task_uses_are_noted():
    doc = yaml.safe_load(BASE)
    doc["defaults"] = {"sample": {"shots": 100, "precision": 0.1}, "estimate": {"shots": 100, "precision": 0.1}}
    a = analyze(doc)
    assert a.ok
    notes = [w for w in a.warnings if w.startswith("defaults.")]
    assert notes == ["defaults.sample.precision: not used; a 'sample' task takes shots and options from 'defaults'",
                     "defaults.estimate.shots: not used; an 'estimate' task takes precision and options from 'defaults'"]


EST = "tasks: {e: {estimate: c, observables: [zz], bind: {theta: 0.1}, precision: %s}}"


def test_counts_and_precision_have_limits():
    assert "tasks.s.shots: 0 is not a whole number of at least 1" in errors(BASE, "tasks: {s: {shots: 0}}")
    assert "tasks.e.precision: -0.1 is not a number above 0" in errors(BASE, EST % -0.1)
    assert check(BASE, EST % 5).ok            # the Estimator has no upper limit, and neither has QWL
    assert "tasks.e.precision: 0 is not" in errors(BASE, EST % 0)
    assert "defaults.sample.shots: -1 is not" in errors(BASE, "defaults: {sample: {shots: -1}}")
    assert check(BASE, "tasks: {s: {shots: 1}}", EST % 1).ok
    loop = "tasks: {r: {repeat: {inner: {compute: {python: 'm:f'}}}, max_iterations: %s}}"
    assert "tasks.r.max_iterations: 0 is not a whole number of at least 1" in errors(BASE, loop % 0)
    assert check(BASE, loop % 3).ok


def test_a_circuit_has_at_least_one_qubit():
    assert "circuits.c.qubits: 0 is not a whole number of at least 1" in errors(BASE, "circuits: {c: {qubits: 0}}")
    assert "circuits.c.clbits: -1 is not a whole number of at least 1" in errors(BASE, "circuits: {c: {clbits: -1}}")
    assert "circuits.c.qubits: input 'n' is 0, and qubits takes a whole number of at least 1" in \
        errors(BASE, "inputs: {n: 0}", "circuits: {c: {qubits: '${inputs.n}'}}")
    assert check(BASE, "inputs: {n: 2}", "circuits: {c: {qubits: '${inputs.n}'}}").ok
    assert check(BASE, "circuits: {c: {qubits: {a: 1, b: 1}}}").ok


def test_every_parameter_of_a_circuit_is_used_by_a_gate():
    idle = "circuits: {c: {parameters: [theta, extra], ops: [{'rz(theta)': 0}]}}"
    assert "circuits.c.parameters: no gate uses 'extra'; remove it, since a run cannot give it a value" in errors(BASE, idle)
    vec = "circuits: {c: {parameters: [{vector: v, length: 3}], ops: [{'rz(v[1])': 0}]}}"
    assert ("circuits.c.parameters: no gate uses v[0], v[2]; a run gives a value to each element of 'v', "
            "so every one has to be used") in errors(BASE, vec)
    used = ("circuits: {c: {clbits: 1, parameters: [theta, {vector: v, length: 2}], "
            "ops: [{'rz(theta + v[0])': 0}, {if: 'c[0] == 1', then: [{'rx(v[1])': 0}]}]}}")
    assert "no gate uses" not in errors(BASE, used)


def test_a_parameter_is_not_named_with_a_word_of_python():
    named = BASE.replace("theta", "%s")
    for word in ("lambda", "in", "not"):
        assert (f"circuits.c.parameters: '{word}' is a word of Python, so an angle cannot use it; "
                f"choose another name, such as '{word}_'") in errors(named % (word, word, word))
    assert check(named % ("lambda_", "lambda_", "lambda_")).ok
    assert check(named % ("match", "match", "match")).ok       # not a reserved word


def test_the_inputs_a_gate_uses_exist_and_are_numbers():
    gate = "circuits: {c: {ops: [{'ry(theta)': 0}, {'rz(${inputs.%s})': 0}, measure_all]}}"
    assert "circuits.c.ops: ${inputs.nope} - no input 'nope'" in errors(BASE, gate % "nope")
    assert "circuits.c.ops[1]: input 'word' is 'abc', and an angle takes a number" in errors(BASE, "inputs: {word: abc}", gate % "word")
    assert check(BASE, "inputs: {angle: pi/3}", gate % "angle").ok
    loop = "circuits: {c: {ops: [{for: '${inputs.%s}', do: [{'ry(theta)': 0}]}, measure_all]}}"
    assert "circuits.c.ops[0]: input 'half' is 0.5, and 'for' takes a whole number of rounds" in errors(BASE, "inputs: {half: 0.5}", loop % "half")
    assert "circuits.c.ops: ${inputs.nope} - no input 'nope'" in errors(BASE, loop % "nope")
    assert check(BASE, "inputs: {rounds: 3}", loop % "rounds").ok


def test_an_input_has_to_suit_the_place_that_uses_it():
    use = ("tasks: {s: {shots: '${inputs.n}'}}", EST % "'${inputs.p}'")
    assert check(BASE, "inputs: {n: '2**10', p: 0.02}", *use).ok
    assert "tasks.s.shots: input 'n' is 0, and shots takes a whole number of at least 1" in \
        errors(BASE, "inputs: {n: 0, p: 0.02}", *use)
    assert "tasks.s.shots: input 'n' is 'many'" in errors(BASE, "inputs: {n: many, p: 0.02}", *use)
    assert "tasks.s.shots: input 'n' is 2.5" in errors(BASE, "inputs: {n: 10/4, p: 0.02}", *use)
    assert "tasks.e.precision: input 'p' is 0, and precision takes a number above 0" in \
        errors(BASE, "inputs: {n: 100, p: 0}", *use)
    assert "defaults.sample.shots: input 'n' is 0" in \
        errors(BASE, "inputs: {n: 0}", "defaults: {sample: {shots: '${inputs.n}'}}")
    # an input that sweeps a parameter is still a list
    assert check(BASE, "inputs: {angles: [0, 1]}", "tasks: {s: {bind: {theta: '${inputs.angles}'}}}").ok


def test_set_is_checked_against_the_place_that_uses_the_input(tmp_path):
    f = tmp_path / "w.qwl.yaml"
    f.write_text(BASE + "inputs: {n: 100}\n")
    doc = yaml.safe_load(f.read_text())
    doc["tasks"]["s"]["shots"] = "${inputs.n}"
    f.write_text(yaml.safe_dump(doc, sort_keys=False))
    assert analyze(load(f, sets=parse_sets(["n=200"]))).ok
    assert "input 'n' is 0" in "\n".join(analyze(load(f, sets=parse_sets(["n=0"]))).errors)


def test_the_starting_values_of_minimize_are_numbers_or_expressions():
    vqe = "tasks: {m: {minimize: zz, circuit: c, initial: %s}}"
    assert check(BASE, vqe % "[pi/2]").ok and check(BASE, vqe % "[0.1]").ok
    assert check(BASE, vqe % "{random: {low: -pi, high: pi}}").ok
    assert "tasks.m.initial[0]:" in errors(BASE, vqe % "['some text']")
    assert "tasks.m.initial.random.low:" in errors(BASE, vqe % "{random: {low: 'some text'}}")


def test_parameter_values_have_to_work_out_to_numbers():
    bind = "tasks: {s: {bind: {theta: %s}}}"
    assert check(BASE, bind % "pi/2").ok and check(BASE, bind % "[0, pi/4]").ok
    assert check(BASE, "inputs: {a: pi/3}", bind % "'2*${inputs.a}'").ok
    assert check(BASE, "inputs: {a: [0, 1]}", bind % "'${inputs.a}'").ok
    assert "tasks.s.bind.theta: '1/0' does not work out to a number" in errors(BASE, bind % "1/0")
    assert "tasks.s.bind.theta: input 'a' is 'some text', not a number" in \
        errors(BASE, "inputs: {a: some text}", bind % "'${inputs.a}'")
    assert "input 'a' is 'some text', not a number" in errors(BASE, "inputs: {a: some text}", bind % "'2*${inputs.a}'")
    assert "tasks.s.bind.theta: the list is empty" in errors(BASE, bind % "[]")
    assert "tasks.s.bind.theta: input 'a': the list is empty" in errors(BASE, "inputs: {a: []}", bind % "'${inputs.a}'")
    assert "tasks.s.bind.theta[1]: '1/0' does not work out" in errors(BASE, bind % "[0, 1/0]")
    # a value that a task works out is only known when the workload runs
    assert "does not work out" not in errors(BASE, bind % "'${tasks.other.result}'")


def test_a_range_has_at_least_one_point():
    bind = "tasks: {s: {bind: {theta: %s}}}"
    for good in ("{from: 0, to: pi, points: 1}", "{from: 0, to: 1, step: 0.25}", "{from: 1, to: 0, step: -0.25}",
                 "{from: 0, to: 0, step: 0.1}"):
        assert check(BASE, bind % good).ok, good
    assert "tasks.s.bind.theta.points: 0 is not a whole number of at least 1" in errors(BASE, bind % "{from: 0, to: 1, points: 0}")
    assert "points: 2.5 is not a whole number" in errors(BASE, bind % "{from: 0, to: 1, points: 2.5}")
    assert "points: 0 is not a whole number" in \
        errors(BASE, "inputs: {n: 0}", bind % "{from: 0, to: 1, points: '${inputs.n}'}")
    assert "tasks.s.bind.theta.step: a step of 0 never gets" in errors(BASE, bind % "{from: 0, to: 1, step: 0}")
    assert "a step of -1 leads away from 'to'" in errors(BASE, bind % "{from: 0, to: 1, step: -1}")
    assert "tasks.s.bind.theta.from: '1/0' does not work out" in errors(BASE, bind % "{from: 1/0, to: 1, points: 3}")


def test_a_vector_takes_a_value_for_each_of_its_parameters():
    doc = yaml.safe_load(BASE)
    doc["circuits"]["c"]["parameters"] = [{"vector": "theta", "length": 2}]
    doc["circuits"]["c"]["ops"][0] = {"ry(theta[0] + theta[1])": 0}

    def said(value, **inputs):
        doc["tasks"]["s"]["bind"] = {"theta": value}
        doc["inputs"] = inputs
        return "\n".join(analyze(copy.deepcopy(doc)).errors)

    assert said([0.1, 0.2]) == "" and said([[0.1, 0.2], [0.3, "pi"]]) == "" and said("${inputs.a}", a=[0.1, 0.2]) == ""
    for bad in ([0.1], [0.1, 0.2, 0.3], 0.5, [[0.1, 0.2], [0.3]], [[0.1, 0.2], 0.3], {"from": 0, "to": 1, "points": 2}):
        assert "tasks.s.bind.theta: 'theta' is a vector of 2 parameters" in said(bad), bad
    assert "input 'a': 'theta' is a vector of 2 parameters" in said("${inputs.a}", a=[0.1])
    assert "'theta' is a vector of 2 parameters" in said("${inputs.a}", a=3)


def test_one_parameter_does_not_take_a_list_of_lists():
    doc = yaml.safe_load(BASE)

    def said(value, **inputs):
        doc["tasks"]["s"]["bind"] = {"theta": value}
        doc["inputs"] = inputs
        return "\n".join(analyze(copy.deepcopy(doc)).errors)

    assert said(0.1) == "" and said([0.1, "pi"]) == "" and said("${inputs.a}", a=[0.1, 0.2]) == ""
    for bad in ([[0.1, 0.2], [0.3, 0.4]], [[0.1], 0.2]):
        assert "tasks.s.bind.theta: 'theta' is one parameter; give a number, or a list of numbers for a sweep" in said(bad), bad
    assert "input 'a': 'theta' is one parameter" in said("${inputs.a}", a=[[0.1, 0.2]])


def test_a_delay_lasts_a_time_qiskit_takes():
    doc = yaml.safe_load(BASE)

    def said(duration, unit=None, **inputs):
        delay = {"duration": duration, "qubits": [0]}
        if unit:
            delay["unit"] = unit
        doc["circuits"]["c"]["ops"] = [{"rx(theta)": 0}, {"delay": delay}, "measure_all"]
        doc["inputs"] = inputs
        return "\n".join(analyze(copy.deepcopy(doc)).errors)

    assert said(16) == "" and said(0) == "" and said(1.5e-7, "s") == "" and said(2.5, "ns") == ""
    assert said("${inputs.wait}", wait=32) == "" and said("${inputs.wait}", "us", wait=0.5) == ""
    assert "a delay counted in dt lasts a whole number" in said(16.5)
    assert "a delay counted in dt lasts a whole number" in said(16.5, "dt")
    assert "a delay cannot last less than 0" in said(-1) and "a delay cannot last less than 0" in said(-0.5, "ns")
    for bad in ("long", True, None, [16]):
        assert "a delay lasts a number" in said(bad), bad
    assert "input 'wait' is 16.5, and a delay counted in dt lasts a whole number" in said("${inputs.wait}", wait=16.5)
    assert "input 'wait' is 'long', and a delay lasts a number" in said("${inputs.wait}", "ns", wait="long")
    assert "no input 'wait'" in said("${inputs.wait}")
    # a key a delay does not take is refused: a misspelled unit would otherwise be dropped, and the delay counted in dt
    doc["circuits"]["c"]["ops"] = [{"rx(theta)": 0}, {"delay": {"duration": 16, "units": "ns", "qubits": [0]}}, "measure_all"]
    assert "delay takes {duration, qubits, unit?}; unknown key(s) ['units']" in "\n".join(analyze(copy.deepcopy(doc)).errors)


def test_a_register_is_measured_into_one_of_its_size():
    doc = yaml.safe_load(BASE)

    def said(qubits, clbits, measure, ops=None, **inputs):
        doc["circuits"]["c"].update(qubits=qubits, clbits=clbits)
        doc["circuits"]["c"]["ops"] = [{"rx(theta)": 0}] + (ops or [{"measure": measure}])
        doc["inputs"] = inputs
        return "\n".join(analyze(copy.deepcopy(doc)).errors)

    regs = {"data": 3, "anc": 1}
    # what Qiskit takes: sizes that agree, single bits, and one qubit read into every bit of a register
    for clbits, measure in [({"final": 3}, {"data": "final"}), ({"final": 3}, {"data[0]": "final[2]", 3: 0}),
                            ({"final": 3}, {"anc": "final"}), ({"final": 3}, {"anc[0]": "final"}),
                            ({"final": 3}, {"anc": 1}), ({"one": 1}, {"anc": "one"}), (3, {"data": "c"}), (3, {0: "c"})]:
        assert said(regs, clbits, measure) == "", measure
    assert said(3, 3, {"q": "c"}) == "" and said(1, 2, {"q": "c"}) == ""
    # what it refuses, with its "register size error"
    assert ("ops[1]: measure: register 'data' has 3 qubits and register 'final' has 2 bits; measure a register into a "
            "register of the same size, or one qubit at a time, such as {'data[0]': 0}") in said(regs, {"final": 2}, {"data": "final"})
    assert "register 'data' has 3 qubits and register 'final' has 4 bits" in said(regs, {"final": 4}, {"data": "final"})
    assert "register 'data' has 3 qubits and register 'one' has 1 bit;" in said(regs, {"one": 1}, {"data": "one"})
    assert "register 'data' has 3 qubits and 0 is a single classical bit" in said(regs, 3, {"data": 0})
    assert "register 'data' has 3 qubits and 'final[1]' is a single classical bit" in said(regs, {"final": 3}, {"data": "final[1]"})
    assert "register 'q' has 3 qubits and register 'c' has 2 bits" in said(3, 2, {"q": "c"})
    # also inside an if, a loop and a box
    for body in ({"if": "final[0] == 1", "then": [{"measure": {"data": "final"}}]}, {"for": 2, "do": [{"measure": {"data": "final"}}]},
                 {"box": [{"measure": {"data": "final"}}]}):
        assert "register 'data' has 3 qubits and register 'final' has 2 bits" in said(regs, {"final": 2}, None, ops=[body]), body
    # a size an input sets is the size the input holds
    ref = "${inputs.n}"
    assert said(ref, ref, {"q": "c"}, n=3) == "" and said(ref, 3, {"q": "c"}, n=3) == "" and said(ref, 3, {"q[0]": "c"}, n=5) == ""
    assert said(ref, 3, {"q": "c"}, n=1) == "" and said(regs, ref, {"data": "c"}, n=3) == ""
    assert ("ops[1]: with input 'n' at 4, measure: register 'q' has 4 qubits and register 'c' has 3 bits; "
            "measure a register into") in said(ref, 3, {"q": "c"}, n=4)
    assert "with input 'n' at 2, measure: register 'data' has 3 qubits and register 'c' has 2 bits" in said(regs, ref, {"data": "c"}, n=2)
    assert ("with input 'n' at 4 and input 'm' at 2, measure: register 'q' has 4 qubits and register 'c' has 2 bits"
            in said(ref, "${inputs.m}", {"q": "c"}, n=4, m=2))
    assert "with input 'n' at 4, measure: register 'q' has 4 qubits and 0 is a single classical bit" in said(ref, 2, {"q": 0}, n=4)
    assert "with input 'n' at 4, measure: register 'q' has 4 qubits" in said(ref, 4, None, ops=[{"for": 2, "do": [{"measure": {"q": "c[0]"}}]}], n=4)
    # said once, and with the input only when the input is what decides it
    both = said(regs, ref, {"data": 0}, n=2)
    assert both.count("register 'data'") == 1 and "with input" not in both


def test_gates_fit_the_size_an_input_gives_a_circuit():
    doc = yaml.safe_load(BASE)

    def said(qubits, clbits, *ops, **inputs):
        c = doc["circuits"]["c"]
        c.update(qubits=qubits, clbits=clbits, ops=[{"rx(theta)": 0}, *ops, {"measure": {0: 0}}])
        if clbits is None:
            del c["clbits"]
            c["ops"][-1] = "measure_all"
        doc["inputs"] = inputs
        return "\n".join(analyze(copy.deepcopy(doc)).errors)

    n, m = "${inputs.n}", "${inputs.m}"
    # what fits the size the input holds
    assert said(n, 2, {"h": 2}, {"cx": [0, 2]}, {"h": "q[2]"}, {"h": "q"}, {"barrier": [0, 1, 2]}, {"reset": 2}, n=3) == ""
    assert said(3, n, {"measure": {1: 1, "q[2]": "c[1]"}}, {"if": "c[1] == 1", "then": [{"x": 0}]}, {"if": "c == 3", "then": [{"x": 0}]}, n=2) == ""
    assert said(n, n, {"measure": {"q": "c"}}, {"delay": {"duration": 8, "qubits": [3]}}, n=4) == ""
    # a qubit past the end, by its number and in its register
    assert "ops[1]: with input 'n' at 3, qubit 3 is out of range; the circuit has 3 qubits" in said(n, 2, {"h": 3}, n=3)
    assert "ops[1]: with input 'n' at 3, 'q[5]' is out of range; register 'q' has 3 bits" in said(n, 2, {"h": "q[5]"}, n=3)
    assert "with input 'n' at 1, qubit 1 is out of range; the circuit has 1 qubits" in said(n, None, {"cx": [0, 1]}, n=1)
    for op in ({"reset": 7}, {"barrier": [0, 7]}, {"delay": {"duration": 8, "qubits": [7]}}, {"instruction": {"python": "lib:G", "qubits": [7]}}):
        assert "with input 'n' at 3, qubit 7 is out of range" in said(n, 2, op, n=3), op
    # inside an if, a loop and a box
    for op in ({"if": "c[0] == 1", "then": [{"x": 4}]}, {"if": "c[0] == 1", "then": [{"x": 0}], "else": [{"x": 4}]}, {"for": 2, "do": [{"x": 4}]},
               {"while": "c[0] == 0", "do": [{"x": 4}]}, {"box": [{"x": 4}]}):
        assert "with input 'n' at 3, qubit 4 is out of range" in said(n, 2, op, n=3), op
    # a register the circuit then has not: a size given as one number makes the register q, or c
    assert "with input 'n' at 3, no quantum register 'data'" in said(n, 2, {"h": "data[0]"}, n=3)
    assert "with input 'n' at 2, no classical register 'out'" in said(2, n, {"measure": {0: "out[0]"}}, n=2)
    # classical bits: in a measurement and in a condition
    assert "ops[1]: with input 'n' at 2, clbit 2 is out of range; the circuit has 2 clbits" in said(3, n, {"measure": {1: 2}}, n=2)
    assert "with input 'n' at 2, 'c[4]' is out of range; register 'c' has 2 bits" in said(3, n, {"if": "c[4] == 1", "then": [{"x": 0}]}, n=2)
    assert "with input 'n' at 2, clbit 3 is out of range" in said(3, n, {"while": "3 == 0", "do": [{"x": 0}]}, n=2)
    # the input that decides is the one named
    both = said(n, m, {"h": 3}, {"measure": {0: 5}}, n=3, m=2)
    assert "ops[1]: with input 'n' at 3, qubit 3 is out of range" in both and "ops[2]: with input 'm' at 2, clbit 5 is out of range" in both
    assert "with input 'n' at 3 and input 'm' at 2, measure: register 'q' has 3 qubits and register 'c' has 2 bits" in said(n, m, {"measure": {"q": "c"}}, n=3, m=2)
    assert "with input 'n' at 3, measure: register 'q' has 3 qubits and 0 is a single classical bit" in said(n, m, {"measure": {"q": 0}}, n=3, m=2)
    assert said(n, n, {"h": 3}, n=3).count("with input 'n' at 3, qubit 3") == 1
    # what is wrong at any size is said once, without the input
    once = said(n, 2, {"cx": [0, 0]}, {"nope": 0}, {"measure": {0: 9}}, n=3)
    assert "with input" not in once and once.count("clbit 9 is out of range") == 1
    # an input that holds no size is said of the size, not of the gates
    for bad in (0, -1, 2.5, "three", None, True):
        got = said(n, 2, {"h": 7}, n=bad)
        assert "out of range" not in got and "circuits.c.qubits: input 'n'" in got, bad
    assert "no input 'n'" in said(n, 2, {"h": 7}) or "inputs.n" in said(n, 2, {"h": 7})


# ---------------------------------------------------------------------- CLI
def qwl(*args, cwd=None):
    env = dict(os.environ, PYTHONWARNINGS="ignore")
    return subprocess.run([sys.executable, "-m", "qwl.cli", *map(str, args)], cwd=cwd, env=env,
                          capture_output=True, text=True)


def test_cli_validate_plan_and_errors(tmp_path):
    assert "valid (1 task(s), 1 circuit(s))" in qwl("validate", EX / "01-bell.qwl.yaml").stdout
    plan = qwl("plan", EX / "10-diagonalization.qwl.yaml", "-f", PROFILE("ibm-hpc")).stdout
    assert "ibm_kingston via QRMI" in plan and "slurm, tight coupling" in plan and "job.sbatch" in plan
    assert "ideal simulator" in qwl("plan", EX / "01-bell.qwl.yaml").stdout
    assert "FakeManilaV2" in qwl("plan", EX / "01-bell.qwl.yaml", "--simulator", "FakeManilaV2").stdout
    bad = tmp_path / "bad.yaml"
    bad.write_text(BASE.replace("sample: c", "sampel: c"))
    proc = qwl("validate", bad)
    assert proc.returncode == 1 and "error: tasks.s: a task has exactly one verb" in proc.stderr
    assert "Traceback" not in proc.stderr
    assert json.loads(qwl("schema").stdout)["title"].startswith("QWL")


@ideal
def test_cli_new_run_draw_show(tmp_path):
    proc = qwl("new", "hello", cwd=tmp_path)
    assert proc.returncode == 0 and (tmp_path / "hello.qwl.yaml").exists()
    assert qwl("new", "hello", cwd=tmp_path).returncode == 1              # never overwrites
    out = json.loads(qwl("run", "hello.qwl.yaml", cwd=tmp_path).stdout)   # not a terminal: JSON
    assert set(out["histogram"]) == {"00", "11"} and sum(out["histogram"].values()) == 1024
    drawing = qwl("draw", "hello.qwl.yaml", cwd=tmp_path).stdout
    assert "bell" in drawing and "┤ H ├" in drawing
    assert "no circuit named 'nope'" in qwl("draw", "hello.qwl.yaml", "nope", cwd=tmp_path).stderr
    code = qwl("show", "hello.qwl.yaml", cwd=tmp_path).stdout
    assert "qc.h(0)" in code and "qc.cx(0, 1)" in code and "sampler.run(pubs, shots=1024)" in code
    assert "def _preflight" not in code and "def _preflight" in qwl("show", "hello.qwl.yaml", "--all", cwd=tmp_path).stdout
    proc = qwl("run", "hello.qwl.yaml", "--dry-run", cwd=tmp_path)
    assert proc.returncode != 0 and "nothing to price" in proc.stderr and "Traceback" not in proc.stderr


def test_run_names_missing_packages_instead_of_failing_inside_the_script(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_missing", lambda a: ["qiskit", "qiskit-aer"])
    assert cli.main(["run", str(EX / "01-bell.qwl.yaml")]) == 1
    err = capsys.readouterr().err
    assert "needs packages that are not installed: qiskit, qiskit-aer" in err
    assert 'pip install "qiskit>=2.3" "qiskit-aer"' in err


def test_readable_rendering_of_outputs():
    text = render({"histogram": {"00": 600, "11": 400}, "energy": -1.25, "sweep": [0.5, 1.0],
                   "per_point": [{"0": 3}, {"1": 3}], "nested": {"a": 1, "b": {"deeper": [1, 2, 3]}, "label": "x" * 60}})
    lines = text.splitlines()
    assert lines[0] == "histogram" and lines[1].lstrip().startswith("00  █") and lines[1].endswith("600  (60.0%)")
    assert "energy: -1.25" in lines and "sweep: [0.5, 1]" in lines and "  [1]" in lines
    dry = render({"dry_run": True, "estimated": {"s": {"job_id": "j1", "usage_seconds": 12.0, "usage_resource_units": 0.5}},
                  "not_run": ["p"]})
    assert "nothing was executed" in dry and "j1" in dry and "not run: p" in dry


# ---------------------------------------------------------- local execution
def build(example, tmp_path, profiles=(), sets=(), backend=None, simulator=None):
    path = example if os.path.isabs(str(example)) else EX / example
    a = analyze(load(path, profiles=[p if os.path.isabs(str(p)) else PROFILE(p) for p in profiles],
                     sets=parse_sets(sets), backend=backend, simulator=simulator))
    assert a.ok, a.errors
    write(a, tmp_path / "build")
    return tmp_path / "build" / "workload.py"


def execute(script, tmp_path, args=(), expect=0, env=None):
    env = dict(os.environ, QWL_STATE_DIR=str(tmp_path / "state"), PYTHONWARNINGS="ignore", **(env or {}))
    proc = subprocess.run([sys.executable, str(script), *args], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert proc.returncode == expect or (expect != 0 and proc.returncode != 0), proc.stderr[-2500:]
    return proc


def outputs(tmp_path):
    return json.loads((tmp_path / "state" / "outputs.json").read_text())


def run_local(example, tmp_path, profiles=(), sets=(), args=(), simulator=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    execute(build(example, tmp_path, profiles, sets, simulator=simulator), tmp_path, args)
    return outputs(tmp_path)


def workload(tmp_path, text, name="w.yaml"):
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / name
    path.write_text(text)
    return path


def module(script, name):
    spec = importlib.util.spec_from_file_location(name, script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)                       # importing runs nothing and contacts nobody
    return mod


# ------------------------------------------------------------------- seeds
COIN = """
qwl: "0.3"
name: coin
circuits:
  c:
    qubits: 3
    ops:
      - h: [0, 1, 2]
      - measure_all
tasks:
  s: {sample: c, shots: 4000}
  again: {sample: c, shots: 4000}
outputs:
  h: ${tasks.s.counts}
  again: ${tasks.again.counts}
"""


def record(tmp_path):
    return json.loads((tmp_path / "state" / "run.json").read_text())


@ideal
def test_a_run_without_a_seed_chooses_one_records_it_and_repeats_with_it(tmp_path):
    """Two identical simulator runs used to give different answers, with nothing to repeat either of them by."""
    script = build(workload(tmp_path, COIN), tmp_path)
    execute(script, tmp_path)
    first, a = outputs(tmp_path), record(tmp_path)
    execute(script, tmp_path)
    second, b = outputs(tmp_path), record(tmp_path)
    assert a["seed"] != b["seed"] and first != second                       # two runs, two seeds, both on record
    assert a["seed_from"] == b["seed_from"] == "chosen for this run" and 0 <= a["seed"] < 2 ** 32
    execute(script, tmp_path, ["--seed", str(a["seed"])])
    assert outputs(tmp_path) == first and record(tmp_path)["seed_from"] == "--seed"            # the first run, again
    assert record(tmp_path)["seed"] == a["seed"] and record(tmp_path)["inputs"] == a["inputs"] == {}
    assert first["h"] != first["again"]                  # a seed chosen for the run gives each task its own randomness
    started = [json.loads(line) for line in (tmp_path / "state" / "events.jsonl").read_text().splitlines()][0]
    assert started["event"] == "run_started" and started["seed"] == a["seed"]
    proc = execute(script, tmp_path, ["--seed", "-1"], expect=2)
    assert "whole number from 0 to 4294967295" in proc.stderr


@ideal
def test_a_seed_in_the_document_always_wins_and_means_what_it_did(tmp_path):
    script = build(workload(tmp_path, COIN + "target: {seed: 11}\n"), tmp_path)
    assert "SEED = 11" in script.read_text()
    execute(script, tmp_path)
    first = outputs(tmp_path)
    proc = execute(script, tmp_path, ["--seed", "12"])
    assert outputs(tmp_path) == first and "--seed 12 is not used" in proc.stderr
    assert record(tmp_path)["seed"] == 11 and record(tmp_path)["seed_from"] == "document"
    assert first["h"] == first["again"]                  # as before: the written seed is the seed of every task


SEEDED = """
qwl: "0.3"
name: seeded
circuits:
  ansatz:
    qubits: 1
    parameters: [theta]
    ops:
      - ry(theta): 0
observables:
  z: {paulis: {Z: 1.0}}
tasks:
  search:
    minimize: z
    circuit: ansatz
    initial: {random: {}}
    optimizer: {max_iterations: 3}
  rounds:
    repeat:
      draw: {compute: {python: "dice:draw"}, args: {sides: 1000000}}
      loose: {compute: {python: "dice:loose"}}
      fixed: {compute: {python: "dice:draw"}, args: {sides: 1000000, seed: 5}}
    max_iterations: 2
    state: {seen: []}
    update: {seen: "${tasks.draw.result}"}
outputs:
  start: ${tasks.search.history[0]}
  draw: ${tasks.draw.result}
  loose: ${tasks.loose.result}
  fixed: ${tasks.fixed.result}
"""
DICE = """
import random

import numpy as np

CALLS = []


def draw(sides, seed=None):
    CALLS.append(seed)
    return {"seed": seed, "value": int(np.random.default_rng(seed).integers(sides)), "calls": list(CALLS)}


def loose():
    return [float(np.random.rand()), random.random()]            # the global generators
"""


@ideal
def test_classical_randomness_follows_the_seed_too(tmp_path):
    """A random starting point, a compute function that takes 'seed', and code that uses the global generators."""
    (tmp_path / "dice.py").write_text(DICE)
    script = build(workload(tmp_path, SEEDED), tmp_path)
    execute(script, tmp_path, ["--seed", "21"])
    first = outputs(tmp_path)
    execute(script, tmp_path, ["--seed", "21"])
    assert outputs(tmp_path) == first
    execute(script, tmp_path, ["--seed", "22"])
    other = outputs(tmp_path)
    assert other["start"] != first["start"] and other["draw"]["value"] != first["draw"]["value"]
    assert other["loose"] != first["loose"]
    seeds = [n for n in first["draw"]["calls"] if n != 5]    # one per iteration of the repeat, and not the same one
    assert len(seeds) == 2 and seeds[0] != seeds[1] and all(isinstance(n, int) for n in seeds)
    assert first["fixed"]["seed"] == other["fixed"]["seed"] == 5            # a seed the workload passes is left alone
    assert first["fixed"]["value"] == other["fixed"]["value"]


@scripts
def test_a_resumed_run_keeps_the_seed_it_started_with(tmp_path):
    shutil.copy(DATA / "flaky.py", tmp_path / "flaky.py")
    log, flag = tmp_path / "calls.log", tmp_path / "fail.flag"
    script = build(workload(tmp_path, FLAKY.format(log=str(log), flag=str(flag))), tmp_path)
    flag.write_text("x")
    execute(script, tmp_path, ["--seed", "31"], expect=1)
    flag.unlink()
    proc = execute(script, tmp_path, ["--resume", "--seed", "32"])
    assert record(tmp_path)["seed"] == 31 and "started with seed 31 and keeps it" in proc.stderr


@device
def test_a_device_simulator_repeats_with_the_seed_of_the_run(tmp_path):
    script = build(workload(tmp_path, COIN), tmp_path, simulator="FakeManilaV2")
    assert "options=_seeded({}, 's', _loop)" in script.read_text()
    execute(script, tmp_path, ["--seed", "41"])
    first = outputs(tmp_path)
    execute(script, tmp_path, ["--seed", "41"])
    assert outputs(tmp_path) == first and first["h"] != first["again"]
    execute(script, tmp_path)
    assert outputs(tmp_path) != first


@ideal
def test_qwl_run_takes_a_seed_and_says_which_one_a_run_used(tmp_path):
    workload(tmp_path, COIN, "coin.qwl.yaml")
    proc = qwl("run", "coin.qwl.yaml", cwd=tmp_path)
    seed = json.loads((tmp_path / ".qwl" / "coin" / "latest" / "run.json").read_text())["seed"]
    assert f"seed       {seed}  (chosen for this run; --seed {seed} repeats it)" in proc.stderr
    again = qwl("run", "coin.qwl.yaml", "--seed", seed, cwd=tmp_path)
    assert again.stdout == proc.stdout and "(given with --seed)" in again.stderr
    assert "seed" not in qwl("run", "coin.qwl.yaml", "-q", cwd=tmp_path).stderr
    refused = qwl("run", "coin.qwl.yaml", "--seed", 2 ** 32, cwd=tmp_path)
    assert refused.returncode == 1 and "whole number from 0 to 4294967295" in refused.stderr
    said = qwl("run", EX / "01-bell.qwl.yaml", cwd=tmp_path).stderr
    assert "seed       37  (set by target.seed in the document)" in said


@ideal
def test_run_bell_on_the_ideal_simulator(tmp_path):
    out = run_local("01-bell.qwl.yaml", tmp_path)
    assert set(out["histogram"]) == {"00", "11"} and sum(out["histogram"].values()) == 1024
    assert run_local("01-bell.qwl.yaml", tmp_path / "again") == out      # target.seed makes it reproducible
    assert (tmp_path / "build" / "workload.json").exists()               # the effective document is recorded
    events = [json.loads(line)["event"] for line in (tmp_path / "state" / "events.jsonl").read_text().splitlines()]
    assert events == ["run_started", "task_started", "task_completed", "run_completed"]
    script = (tmp_path / "build" / "workload.py").read_text()
    assert "qiskit_ibm_runtime" not in script and "BackendSamplerV2" in script   # no IBM package at this rung
    assert "_attach" not in script and "_journal" not in script          # nothing to recover on a simulator


@device
def test_run_bell_on_each_rung_of_the_ladder(tmp_path):
    aer = run_local("01-bell.qwl.yaml", tmp_path / "aer", simulator="aer")
    assert set(aer["histogram"]) == {"00", "11"} and sum(aer["histogram"].values()) == 1024
    assert "from qiskit_ibm_runtime import Sampler" in (tmp_path / "aer" / "build" / "workload.py").read_text()
    fake = run_local("01-bell.qwl.yaml", tmp_path / "fake", simulator="FakeManilaV2")
    assert sum(fake["histogram"].values()) == 1024
    assert fake["histogram"]["00"] + fake["histogram"]["11"] > 900 and len(fake["histogram"]) > 2   # device noise
    cloud = build("01-bell.qwl.yaml", tmp_path / "cloud", backend="ibm_kingston").read_text()
    assert "IBMQuantumComputeService()" in cloud and "_service().backend('ibm_kingston')" in cloud
    task = lambda text: text[text.index("def task_readout"):text.index("# --- driver")]            # noqa: E731
    local_task = task((tmp_path / "fake" / "build" / "workload.py").read_text())
    assert "sampler.run(pubs, shots=1024" in local_task and "sampler.run(pubs, shots=1024" in task(cloud)


@ideal
@pytest.mark.parametrize("points", [3, 9])
def test_run_sweep_gives_one_histogram_per_point(tmp_path, points):
    out = run_local("02-sweep.qwl.yaml", tmp_path, sets=[f"points={points}"])
    assert len(out["histograms"]) == points and out["histograms"][0] == {"0": 1000}
    assert out["last"] == out["histograms"][-1] == {"1": 1000}      # the angle pi, whatever the number of points


def exact_estimate_values(points):
    import numpy as np
    from qiskit import QuantumCircuit
    from qiskit.quantum_info import SparsePauliOp, Statevector

    zz = SparsePauliOp.from_sparse_list([("ZZ", [i, i + 1], 1.0) for i in range(3)], num_qubits=4)
    xf = SparsePauliOp.from_list([("XIII", 1), ("IXII", 1), ("IIXI", 1), ("IIIX", 1)])
    rows = []
    for theta in np.linspace(0, np.pi, points):
        qc = QuantumCircuit(4)
        qc.ry(theta, range(4))
        qc.cx(0, 1)
        qc.cx(2, 3)
        qc.rzz(0.4, 1, 2)
        qc.rx(0.4, range(4))
        state = Statevector(qc)
        rows.append((state.expectation_value(zz).real, state.expectation_value(xf).real))
    return rows


@ideal
def test_ideal_estimates_are_exact(tmp_path):
    out = run_local("03-estimate.qwl.yaml", tmp_path, sets=["points=3"])
    assert set(out) == {"zz_chain", "x_field", "x_field_error"} and out["x_field_error"] == [0.0, 0.0, 0.0]
    for k, (zz, xf) in enumerate(exact_estimate_values(3)):
        assert abs(out["zz_chain"][k] - zz) < 1e-7 and abs(out["x_field"][k] - xf) < 1e-7
    script = (tmp_path / "build" / "workload.py").read_text()
    assert "StatevectorEstimator" in script and "zne" not in script and "precision" not in script


@device
def test_device_estimates_apply_the_options(tmp_path):
    """The same document on a simulated device: options reach the IBM Estimator and the values carry noise."""
    plain = workload(tmp_path, "tasks: {energy: {options: {resilience: {zne_mitigation: false}}}}\n", "no-zne.yaml")
    out = run_local("03-estimate.qwl.yaml", tmp_path, profiles=["device", plain], sets=["points=3"])
    script = (tmp_path / "build" / "workload.py").read_text()
    assert "'resilience_level': 1" in script and "precision=0.02" in script
    assert "SEED = 7 " in script and "options=_seeded({" in script       # the document's seed reaches the simulator
    for k, (zz, xf) in enumerate(exact_estimate_values(3)):
        assert abs(out["zz_chain"][k] - zz) < 0.35 and abs(out["x_field"][k] - xf) < 0.35
    assert any(abs(out["zz_chain"][k] - zz) > 1e-4 for k, (zz, _) in enumerate(exact_estimate_values(3)))


@device
def test_device_estimates_run_on_a_large_fake_machine(tmp_path):
    """Found building the quantum-features example: an estimate on a 156-qubit fake machine ran out of simulator memory
    (`03-estimate` and `14-expectations` too). qiskit-ibm-runtime's Estimator (0.52, built on the Executor) simulates
    every qubit of the machine in local testing mode (a sampler did not), and Aer held them all in one statevector. On
    a machine wider than 20 qubits the same estimator, with its options, now runs on the machine's noise model with
    Aer's matrix-product-state method; a small machine is simulated as before."""
    out = run_local("14-expectations.qwl.yaml", tmp_path, simulator="FakeKingston")
    script = (tmp_path / "build" / "workload.py").read_text()
    assert "Estimator(mode=_wide(mode), options=_seeded(" in script and "matrix_product_state" in script
    assert 0.8 < out["zz"] < 1.15 and 0.8 < out["xx"] < 1.15       # a Bell pair, the machine's noise, mitigated
    again = run_local("14-expectations.qwl.yaml", tmp_path / "again", simulator="FakeKingston")
    assert (again["zz"], again["xx"]) == (out["zz"], out["xx"])                  # the run's seed reaches the simulator


@device
def test_run_dynamical_decoupling_on_a_fake_backend(tmp_path):
    dd = workload(tmp_path, "tasks: {energy: {options: {dynamical_decoupling: {enable: true, sequence_type: XpXm}}}}\n",
                  "dd.yaml")
    out = run_local("03-estimate.qwl.yaml", tmp_path, profiles=["device", dd], sets=["points=2"])
    assert len(out["zz_chain"]) == 2


@ideal
def test_run_a_grid_sweep(tmp_path):
    """Two swept parameters with sweep: grid give results nested in the order the parameters are written."""
    text = """
qwl: "0.3"
name: grid
circuits:
  probe:
    qubits: 2
    parameters: [a, b]
    ops:
      - rx(a): 0
      - rx(b): 1
observables:
  z0: {paulis: {IZ: 1.0}}
  z1: {paulis: {ZI: 1.0}}
tasks:
  scan:
    estimate: probe
    observables: [z0, z1]
    bind:
      a: [0, pi/2, pi]
      b: {from: 0, to: pi, step: pi}
    sweep: grid
  paired:
    estimate: probe
    observables: z0
    bind: {a: [0, pi], b: [pi, 0]}
outputs:
  z0: ${tasks.scan.values.z0}
  z1: ${tasks.scan.values.z1}
  paired: ${tasks.paired.values.z0}
"""
    execute(build(workload(tmp_path, text), tmp_path), tmp_path)
    out = outputs(tmp_path)
    near = lambda got, want: all(abs(g - w) < 1e-9 for row, wrow in zip(got, want) for g, w in zip(row, wrow))  # noqa: E731
    assert near(out["z0"], [[1, 1], [0, 0], [-1, -1]])            # three values of a, each at two values of b
    assert near(out["z1"], [[1, -1], [1, -1], [1, -1]])
    assert abs(out["paired"][0] - 1) < 1e-9 and abs(out["paired"][1] + 1) < 1e-9


@ideal
def test_observables_travel_as_json_in_both_directions(tmp_path):
    """An observable can be read from a JSON file of Pauli terms, and is written in the same form."""
    (tmp_path / "h.json").write_text(json.dumps(
        {"num_qubits": 2, "terms": [["ZZ", [0, 1], 1.0], ["X", [0], 0.5]]}))
    text = """
qwl: "0.3"
name: obsfile
circuits:
  flip: {qubits: 2, ops: [{x: 0}]}
observables:
  h: {file: h.json}
tasks:
  e: {estimate: flip, observables: h}
  echo:
    launch: [python, -c, "import sys; print(open(sys.argv[1]).read())", "${task.dir}/h.json"]
    files: {h.json: "${observables.h}"}
    capture: json
outputs:
  value: ${tasks.e.values.h}
  written: ${tasks.echo.result}
"""
    execute(build(workload(tmp_path, text), tmp_path), tmp_path)
    out = outputs(tmp_path)
    assert abs(out["value"] - (-1.0)) < 1e-12                        # <ZZ> = -1 and <X> = 0 on |01>
    assert out["written"] == {"num_qubits": 2, "terms": [["ZZ", [0, 1], 1.0], ["X", [0], 0.5]]}
    wide = text.replace("flip: {qubits: 2", "flip: {qubits: 3")
    assert "acts on 2 qubits but circuit 'flip' has 3" in "\n".join(analyze(load(workload(tmp_path, wide, "wide.yaml"))).errors)


@ideal
@pytest.mark.skipif(shutil.which("c++") is None, reason="no C++ compiler")
def test_run_a_workload_whose_classical_side_is_cpp(tmp_path):
    """No Python of the user's: inline circuit and observable, and a C++ solver fed bitstrings as text."""
    shutil.copy(EX / "13-native-solver.qwl.yaml", tmp_path / "w.yaml")
    shutil.copytree(EX / "native", tmp_path / "native", ignore=shutil.ignore_patterns("tfim_solver"))
    script = build(tmp_path / "w.yaml", tmp_path)
    proc = execute(script, tmp_path, expect=1)
    assert "program 'native/tfim_solver' was not found" in proc.stderr           # found before anything runs
    subprocess.run(["c++", "-O2", "-std=c++17", "-o", str(tmp_path / "native" / "tfim_solver"),
                    str(tmp_path / "native" / "tfim_solver.cpp")], check=True)
    execute(script, tmp_path)
    out = outputs(tmp_path)
    assert out["solver"] == "c++" and out["dimension"] == 8 and abs(out["energy"] - EXACT_TFIM3) < 1e-9
    text = script.read_text()
    assert "import lib" not in text and "qiskit_ibm_runtime" not in text
    a = analyze(load(tmp_path / "w.yaml"))
    assert not any(t["type"] == "compute" for t in a.tasks.values())
    assert all(c.source == "ops" for c in a.circuits.values())


@ideal
def test_run_feedforward(tmp_path):
    out = run_local("04-feedforward.qwl.yaml", tmp_path)
    assert len(out["teleported"]) == 3                             # one histogram per message state
    assert out["teleported"][0] == {"0": 2000}                    # alpha = 0 teleports |0>
    assert out["teleported"][2].get("1", 0) > 1990                # alpha = pi teleports |1>
    assert set(out["ghz"]) == {"000", "111"}


@device
def test_run_directed_execution(tmp_path):
    out = run_local("07-directed-execution.qwl.yaml", tmp_path)
    assert out["raw_shape"] == [32, 64, 3]
    assert sum(out["plain"].values()) == 64 and sum(out["first_randomization"].values()) == 64
    assert out["plain"].get("000", 0) + out["plain"].get("111", 0) > 40
    assert out["first_randomization"].get("000", 0) + out["first_randomization"].get("111", 0) > 40


@ideal
def test_run_active_correction(tmp_path):
    out = run_local("09-active-correction.qwl.yaml", tmp_path, sets=["rounds=2"])
    assert out["final"] == {"111": 2000}
    if have("qiskit_ibm_runtime"):
        noisy = run_local("09-active-correction.qwl.yaml", tmp_path / "noisy", profiles=["device"], sets=["rounds=2"])
        assert max(noisy["final"], key=noisy["final"].get) == "111"


@device
@pytest.mark.skipif(not have("qiskit_noise_learning"), reason="qiskit-noise-learning not installed")
def test_run_noise_learning(tmp_path):
    out = run_local("08-noise-learning.qwl.yaml", tmp_path)
    assert len(out["layers_learned"]) == 2
    assert sum(out["half_noise"].values()) == 128 and sum(out["double_noise"].values()) == 128


@ideal
@pytest.mark.skipif(not have("scipy"), reason="scipy not installed")
def test_run_vqe(tmp_path):
    out = run_local("05-vqe.qwl.yaml", tmp_path)
    assert abs(out["energy"] - (-(1.64 ** 0.5))) < 1e-3            # exact estimator: COBYLA converges cleanly
    assert run_local("05-vqe.qwl.yaml", tmp_path / "again") == out


@ideal
def test_run_feedback_search_stops_on_its_condition(tmp_path):
    import math

    out = run_local("06-feedback-search.qwl.yaml", tmp_path)
    assert out["converged"] is True and out["iterations"] < 30
    assert abs(out["expectation"] - 0.25) < 1e-3 and abs(out["angle"] - math.acos(0.25)) < 2e-3
    capped = run_local("06-feedback-search.qwl.yaml", tmp_path / "capped", sets=["tolerance=1e-12"])
    assert capped["converged"] is False and capped["iterations"] == 30


@ideal
@sqd
def test_run_diagonalization_reaches_the_exact_energy(tmp_path):
    import numpy as np

    sys.path.insert(0, str(EX))
    from lib.ising import ground_energy, hamiltonian

    h = hamiltonian(3)
    assert abs(float(np.linalg.eigvalsh(h.to_matrix())[0]) - EXACT_TFIM3) < 1e-9
    out = run_local("10-diagonalization.qwl.yaml", tmp_path)
    assert abs(out["energy"] - EXACT_TFIM3) < 1e-9 and out["subspace_dimension"] == 8
    assert out["converged"] is True and 2 <= out["iterations"] < 8
    # The figure quoted for QWork's one-shot example is what a four-state subspace gives.
    four = np.array([[0, 0, 0], [0, 0, 1], [1, 1, 0], [1, 1, 1]], dtype=bool)
    assert abs(ground_energy(four, h) - (-2.22065556)) < 1e-7


@scripts
def test_the_exact_energy_helper_agrees_with_diagonalizing_the_hamiltonian(monkeypatch):
    """The free-fermion figure quoted for larger chains, checked where the full matrix is small enough to diagonalize."""
    import numpy as np

    monkeypatch.syspath_prepend(str(EX))
    from lib.ising import exact_energy, hamiltonian

    assert abs(exact_energy(3) - EXACT_TFIM3) < 1e-12
    for sites, j, h in ((2, 1.0, 0.7), (6, 1.0, 0.7), (7, 0.5, 1.3)):
        dense = np.linalg.eigvalsh(hamiltonian(sites, j, h).to_matrix())[0]
        assert abs(exact_energy(sites, j, h) - dense) < 1e-10
    assert abs(exact_energy(16) - (-17.294729378061767)) < 1e-12


@ideal
@sqd
def test_run_pipeline_one_process_per_task_with_file_handoff(tmp_path):
    """The pipeline run the way its Slurm jobs would: one process per task, data through the state directory."""
    import numpy as np

    script = build("11-diagonalization-pipeline.qwl.yaml", tmp_path)
    for task in ("sample", "diagonalize", "summary"):
        execute(script, tmp_path, ["--task", task])
    out = outputs(tmp_path)
    assert abs(out["result"]["energy"] - EXACT_TFIM3) < 1e-9 and out["result"]["ranks"] == 1
    bits = np.load(tmp_path / "state" / "diagonalize" / "bits.npy")
    assert bits.dtype == bool and bits.shape == (4 * 4000, 3)     # four sweep points pooled, one row per shot
    before = (tmp_path / "state" / "sample.pkl").stat().st_mtime_ns
    execute(script, tmp_path, ["--resume"])                         # nothing left to do
    assert (tmp_path / "state" / "sample.pkl").stat().st_mtime_ns == before


@ideal
def test_launch_sends_json_on_stdin_and_enforces_a_timeout(tmp_path):
    shutil.copy(DATA / "echo_stdin.py", tmp_path / "echo_stdin.py")
    text = BASE + """
  worker:
    launch: [python, echo_stdin.py]
    stdin: {counts: "${tasks.s.counts}", label: "run-${inputs.tag}", sleep: "${inputs.sleep}"}
    files: {shots.txt: "${tasks.s.samples}"}
    capture: json
    timeout: 2s
inputs: {tag: a, sleep: 0}
outputs: {answer: "${tasks.worker.result}"}
"""
    script = build(workload(tmp_path, text), tmp_path)
    execute(script, tmp_path)
    assert outputs(tmp_path) == {"answer": {"total": 1024, "label": "run-a"}}
    lines = (tmp_path / "state" / "worker" / "shots.txt").read_text().split()
    assert len(lines) == 1024 and set(lines) <= {"00", "01", "10", "11"}       # one bitstring per shot: any language reads it
    proc = execute(script, tmp_path, ["--set", "sleep=5"], expect=1)
    assert "TimeoutExpired" in proc.stderr
    events = [json.loads(line) for line in (tmp_path / "state" / "events.jsonl").read_text().splitlines()]
    assert events[-2]["event"] == "task_failed" and events[-2]["task"] == "worker"
    slurm = check(text, "target: {backend: ibm_kingston}\nruntime: {type: slurm, coupling: loose}\n"
                        "tasks: {worker: {mpi: true, resources: {mpi_tasks: 4}}}")
    assert slurm.ok, slurm.errors
    from qwl.codegen import generate

    assert "'srun --kill-on-bad-exit=1 --input=0'" in generate(slurm)     # only rank 0 reads the request


@device
def test_dry_run_reports_usage_and_runs_nothing_downstream(tmp_path):
    script = build("10-diagonalization.qwl.yaml", tmp_path, simulator="FakeManilaV2")
    proc = execute(script, tmp_path, ["--dry-run"])
    report = json.loads(proc.stdout)
    assert report["dry_run"] is True and list(report["estimated"]) == ["sample"]
    assert set(report["estimated"]["sample"]) == {"job_id", "usage_seconds", "usage_resource_units", "usage_status"}
    assert report["estimated"]["sample"]["usage_status"] == "complete"          # the local job says its figure is final
    assert report["estimated"]["sample"]["usage_seconds"] == 0                   # and a simulator uses no QPU time
    assert report["not_run"] == ["refine", "solve"]
    state = tmp_path / "state"
    assert not (state / "outputs.json").exists() and not list(state.glob("*.pkl"))   # no mock data kept
    ideal_script = build("01-bell.qwl.yaml", tmp_path / "ideal")
    proc = execute(ideal_script, tmp_path / "ideal", ["--dry-run"], expect=1)
    assert "the ideal simulator has nothing to price" in proc.stderr


@ideal
def test_state_directory_is_tied_to_workload_and_inputs(tmp_path):
    script = build("01-bell.qwl.yaml", tmp_path)
    execute(script, tmp_path)
    assert execute(script, tmp_path, ["--resume"]).returncode == 0
    other = workload(tmp_path, (EX / "01-bell.qwl.yaml").read_text().replace("shots: 1024", "shots: 512"))
    script2 = build(other, tmp_path)
    proc = execute(script2, tmp_path, ["--resume"], expect=1)
    assert "holds a run of a different version of this workload" in proc.stderr
    assert "kept as it is" in proc.stderr and "delete" not in proc.stderr and "fresh" not in proc.stderr
    assert execute(script2, tmp_path, ["--resume", "--force"]).returncode == 0
    before = (tmp_path / "state" / "outputs.json").read_text()
    execute(script2, tmp_path)                                        # a new run in a directory that was named for it
    assert sum(outputs(tmp_path)["histogram"].values()) == 512
    (aside,) = (tmp_path / "state" / "earlier").iterdir()             # the run that was there is moved aside, not deleted
    assert (aside / "outputs.json").read_text() == before and (aside / "readout.pkl").exists()
    assert json.loads((aside / "run.json").read_text())["status"] == "completed"


# ------------------------------------------------------ a record of every run
FLIP = """
qwl: "0.3"
name: flip
inputs: {theta: 0}
circuits:
  c:
    qubits: 1
    parameters: [t]
    ops:
      - ry(t): 0
      - measure_all
tasks:
  s: {sample: c, bind: {t: "${inputs.theta}"}, shots: 100}
outputs:
  h: ${tasks.s.counts}
"""


def kept_runs(root):
    """The run records under a workload's folder, oldest first."""
    found = [json.loads(path.read_text()) | {"dir": path.parent} for path in root.glob("runs/*/run.json")]
    return sorted(found, key=lambda r: r["started"])


@ideal
def test_every_local_run_keeps_its_own_results_and_is_listed(tmp_path):
    """A second run used to replace the first one's results, and a run of an edited document was refused."""
    path = workload(tmp_path, FLIP, "flip.qwl.yaml")
    first = qwl("run", path, cwd=tmp_path)
    second = qwl("run", path, "--set", "theta=pi", cwd=tmp_path)
    assert json.loads(first.stdout) == {"h": {"0": 100}} and json.loads(second.stdout) == {"h": {"1": 100}}
    root = tmp_path / ".qwl" / "flip"
    one, two = kept_runs(root)
    assert json.loads((one["dir"] / "outputs.json").read_text()) == {"h": {"0": 100}}      # still there
    assert (one["dir"] / "s.pkl").exists() and (one["dir"] / "events.jsonl").exists()
    assert (root / "latest").resolve() == two["dir"].resolve() and not (root / "outputs.json").exists()
    assert one["run_id"] == one["dir"].name and one["status"] == "completed" and one["finished"]
    assert one["inputs"] == {"theta": 0} and two["inputs"] == {"theta": math.pi} and one["seed"] != two["seed"]
    assert one["target"] == {"kind": "ideal", "backend": None, "simulator": "ideal"}
    assert one["fingerprint"] != two["fingerprint"]
    assert f"run        {two['run_id']}  (.qwl/flip/runs/{two['run_id']})" in second.stderr

    listed = json.loads(qwl("collect", "--json", "--home", tmp_path / "home", cwd=tmp_path).stdout)["runs"]
    assert [r["run_id"] for r in listed] == [two["run_id"], one["run_id"]]                  # newest first
    assert [r["outputs"] for r in listed] == [{"h": {"1": 100}}, {"h": {"0": 100}}]
    assert all(r["status"] == "completed" and r["target"] == "ideal simulator" and r["kind"] == "simulation"
               for r in listed)
    assert [r["seed"] for r in listed] == [two["seed"], one["seed"]] and listed[0]["started"] == two["started"]
    shown = json.loads(qwl("collect", one["run_id"], "--json", "--home", tmp_path / "home", cwd=tmp_path).stdout)
    assert shown["outputs"] == {"h": {"0": 100}} and shown["inputs"] == {"theta": 0}

    path.write_text(FLIP.replace("shots: 100", "shots: 50"))                # the document is edited
    edited = qwl("run", path, cwd=tmp_path)
    assert edited.returncode == 0 and json.loads(edited.stdout) == {"h": {"0": 50}}        # a new run, not a refusal
    assert len(kept_runs(root)) == 3
    again = qwl("run", path, "--resume", cwd=tmp_path)                      # nothing of this document is unfinished
    assert again.returncode == 0 and "had already finished" in again.stderr and len(kept_runs(root)) == 3
    path.write_text(FLIP.replace("shots: 100", "shots: 25"))
    none = qwl("run", path, "--resume", cwd=tmp_path)
    assert none.returncode == 1 and "no run of this workload with these inputs to continue" in none.stderr
    assert "kept as they are" in none.stderr and "run without --resume" in none.stderr
    other = qwl("run", path, "--resume", one["run_id"], cwd=tmp_path)       # a run of another version, by its ID
    assert other.returncode == 1 and "is not continued. It is kept as it is" in other.stderr
    for said in (none.stderr, other.stderr):
        assert "delete" not in said and "fresh state directory" not in said
    assert len(kept_runs(root)) == 3 and json.loads((one["dir"] / "outputs.json").read_text()) == {"h": {"0": 100}}


def execute_here(script, cwd, args=(), expect=0):
    """Run a generated script as on a cluster: from its directory, with no state directory named from outside."""
    env = {k: v for k, v in os.environ.items() if k != "QWL_STATE_DIR"}
    proc = subprocess.run([sys.executable, str(script), *args], cwd=cwd, env=dict(env, PYTHONWARNINGS="ignore"),
                          capture_output=True, text=True)
    assert (proc.returncode == 0) == (expect == 0), proc.stderr[-2500:]
    return proc


@scripts
def test_resume_continues_the_interrupted_run_of_this_document_and_inputs_and_no_other(tmp_path):
    shutil.copy(DATA / "flaky.py", tmp_path / "flaky.py")
    log, flag = tmp_path / "calls.log", tmp_path / "fail.flag"
    text = FLAKY.format(log=str(log), flag=str(flag)).replace("state: {total: 0}", 'state: {total: "${inputs.start}"}')
    script = build(workload(tmp_path, text + "inputs: {start: 0}\n"), tmp_path)
    root = tmp_path / ".qwl" / "resumable"
    flag.write_text("x")
    execute_here(script, tmp_path, expect=1)                                 # start 0: interrupted in iteration 3
    execute_here(script, tmp_path, ["--set", "start=100"], expect=1)         # start 100: interrupted too, and newer
    zero, hundred = kept_runs(root)
    assert (zero["status"], hundred["status"]) == ("failed", "failed") and "simulated interruption" in zero["error"]
    flag.unlink()
    log.write_text("")
    proc = execute_here(script, tmp_path, ["--resume"])                      # the run with start 0, not the latest run
    assert f"continuing run {zero['run_id']}" in proc.stderr
    assert json.loads(proc.stdout) == {"total": 15, "iterations": 5, "converged": True}
    assert log.read_text().split() == ["2", "3", "4"]                        # iterations 1 and 2 were not run again
    zero, hundred = kept_runs(root)
    assert zero["status"] == "completed" and hundred["status"] == "failed" and len(kept_runs(root)) == 2
    assert not (hundred["dir"] / "outputs.json").exists()

    refused = execute_here(script, tmp_path, ["--resume", hundred["run_id"]], expect=1)     # other inputs: never
    assert "with different inputs, so it is not continued. It is kept as it is" in refused.stderr
    by_id = execute_here(script, tmp_path, ["--set", "start=100", "--resume", hundred["run_id"]])
    assert json.loads(by_id.stdout)["total"] == 115
    missing = execute_here(script, tmp_path, ["--resume", "no-such-run"], expect=1)
    assert "no run 'no-such-run'" in missing.stderr and zero["run_id"] in missing.stderr
    execute_here(script, tmp_path)                                           # a plain run is always a new run
    assert len(kept_runs(root)) == 3 and (root / "latest" / "outputs.json").exists()


@scripts
def test_a_run_from_before_runs_had_directories_is_still_continued(tmp_path):
    """After the upgrade, --resume did not see the run an earlier QWL had kept in .qwl/<name> itself."""
    shutil.copy(DATA / "flaky.py", tmp_path / "flaky.py")
    log, flag = tmp_path / "calls.log", tmp_path / "fail.flag"
    script = build(workload(tmp_path, FLAKY.format(log=str(log), flag=str(flag))), tmp_path)
    root = tmp_path / ".qwl" / "resumable"
    flag.write_text("x")
    proc = subprocess.run([sys.executable, str(script)], cwd=tmp_path, capture_output=True, text=True,
                          env=dict(os.environ, QWL_STATE_DIR=str(root), PYTHONWARNINGS="ignore"))
    assert proc.returncode != 0
    (root / "run.json").unlink()                         # as the earlier QWL left it: no record, no runs/
    assert {p.name for p in root.iterdir()} == {"events.jsonl", "fingerprint", "grow.loop.pkl", "grow.partial.pkl"}
    (root / "grow.partial.pkl").unlink()
    flag.unlink()
    log.write_text("")
    resumed = execute_here(script, tmp_path, ["--resume"])
    assert "continuing run resumable (kept in" in resumed.stderr and "by an earlier QWL" in resumed.stderr
    assert json.loads(resumed.stdout) == {"total": 15, "iterations": 5, "converged": True}
    assert log.read_text().split() == ["2", "3", "4"]                         # it went on where it had stopped
    assert (root / "outputs.json").exists() and not (root / "runs").exists()  # in place: it was that run
    execute_here(script, tmp_path)                                            # a new run goes beside it
    assert len(list((root / "runs").iterdir())) == 1 and (root / "outputs.json").exists()


def test_choosing_a_run_directory(tmp_path):
    """The rules 'qwl run' and the generated script share, on records written by hand."""
    from qwl import runs

    def made(status, fingerprint, **more):
        path = runs.run_new(tmp_path, "w")
        record = {"run_id": path.name, "status": status, "fingerprint": fingerprint,
                  "started": f"2026-01-01T00:00:{len(list((tmp_path / 'runs').iterdir())):02d}", **more}
        (path / "run.json").write_text(json.dumps(record))
        return path

    done, failed = made("completed", "aaa"), made("failed", "aaa")
    other = made("interrupted", "bbb")
    assert (tmp_path / "latest").resolve() == other.resolve()
    assert runs.run_open(tmp_path, "w", "aaa", resume=True)[0] == failed            # not the newest run: the newest of 'aaa'
    assert runs.run_open(tmp_path, "w", "aaa", only="t")[0] == failed               # one task: in the latest run of 'aaa'
    assert runs.run_open(tmp_path, "w", "aaa", resume=done.name)[0] == done
    with pytest.raises(runs.RunChoice, match="kept as it is"):
        runs.run_open(tmp_path, "w", "aaa", resume=other.name)
    assert runs.run_open(tmp_path, "w", "aaa", resume=other.name, force=True)[0] == other
    with pytest.raises(runs.RunChoice, match="no run of this workload with these inputs"):
        runs.run_open(tmp_path, "w", "ccc", resume=True)
    fresh, note = runs.run_open(tmp_path, "w", "ccc", only="t")                     # nothing of 'ccc' yet: a new run
    assert note is None and fresh not in (done, failed, other) and fresh.is_dir()
    # A process that died without a word left "running" behind: its run reads as interrupted, and can be continued.
    dead = made("running", "ddd", pid=2 ** 22 + 12345)
    assert runs.run_records(tmp_path)[0]["status"] == "interrupted"
    assert runs.run_open(tmp_path, "w", "ddd", resume=True)[0] == dead
    alive = made("running", "eee", pid=os.getpid())
    with pytest.raises(runs.RunChoice, match="still running"):
        runs.run_open(tmp_path, "w", "eee", resume=True)
    # A run that is waiting for a job at IBM is not silently doubled.
    waiting = made("waiting", "fff", waiting={"job_id": "d1abc"})
    with pytest.raises(runs.RunChoice, match="waiting for job d1abc.*--force"):
        runs.run_open(tmp_path, "w", "fff")
    beside, _ = runs.run_open(tmp_path, "w", "fff", force=True)
    assert beside != waiting and (waiting / "run.json").exists()
    # A run that an earlier QWL kept in the folder itself, before runs had directories, is still a run.
    old = tmp_path / "old"
    old.mkdir()
    (old / "fingerprint").write_text("ggg\n")
    (old / "events.jsonl").write_text(
        json.dumps({"time": "2025-01-01T00:00:00+00:00", "event": "run_started"}) + "\n"
        + json.dumps({"time": "2025-01-01T00:00:09+00:00", "event": "run_waiting", "task": "s", "job_id": "d9xyz"}) + "\n")
    assert runs.run_before(tmp_path) is None                              # this folder holds no such run
    before = runs.run_before(old)
    assert (before["run_id"], before["status"], before["fingerprint"], before["path"]) == ("old", "waiting", "ggg", str(old))
    with pytest.raises(runs.RunChoice, match="run old of this workload is waiting for job d9xyz"):
        runs.run_open(old, "old", "ggg")                                  # its job is not paid for a second time
    path, note = runs.run_open(old, "old", "ggg", resume=True)
    assert path == old and "kept in" in note and "by an earlier QWL" in note
    assert runs.run_open(old, "old", "ggg", resume="old")[0] == old       # and by its ID, the folder's name
    with pytest.raises(runs.RunChoice, match="no run of this workload with these inputs"):
        runs.run_open(old, "old", "hhh", resume=True)                     # another document: never
    assert runs.prune(old, keep=0) == [] and (old / "events.jsonl").exists()      # pruning leaves it alone
    (old / "events.jsonl").write_text(json.dumps({"time": "t", "event": "run_completed"}) + "\n")
    (old / "outputs.json").write_text("{}")
    assert runs.run_before(old)["status"] == "completed"
    assert "had already finished" in runs.run_open(old, "old", "ggg", resume=True)[1]
    assert runs.run_open(old, "old", "ggg")[0].parent == old / "runs"     # a plain run is a new run beside it
    # Pruning is asked for, never automatic; running and waiting runs stay.
    assert runs.prune(tmp_path) == []
    would = runs.prune(tmp_path, keep=1, dry_run=True)
    assert alive.name not in would and waiting.name not in would and done.name in would and len(list((tmp_path / "runs").iterdir())) == 8
    assert set(runs.prune(tmp_path, keep=1)) == set(would)
    assert alive.is_dir() and waiting.is_dir() and not done.exists()


@ideal
def test_runs_are_pruned_only_when_asked(tmp_path):
    path = workload(tmp_path, FLIP, "flip.qwl.yaml")
    for _ in range(3):
        assert qwl("run", path, "-q", cwd=tmp_path).returncode == 0
    root = tmp_path / ".qwl" / "flip"
    refused = qwl("runs", "prune", cwd=tmp_path)
    assert refused.returncode == 1 and "Nothing is removed without one of them" in refused.stderr
    assert "would remove" in qwl("runs", "prune", "--keep", 1, "--dry-run", cwd=tmp_path).stdout
    assert len(kept_runs(root)) == 3
    newest = kept_runs(root)[-1]["run_id"]
    assert qwl("runs", "prune", "flip", "--keep", 1, cwd=tmp_path).stdout.count("removed ") == 2
    assert [r["run_id"] for r in kept_runs(root)] == [newest]
    assert qwl("runs", "prune", "--older-than", "1d", cwd=tmp_path).stdout == ""
    assert "an age such as" in qwl("runs", "prune", "--older-than", "soon", cwd=tmp_path).stderr


FLAKY = """
qwl: "0.3"
name: resumable
tasks:
  grow:
    repeat:
      step:
        compute: {{python: 'flaky:step'}}
        args: {{total: "${{loop.state.total}}", index: "${{loop.index}}", log: {log!r}, fail_flag: {flag!r}}}
    max_iterations: 10
    state: {{total: 0}}
    update: {{total: "${{tasks.step.result.total}}"}}
    until: ${{tasks.step.result.done}}
outputs:
  total: ${{tasks.grow.state.total}}
  iterations: ${{tasks.grow.iterations}}
  converged: ${{tasks.grow.converged}}
"""


@scripts
def test_interrupted_repeat_resumes_at_the_failed_iteration(tmp_path):
    """Classical-only repeat: fail during iteration 3, resume, and check iterations 1-2 are not repeated."""
    shutil.copy(DATA / "flaky.py", tmp_path / "flaky.py")
    log, flag = tmp_path / "calls.log", tmp_path / "fail.flag"
    script = build(workload(tmp_path, FLAKY.format(log=str(log), flag=str(flag))), tmp_path)
    flag.write_text("x")
    proc = execute(script, tmp_path, expect=1)
    assert "simulated interruption" in proc.stderr and "Traceback" in proc.stderr     # full detail in a batch log
    brief = execute(script, tmp_path, expect=1, env={"QWL_BRIEF_ERRORS": "1"})
    assert "error: task grow: RuntimeError: simulated interruption" in brief.stderr and "Traceback" not in brief.stderr
    log.write_text("0\n1\n2\n")
    execute(script, tmp_path, expect=1)
    flag.unlink()
    log.write_text("0\n1\n2\n")
    execute(script, tmp_path, ["--resume"])
    assert log.read_text().split() == ["0", "1", "2", "2", "3", "4"]       # 0 and 1 were not run again
    assert outputs(tmp_path) == {"total": 15, "iterations": 5, "converged": True}


@scripts
def test_nested_repeats_run_and_resume(tmp_path):
    """An inner repeat restarts for every outer iteration; a resumed run redoes only the interrupted inner one."""
    (tmp_path / "nest.py").write_text(
        "import pathlib\n\n"
        "def step(outer, inner, acc, log, flag):\n"
        "    with open(log, 'a') as fh:\n"
        "        fh.write(f'{outer}.{inner}\\n')\n"
        "    if (outer, inner) == (1, 1) and pathlib.Path(flag).exists():\n"
        "        raise RuntimeError('stop here')\n"
        "    return acc + 10 * outer + inner\n\n"
        "def collect(seen, value):\n"
        "    return seen + [value]\n\n"
        "def same(a):\n"
        "    return a\n")
    log, flag = tmp_path / "calls.log", tmp_path / "fail.flag"
    text = f"""
qwl: "0.3"
name: nested
tasks:
  outer:
    repeat:
      inner:
        repeat:
          step:
            compute: {{python: 'nest:step'}}
            args: {{outer: "${{tasks.tick.result}}", inner: "${{loop.index}}", acc: "${{loop.state.acc}}",
                   log: {str(log)!r}, flag: {str(flag)!r}}}
        max_iterations: 3
        state: {{acc: 0}}
        update: {{acc: "${{tasks.step.result}}"}}
      tick:
        compute: {{python: 'nest:same'}}
        args: {{a: "${{loop.index}}"}}
      keep:
        compute: {{python: 'nest:collect'}}
        args: {{seen: "${{loop.state.seen}}", value: "${{tasks.inner.state.acc}}"}}
    max_iterations: 3
    state: {{seen: []}}
    update: {{seen: "${{tasks.keep.result}}"}}
outputs:
  seen: ${{tasks.outer.state.seen}}
  inner_iterations: ${{tasks.inner.iterations}}
  converged: ${{tasks.outer.converged}}
"""
    a = analyze(load(workload(tmp_path, text)))
    assert a.ok, a.errors
    assert [t["name"] for t in a.tasks["outer"]["tasks"]] == ["tick", "inner", "keep"]   # ordered by reference
    write(a, tmp_path / "build")
    script = tmp_path / "build" / "workload.py"
    execute(script, tmp_path)
    expected = {"seen": [0 + 1 + 2, 30 + 3, 60 + 3], "inner_iterations": 3, "converged": False}
    assert outputs(tmp_path) == expected
    assert log.read_text().split() == ["0.0", "0.1", "0.2", "1.0", "1.1", "1.2", "2.0", "2.1", "2.2"]
    log.unlink()
    flag.write_text("x")
    execute(script, tmp_path, expect=1)
    assert log.read_text().split() == ["0.0", "0.1", "0.2", "1.0", "1.1"]
    flag.unlink()
    log.unlink()
    execute(script, tmp_path, ["--resume"])
    assert log.read_text().split() == ["1.1", "1.2", "2.0", "2.1", "2.2"]    # outer 0 and inner 1.0 are kept
    assert outputs(tmp_path) == expected


def test_job_id_is_journalled_before_waiting_and_reattached_on_resume(tmp_path):
    """Stand-in job: exercises the generated journal and re-attach helpers of a cloud-targeted script."""
    if not have("qiskit_ibm_runtime"):
        pytest.skip("qiskit-ibm-runtime not installed")
    script = build("01-bell.qwl.yaml", tmp_path, backend="ibm_kingston")
    text = script.read_text()
    assert "job = _attach('readout', _loop, lambda job_id: _service().job(job_id)) or sampler.run(" in text
    assert text.index("_journal('readout', job, _loop)") < text.index("result = _used('readout', job, lambda: _result('readout', job), _loop)")
    mod = module(script, "generated_bell")
    mod.STATE_DIR = tmp_path / "state"

    class FakeJob:
        def job_id(self):
            return "d1abc"

    mod._journal("readout", FakeJob())
    assert json.loads((tmp_path / "state" / "readout.job.json").read_text())["job_id"] == "d1abc"
    fetched = []
    assert mod._attach("readout", None, fetched.append) is None and not fetched     # not resuming: submit normally
    mod.RESUME = True
    mod._attach("readout", None, fetched.append)
    assert fetched == ["d1abc"]                                                      # resuming: fetch, do not resubmit
    inside = {"index": 3, "path": [1]}
    assert mod._attach("readout", inside, fetched.append) is None                    # a different loop iteration
    mod._journal("readout", FakeJob(), inside)
    assert json.loads((tmp_path / "state" / "readout.job.json").read_text())["iteration"] == [1, 3]
    assert mod._attach("readout", {"index": 3, "path": [2]}, fetched.append) is None   # same index, other outer pass
    mod._attach("readout", inside, fetched.append)
    assert fetched == ["d1abc", "d1abc"]
    mod._journal("readout", FakeJob(), inside)                                       # what a resumed run does next
    events = [json.loads(line) for line in (tmp_path / "state" / "events.jsonl").read_text().splitlines()]
    assert [e["iteration"] for e in events if e["event"] == "job_submitted"] == [None, [1, 3]]   # one line per job


class _StandInService:
    """Stands in for IBM's service around a simulated device, so a script built for an IBM backend runs here whole:
    it submits to the device, and a job can be fetched again by its ID as from IBM."""

    def __init__(self, mod, queued):
        from qiskit_ibm_runtime.fake_provider import FakeManilaV2

        self.device, self.jobs, self.queued = FakeManilaV2(), {}, list(queued)
        journal = mod._journal

        def remember(name, job, loop=None):              # every submitted job passes here, as it would reach IBM
            self.jobs.setdefault(mod._job_id(job), job)
            journal(name, job, loop)

        mod._journal = remember
        mod._finished = lambda job: not self.queued.pop(0)   # scripted: is the job still in the queue this time?
        mod._service = lambda: self

    def backend(self, name, **options):
        return self.device

    def job(self, job_id):
        return self.jobs[job_id]


@device
def test_a_detached_run_submits_stops_and_collects_the_same_job_later(tmp_path, capsys, monkeypatch):
    """--detach on a script built for an IBM backend: no process waits on the queue, and nothing is submitted twice."""
    monkeypatch.setenv("QWL_QUIET", "1")
    script = build("01-bell.qwl.yaml", tmp_path, backend="ibm_kingston")
    assert "result = _used('readout', job, lambda: _result('readout', job), _loop)" in script.read_text()
    mod = module(script, "generated_detached")
    mod.STATE_DIR = tmp_path / "state"
    service = _StandInService(mod, queued=[True, True, False])

    mod.main(["--detach"])                                           # submit and stop
    first = json.loads(capsys.readouterr().out)
    job_id = first["waiting"]["job_id"]
    assert first["waiting"]["task"] == "readout" and first["waiting"]["backend"] == "fake_manila"
    assert list(service.jobs) == [job_id] and not (tmp_path / "state" / "outputs.json").exists()

    with pytest.raises(SystemExit, match=f"waiting for job {job_id}"):   # the same command again, --resume forgotten
        mod.main(["--detach"])
    assert list(service.jobs) == [job_id] and (tmp_path / "state" / "readout.job.json").exists()

    mod.main(["--resume", "--detach"])                               # asked again too early: still queued
    assert json.loads(capsys.readouterr().out)["waiting"]["job_id"] == job_id

    mod.main(["--resume", "--detach"])                               # finished: fetched by its ID, and the run ends
    histogram = json.loads(capsys.readouterr().out)["histogram"]
    assert sum(histogram.values()) == 1024 and max(histogram, key=histogram.get) in ("00", "11")
    assert list(service.jobs) == [job_id]                            # one job, three processes
    events = [json.loads(line) for line in (tmp_path / "state" / "events.jsonl").read_text().splitlines()]
    kinds = [e["event"] for e in events]
    assert kinds.count("job_submitted") == 1 and kinds.count("run_waiting") == 2 and kinds[-1] == "run_completed"
    assert "run_failed" not in kinds and "task_failed" not in kinds  # waiting is not a failure


@device
def test_a_detached_run_takes_its_jobs_one_at_a_time(tmp_path, capsys, monkeypatch):
    """Two jobs, the second needing the first: each step collects what finished and submits what comes next."""
    monkeypatch.setenv("QWL_QUIET", "1")
    text = BASE + ("  second: {sample: c, bind: {theta: 0.2}, shots: 64, needs: [s]}\n"
                   "outputs: {a: \"${tasks.s.counts}\", b: \"${tasks.second.counts}\"}\n")
    a = analyze(merge(yaml.safe_load(text), {"target": {"backend": "ibm_kingston"}}))
    assert a.ok, a.errors
    write(a, tmp_path / "build")
    mod = module(tmp_path / "build" / "workload.py", "generated_two_jobs")
    mod.STATE_DIR = tmp_path / "state"
    service = _StandInService(mod, queued=[True, False, True, False])

    mod.main(["--detach"])
    assert json.loads(capsys.readouterr().out)["waiting"]["task"] == "s" and len(service.jobs) == 1
    mod.main(["--resume", "--detach"])                               # s is done; second is submitted, and waited for
    assert json.loads(capsys.readouterr().out)["waiting"]["task"] == "second" and len(service.jobs) == 2
    mod.main(["--resume", "--detach"])
    out = json.loads(capsys.readouterr().out)
    assert sum(out["b"].values()) == 64 and len(service.jobs) == 2


def test_least_busy_records_the_machine_it_chose_and_keeps_it_on_resume(tmp_path):
    """Stand-in service: the generated script says which machine it picked, and a resumed run does not pick again."""
    if not have("qiskit_ibm_runtime"):
        pytest.skip("qiskit-ibm-runtime not installed")
    mod = module(build("01-bell.qwl.yaml", tmp_path, backend="least_busy"), "generated_least_busy")
    mod.STATE_DIR = tmp_path / "state"
    asked = []

    class Machine:
        def __init__(self, name):
            self.name = name

    class Service:
        quietest = "ibm_quiet"

        def least_busy(self, **filters):
            asked.append(("least_busy", filters))
            return Machine(self.quietest)

        def backend(self, name):
            asked.append(("backend", name))
            return Machine(name)

    mod._service = Service
    assert mod._backend().name == "ibm_quiet"
    assert asked == [("least_busy", {"operational": True, "simulator": False})]
    assert json.loads((tmp_path / "state" / "backend.json").read_text()) == {"backend": "ibm_quiet"}
    Service.quietest = "ibm_other"                                   # the queues moved while the job was waiting
    mod._backend.cache_clear()
    mod.RESUME = True
    assert mod._backend().name == "ibm_quiet" and asked[-1] == ("backend", "ibm_quiet")
    mod._backend.cache_clear()
    mod.RESUME = False                                               # a fresh run chooses afresh
    assert mod._backend().name == "ibm_other"
    events = [json.loads(line) for line in (tmp_path / "state" / "events.jsonl").read_text().splitlines()]
    assert [e["backend"] for e in events if e["event"] == "backend_selected"] == ["ibm_quiet", "ibm_quiet", "ibm_other"]


@device
def test_run_kitchen_sink(tmp_path):
    """Every circuit source, the remaining ops, derived circuits, defaults and execute binding."""
    from qiskit import QuantumCircuit, qpy

    work = tmp_path / "wl"
    shutil.copytree(DATA, work)
    qc = QuantumCircuit(2, name="fromqpy")
    qc.h(0)
    qc.cx(0, 1)
    qc.measure_all()
    with open(work / "c.qpy", "wb") as fh:
        qpy.dump(qc, fh)
    a = analyze(load(work / "kitchen-sink.qwl.yaml"))
    assert a.ok, a.errors
    assert a.order == ["seed", "s", "x"]
    write(a, tmp_path / "build")
    execute(tmp_path / "build" / "workload.py", tmp_path)
    out = outputs(tmp_path)
    qpy_counts, qasm_counts, lib_counts, misc_counts, derived_counts = out["counts"]
    assert set(qpy_counts) == set(qasm_counts) == set(derived_counts) == {"00", "11"}
    assert lib_counts == {"00": 200}                 # all-zero angles
    assert misc_counts == {"10": 200}                # while-loop drives bit 0 to 0; X sets bit 1
    assert out["shapes"] == [[4, 16, 2], [2, 16, 2], [2, 3, 16, 2]]


@device
def test_batch_mode_submits_a_layer_before_waiting(tmp_path):
    """Two independent sample tasks in batch mode: both are submitted before either result is collected."""
    text = BASE + ("  s2: {sample: c, bind: {theta: 0.2}}\ntarget: {simulator: aer, mode: batch}\n"
                   "outputs: {a: '${tasks.s.counts}', b: '${tasks.s2.counts}'}\n")
    script = build(workload(tmp_path, text), tmp_path)
    assert "yield  # submitted" in script.read_text()
    execute(script, tmp_path)
    events = [(e["event"], e.get("task")) for e in map(json.loads, (tmp_path / "state" / "events.jsonl").read_text().splitlines())]
    assert events == [("run_started", None), ("task_started", "s"), ("task_submitted", "s"),
                      ("task_started", "s2"), ("task_submitted", "s2"),
                      ("task_completed", "s"), ("task_completed", "s2"), ("run_completed", None)]
    job = workload(tmp_path, text.replace(", mode: batch", ""), "job.yaml")
    assert "yield  # submitted" not in build(job, tmp_path / "jobmode").read_text()   # job mode stays sequential


@device
def test_execute_counts_agree_with_sample(tmp_path):
    """An asymmetric two-register circuit: execute counts (plain and measurement-twirled) match sample's."""
    text = """
qwl: "0.3"
name: flips
target: {simulator: aer, seed: 5}
circuits:
  plain: &circuit
    qubits: 3
    clbits: {a: 2, b: 1}
    ops:
      - x: 0
      - h: 1
      - cx: [1, 2]
      - measure: {0: "a[0]", 1: "a[1]", 2: "b[0]"}
  twirled:
    <<: *circuit
    boxing: {enable_gates: true, enable_measures: true}
tasks:
  s: {sample: plain, shots: 200}
  x:
    execute:
      - plain
      - {circuit: twirled, randomizations: 3}
    shots: 200
  one: {execute: plain, shots: 50}
outputs:
  sample: ${tasks.s.counts}
  plain: ${tasks.x.counts[0]}
  twirled: ${tasks.x.counts[1]}
  single: ${tasks.one.counts}
"""
    execute(build(workload(tmp_path, text), tmp_path), tmp_path)
    out = outputs(tmp_path)
    assert set(out["sample"]) == set(out["plain"]) == set(out["single"]) == {"001", "111"}
    assert sum(out["single"].values()) == 50
    assert len(out["twirled"]) == 3 and all(set(h) == {"001", "111"} and sum(h.values()) == 200 for h in out["twirled"])


@scripts
def test_missing_program_is_found_before_anything_runs(tmp_path):
    text = """
qwl: "0.3"
name: preflight
tasks:
  first: {compute: {python: "json:dumps"}, args: {obj: 1}}
  solver: {launch: [no-such-solver-binary, "${tasks.first.result}"]}
  mpi: {launch: [python, --version], mpi: true, needs: [first]}
"""
    script = build(workload(tmp_path, text), tmp_path)
    proc = execute(script, tmp_path, expect=1)
    assert "program 'no-such-solver-binary' was not found" in proc.stderr
    assert "MPI launcher 'mpirun' was not found" in proc.stderr or shutil.which("mpirun")
    events = [json.loads(line)["event"] for line in (tmp_path / "state" / "events.jsonl").read_text().splitlines()]
    assert events == ["run_started", "run_failed"]                       # no task was started
    assert record(tmp_path)["status"] == "failed" and "cannot start" in record(tmp_path)["error"]


def test_outputs_are_strict_json(tmp_path):
    if not have("qiskit"):
        pytest.skip("qiskit not installed")
    mod = module(build("01-bell.qwl.yaml", tmp_path), "generated_bell_json")
    import numpy as np

    text = mod._dumps({"std": float("inf"), "values": np.array([1.0, np.nan]), "ok": 2})
    assert json.loads(text) == {"std": None, "values": [1.0, None], "ok": 2} and "Infinity" not in text and "NaN" not in text


def test_dry_run_usage_waits_for_ibm_to_finish_calculating_it(tmp_path, monkeypatch):
    """Stand-in job: usage is read from the job's metrics once its status is final, never as an early zero."""
    if not have("qiskit_ibm_runtime"):
        pytest.skip("qiskit-ibm-runtime not installed")
    script = build("01-bell.qwl.yaml", tmp_path, backend="ibm_kingston")
    text = script.read_text()
    assert "usage_estimation" not in text and "is_mock" in text
    assert "sampler.run(pubs, shots=1024, dry_run=_is_dry('readout'))" in text
    mod = module(script, "generated_bell_dry")
    calls = []

    class FakeJob:
        def job_id(self):
            return "dry1"

        def result(self):
            calls.append("result")
            return "random mock data"

        def metrics(self):                      # IBM reports usage as pending for a while after the job ends
            calls.append("metrics")
            if calls.count("metrics") < 3:
                return {"usage": {"status": "pending", "qpu_charge_time_seconds": 0, "value": 0}}
            return {"usage": {"status": "completed", "qpu_charge_time_seconds": 12.0, "value": 0.5}}

    monkeypatch.setattr(mod.time, "sleep", lambda seconds: calls.append("sleep"))
    assert mod._dry(FakeJob()) == {"dry_run": True, "job_id": "dry1", "usage_seconds": 12.0,
                                   "usage_resource_units": 0.5, "usage_status": "completed"}
    assert calls == ["result", "metrics", "sleep", "metrics", "sleep", "metrics"]    # waits for the final figure

    class NeverFinal(FakeJob):
        def metrics(self):
            return {"usage": {"status": "pending", "qpu_charge_time_seconds": 0, "value": 0}}

    monkeypatch.setattr(mod, "USAGE_WAIT", 0)
    late = mod._dry(NeverFinal())
    assert late["usage_status"] == "pending" and late["usage_seconds"] is None       # never a misleading zero
    from qwl.pretty import render as show

    assert "IBM has not finished calculating the usage yet" in show(
        {"dry_run": True, "estimated": {"readout": late}, "not_run": []})


def test_an_old_runtime_client_is_reported_before_anything_runs(tmp_path):
    if not have("qiskit_ibm_runtime"):
        pytest.skip("qiskit-ibm-runtime not installed")
    mod = module(build("01-bell.qwl.yaml", tmp_path, backend="ibm_kingston"), "generated_bell_needs")
    assert mod.NEEDS == {"numpy": "", "qiskit": ">=2.3", "qiskit-ibm-runtime": ">=0.51"}
    mod.NEEDS = {"qiskit-ibm-runtime": ">=99.0", "no-such-package-xyz": ">=1.0"}
    with pytest.raises(SystemExit) as stop:
        mod._preflight([])
    assert "is installed, and this script needs >=99.0" in str(stop.value) or "is not installed" in str(stop.value)
    assert "no-such-package-xyz is not installed (this script needs no-such-package-xyz>=1.0)" in str(stop.value)


@ideal
@sqd
def test_qwork_trial_circuit_gives_the_energy_qwork_reports(tmp_path):
    """Cross-check with the other implementation: QWork's own sampling circuit, run through QWL's one-shot
    pipeline, spans the same four states and gives the projected energy QWork documents (-2.22065556)."""
    shutil.copytree(EX / "lib", tmp_path / "lib")
    text = """
qwl: "0.3"
name: qwork-trial
target: {seed: 37}
circuits:
  trial:
    qubits: 3
    ops:
      - h: 0
      - cx: [0, 1]
      - cx: [0, 2]
      - ry(0.9): 0
      - measure_all
observables:
  hamiltonian: {python: "lib.ising:hamiltonian", args: {sites: 3, j: 1.0, h: 0.7}}
tasks:
  readout: {sample: trial, shots: 1024}
  bits:
    compute: {python: 'lib.ising:unique_bitstrings'}
    args: {samples: "${tasks.readout.samples}"}
  diagonalize:
    compute: {python: 'lib.ising:ground_energy'}
    args: {bitstrings: "${tasks.bits.result}", hamiltonian: "${observables.hamiltonian}"}
outputs:
  energy: ${tasks.diagonalize.result}
  states: ${tasks.readout.counts}
"""
    execute(build(workload(tmp_path, text), tmp_path), tmp_path)
    out = outputs(tmp_path)
    assert set(out["states"]) == {"000", "001", "110", "111"}
    assert abs(out["energy"] - (-2.2206555615733703)) < 1e-9


def test_preflight_checks_every_package_the_script_needs(tmp_path, monkeypatch):
    """Example 08 learns noise with qiskit-noise-learning, a package the script never imports by name (the
    runtime client does, inside NoiseLearnerV3). Without it, the run used to stop at the first task with
    MissingOptionalLibraryError; the preflight now says so before anything runs."""
    if not have("qiskit_ibm_runtime"):
        pytest.skip("qiskit-ibm-runtime not installed")
    from importlib import metadata

    mod = module(build("08-noise-learning.qwl.yaml", tmp_path, simulator="FakeManilaV2"), "generated_needs_08")
    real = metadata.version

    def version(name):
        if name == "qiskit-noise-learning":
            raise metadata.PackageNotFoundError(name)
        return real(name)

    monkeypatch.setattr(metadata, "version", version)
    with pytest.raises(SystemExit) as stop:
        mod._preflight(mod.ORDER)
    assert "qiskit-noise-learning is not installed" in str(stop.value)
    assert "pip install -r requirements.txt" in str(stop.value)


def test_the_runtime_client_in_ibms_managed_environment_is_accepted(tmp_path, monkeypatch):
    """IBM's managed environment has qiskit-ibm-runtime 0.51.0. Its primitives, options and every name a script
    uses are those of 0.52, so a script for a backend or a fake backend starts there; 0.50 is refused."""
    if not have("qiskit_ibm_runtime"):
        pytest.skip("qiskit-ibm-runtime not installed")
    from importlib import metadata

    real = metadata.version
    for n, kw in enumerate(({"backend": "ibm_kingston"}, {"simulator": "FakeManilaV2"})):
        mod = module(build("01-bell.qwl.yaml", tmp_path / str(n), **kw), f"generated_bell_051_{n}")
        for found, starts in (("0.51.0", True), ("0.50.0", False)):
            monkeypatch.setattr(metadata, "version",
                                lambda name, found=found: found if name == "qiskit-ibm-runtime" else real(name))
            if starts:
                mod._preflight(mod.ORDER)
            else:
                with pytest.raises(SystemExit, match="qiskit-ibm-runtime 0.50.0 is installed, and this script needs >=0.51"):
                    mod._preflight(mod.ORDER)
