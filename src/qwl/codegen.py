"""Lower an analysed workload to a standalone Qiskit Python script.

The script follows the map -> optimize -> execute -> post-process pattern, has
one function per task, and depends only on Qiskit packages, never on qwl.

Three kinds of target share this generator:

* ``ideal``  - Qiskit's reference primitives on an ideal simulator;
* ``device`` - the IBM primitives in local testing mode (a fake backend or Aer);
* ``cloud`` / ``qrmi`` - the IBM primitives on a QPU.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import pprint

from . import __version__, hosts, preflight, refs, runs, wheels
from .refs import emit, emit_number, find_refs, whole_ref
from .validate import QUANTUM, STAGE, Analysis, seconds

SUBMITTING = ("sample", "estimate", "execute", "learn_noise")


def _py(value, indent=4, width=96):
    """Readable literal for plain data (no references inside)."""
    return pprint.pformat(value, width=width, sort_dicts=False).replace("\n", "\n" + " " * indent)


def _has_ref(value):
    return bool(find_refs(value))


def _lit(value, indent=4):
    return emit(value) if _has_ref(value) else _py(value, indent)


class Gen:
    def __init__(self, a: Analysis, managed=False, approved=None, wheels=None, sources=None, qpu=None, approval=None):
        self.a, self.doc, self.managed = a, a.doc, managed
        self.qpu = qpu if managed else None         # the backend a managed workflow uses QPU time on
        self.approval = approval if managed else None   # and the approval code of the plan it was compiled with
        self.job_limit = None if managed else getattr(a, "job_limit", None)   # a run under a template: its bound
        self.metered = a.access == "cloud" and not managed      # jobs on an IBM backend record what IBM charged
        self.wheels = dict(wheels or {})            # wheel file -> SHA-256: what a managed workflow uploads
        self.sources = dict(sources or {})          # path -> SHA-256: the files uploaded beside its entrypoint
        self.approved = dict(approved or {})        # circuit -> hash of its canonical form, from an approved plan
        self.imports = {"import argparse", "import contextlib", "import datetime", "import functools", "import time",
                        "import hashlib", "import importlib", "import inspect", "import json", "import math", "import os",
                        "import pathlib", "import pickle", "import random", "import shutil", "import sys", "import numpy as np",
                        "import qiskit"}
        self.helpers = set()
        self.detachable = set()
        self.rt = self.doc.get("runtime") or {"type": "client"}
        self.target = self.doc["target"]
        self.sim = self.target.get("sim")
        self.ideal = a.access == "ideal"
        self.local = a.local
        self.mode = self.target.get("mode", "job")
        self.seed = self.target.get("seed")
        # Batch mode: independent tasks submit their jobs before any of them waits.
        self.batch = self.mode == "batch" and a.access in ("device", "cloud")
        self.commands = {}
        self.calls = []             # the Python callables the workload names, for the preflight
        fixed = self.target.get("backend") if not self.local else None
        refs.STATIC["backend_name"] = fixed if fixed and fixed != "least_busy" else None

    # ------------------------------------------------------------------ options
    def options(self, task):
        if self.ideal:
            return {}
        opts = dict(task.get("options") or {})
        if task["type"] in ("sample", "estimate", "execute", "learn_noise", "minimize"):
            if "max_execution_time" in self.target and "max_execution_time" not in opts:
                opts["max_execution_time"] = self.target["max_execution_time"]
        return opts

    # --------------------------------------------------------------------- bind
    def bind(self, entry, circuit_expr):
        """Code for the parameter values of one circuit: single values, sweeps and ranges."""
        spec = entry.get("bind")
        if spec is None:
            return "None"
        self.helpers.add("bind")
        if whole_ref(spec) is not None:
            return f"np.asarray({emit(spec)}, dtype=float)"
        items = []
        for k, v in spec.items():
            if isinstance(v, dict):
                args = [emit_number(v["from"]), emit_number(v["to"])]
                args.append(f"points={emit_number(v['points'])}" if "points" in v else f"step={emit_number(v['step'])}")
                if v.get("spacing") == "log":
                    args.append("log=True")
                items.append(f"{k!r}: _span({', '.join(args)})")
            else:
                items.append(f"{k!r}: {emit_number(v)}")
        grid = ", grid=True" if entry.get("sweep") == "grid" else ""
        return f"_bind({circuit_expr}, {{{', '.join(items)}}}{grid})"

    # ------------------------------------------------------- submit / recover
    def submit(self, t, call, fetch=None):
        """Lines that submit a job, record its ID before waiting, and honour dry runs and --resume."""
        name = t["name"]
        dry_ok = self.a.access in ("device", "cloud") and t["type"] != "invoke"
        if dry_ok:
            call = call[:-1] + ("" if call[:-1].endswith("(") else ", ") + f"dry_run=_is_dry({name!r}))"
        if fetch is None and self.a.access == "cloud":
            fetch = "lambda job_id: _service().job(job_id)"
        if self.a.access == "qrmi" and t["type"] in ("sample", "estimate", "execute"):
            self.helpers.add("qrmi_job")
            fetch = f"lambda job_id: _qrmi_job(job_id, {t['type']!r})"
            call = f"_keep({call})"
        L = []
        if self.job_limit and t["type"] != "invoke":         # under a template: no more jobs than it was held to
            self.helpers.add("limit")
            if fetch:
                self.helpers.add("journal")
                self.detachable.add(name)
                L += [f"job = _attach({name!r}, _loop, {fetch})", "if job is None:",
                      f"    _one_more_job({name!r})", f"    job = {call}"]
            else:
                L += [f"_one_more_job({name!r})", f"job = {call}"]
        elif fetch:
            self.helpers.add("journal")
            self.detachable.add(name)       # its job can be fetched again by ID, so nobody has to wait for it
            L.append(f"job = _attach({name!r}, _loop, {fetch}) or {call}")
        else:
            L.append(f"job = {call}")
        if not self.local or t["type"] == "invoke":
            self.helpers.add("journal")
            L.append(f"_journal({name!r}, job, _loop)")
        if self.batch and t["type"] in SUBMITTING:
            L.append("yield  # submitted: in batch mode the driver submits this layer's other jobs before anyone waits")
        if dry_ok:
            L += [f"if _is_dry({name!r}):", "    return _dry(job)"]
        return L

    def result(self, t):
        """The line that waits for a task's job; with --detach, a job that can be found again is not waited for.
        A job on an IBM backend, run from here, also records what IBM charged for it once its result is in."""
        name = t["name"]
        fetch = f"_result({name!r}, job)" if name in self.detachable else "job.result()"
        if self.metered and t["type"] != "invoke":
            self.helpers.add("usage")
            return f"result = _used({name!r}, job, lambda: {fetch}, _loop)"
        return f"result = {fetch}"

    # -------------------------------------------------------------------- tasks
    def task_fn(self, t):
        body = getattr(self, f"t_{t['type']}")(t)
        head = [f"def task_{t['name']}(S, mode, _loop=None):"]
        if t.get("description"):
            head.append(f"    {t['description']!r}")
        return head + ["    " + ln if ln else "" for ln in body]

    def _stage(self, t, default):
        return f"_stage({default!r}, {t['name']!r})"

    def _primitive(self, cls, t):
        opts = self.options(t)
        arg = f", options={_lit(opts, 8)}" if opts else ""
        if self.local and t["type"] in ("sample", "estimate", "execute", "learn_noise", "minimize"):
            arg = f", options=_seeded({_lit(opts, 8)}, {t['name']!r}, _loop)"     # a simulator: the run's seed
        return f"{cls}(mode=mode{arg})"

    def _sampler(self, t):
        if self.ideal:
            self.imports.add("from qiskit.primitives import BackendSamplerV2")
            return f"BackendSamplerV2(backend=mode, options={{'seed_simulator': _sim_seed({t['name']!r}, _loop)}})"
        self.use_primitive("Sampler")
        return self._primitive("Sampler", t)

    def _estimator(self, t):
        if self.ideal:
            self.imports.add("from qiskit.primitives import StatevectorEstimator")
            return f"StatevectorEstimator(seed=_sim_seed({t['name']!r}, _loop))"
        self.use_primitive("Estimator")
        made = self._primitive("Estimator", t)
        if self.local:                      # a device simulator: a large machine is simulated with matrix product states
            self.helpers.add("wide")
            made = made.replace("Estimator(mode=mode", "Estimator(mode=_wide(mode)", 1)
        return made

    def _rzz(self, t, primitive):
        """With fractional gates, fold parameterised rzz angles into the range the hardware accepts."""
        entries = t.get("pubs") or []
        if not (self.target.get("use_fractional_gates") and self.a.access == "cloud"):
            return []
        if any(self.a.circuits[p["circuit"]].dynamic for p in entries):
            return []
        self.imports.add("from qiskit_ibm_runtime.transpiler.passes.basis.fold_rzz_angle import convert_to_rzz_valid_pub")
        return [f"pubs = [convert_to_rzz_valid_pub({primitive}, pub) for pub in pubs]"]

    def t_sample(self, t):
        self.helpers.add("counts")
        L = [self._stage(t, "optimize"), "pubs = ["]
        for pub in t["pubs"]:
            c = f"_isa({pub['circuit']!r})"
            b = self.bind(pub, c)
            L.append(f"    ({c},)," if b == "None" else f"    ({c}, {b}),")
        L += ["]", self._stage(t, "execute"), f"sampler = {self._sampler(t)}"]
        L += self._rzz(t, "sampler")
        kw = f", shots={emit(t['shots'])}" if "shots" in t else ""
        L += self.submit(t, f"sampler.run(pubs{kw})")
        pick = "[0]" if t["single"] else ""
        L += [self.result(t),
              "samples = [pub.join_data() for pub in result]",
              "registers = [dict(pub.data.items()) for pub in result]",
              f"return {{'result': result, 'job_id': _job_id(job), 'samples': samples{pick},",
              f"        'counts': [_counts(s) for s in samples]{pick}, 'registers': registers{pick}}}"]
        return L

    def t_estimate(self, t):
        self.helpers |= {"obs", "by_name"}
        if self.ideal:
            self.helpers.add("bare")
        L = [self._stage(t, "optimize"), "pubs = []", f"names = {[p['observables'] for p in t['pubs']]!r}"]
        for i, pub in enumerate(t["pubs"]):
            name = pub["circuit"]
            c = f"_bare({name!r})" if self.ideal else f"_isa({name!r})"
            layout = "None" if self.ideal else f"{c}.layout"
            L.append(f"values = {self.bind(pub, c)}")
            L.append(f"observables = _obs_column(names[{i}], {layout}, values)")
            L.append(f"pubs.append(({c}, observables) if values is None else ({c}, observables, values))")
        L += [self._stage(t, "execute"), f"estimator = {self._estimator(t)}"]
        L += self._rzz(t, "estimator")
        kw = f", precision={emit(t['precision'])}" if "precision" in t and not self.ideal else ""
        L += self.submit(t, f"estimator.run(pubs{kw})")
        pick = "[0]" if t["single"] else ""
        L += [self.result(t),
              "values = [_by_name(n, pub.data.evs) for n, pub in zip(names, result)]",
              "std_errors = [_by_name(n, pub.data.stds) for n, pub in zip(names, result)]",
              f"return {{'result': result, 'job_id': _job_id(job), 'values': values{pick}, 'std_errors': std_errors{pick}}}"]
        return L

    def t_execute(self, t):
        self.use_primitive("Executor")
        self.imports.add("from samplomatic.quantum_program import QuantumProgram")
        args = [f"shots={emit(t['shots'])}"]
        if "noise_maps" in t:
            args.append(f"noise_maps={emit(t['noise_maps'])}")
        if "meas_level" in t:
            args.append(f"meas_level={t['meas_level']!r}")
        L = [self._stage(t, "optimize"), f"program = QuantumProgram({', '.join(args)})"]
        for item in t["items"]:
            name = item["circuit"]
            info = self.a.circuits[name]
            kind = item.get("as", "auto")
            samplex = kind == "samplex" or (kind == "auto" and info.boxed)
            chunk = f", chunk_size={emit(item['chunk_size'])}" if "chunk_size" in item else ""
            if not samplex:
                b = self.bind(item, f"_isa({name!r})")
                arg = f", circuit_arguments={b}" if b != "None" else ""
                L.append(f"program.append_circuit_item(_isa({name!r}){arg}{chunk})")
                continue
            self.helpers.add("samplex")
            L.append(f"template, samplex = _samplex({name!r})")
            parts = [f"{k!r}: {emit(v)}" for k, v in (item.get("samplex_arguments") or {}).items()]
            b = self.bind(item, f"_boxed({name!r})")
            if b != "None":
                parts.append(f"'parameter_values': {b}")
            sa = f", samplex_arguments=_samplex_args(samplex, {{{', '.join(parts)}}})" if parts else ""
            shape = ""
            if "randomizations" in item:
                shape = f", shape=({emit(item['randomizations'])},)"
            elif "shape" in item:
                shape = f", shape={tuple(item['shape'])!r}"
            L.append(f"program.append_samplex_item(template, samplex=samplex{sa}{shape}{chunk})")
        L += [self._stage(t, "execute"), f"executor = {self._primitive('Executor', t)}"]
        L += self.submit(t, "executor.run(program)")
        self.helpers |= {"counts", "item_counts"}
        circuits = [item["circuit"] for item in t["items"]]
        pick = "[0]" if t["single"] else ""
        if t.get("meas_level", "classified") == "classified":
            counts = f"[_item_counts(data, _isa(name)) for data, name in zip(result, {circuits!r})]{pick}"
        else:
            counts = "None  # IQ data: read it from result[i][<register>]"
        L += [self.result(t), f"counts = {counts}",
              "return {'result': result, 'counts': counts, 'job_id': _job_id(job)}"]
        return L

    def t_learn_noise(self, t):
        if t.get("implementation", "client") == "client":
            self.imports.add("from qiskit_ibm_runtime.executor_noise_learner import NoiseLearnerV3")
        else:
            self.imports.add("from qiskit_ibm_runtime.noise_learner_v3 import NoiseLearnerV3")
        self.imports |= {"import samplomatic", "import samplomatic.utils"}
        L = [self._stage(t, "optimize"),
             f"instructions = [inst for name in {t['circuits']!r} for inst in _boxed(name).data]",
             "boxes = [inst for inst in samplomatic.utils.find_unique_box_instructions(instructions)",
             "         if samplomatic.utils.get_annotation(inst.operation, samplomatic.InjectNoise) is not None]",
             "if not boxes:",
             "    raise RuntimeError(" + repr(f"task {t['name']}: no box carries an inject_noise annotation") + ")",
             self._stage(t, "execute"),
             f"learner = {self._primitive('NoiseLearnerV3', t)}"]
        L += self.submit(t, "learner.run(boxes)")
        L += [self.result(t),
              "refs = [samplomatic.utils.get_annotation(inst.operation, samplomatic.InjectNoise).ref for inst in boxes]",
              "return {'result': result, 'job_id': _job_id(job),",
              "        'noise_maps': dict(zip(refs, result.to_pauli_lindblad_maps()))}"]
        return L

    def t_calibrate(self, t):
        self.imports.add("from qiskit_ibm_runtime import Calibrator")
        self.helpers.add("journal")
        L = [self._stage(t, "execute")]
        if self.job_limit:
            self.helpers.add("limit")
            L.append(f"_one_more_job({t['name']!r})")
        L += [f"job = {self._primitive('Calibrator', t)}.run()", f"_journal({t['name']!r}, job, _loop)",
              "job.wait_for_final_state()"]
        if self.metered:
            self.helpers.add("usage")
            L.append(f"_charged({t['name']!r}, job, _loop)")
        return L + ["return {'job_id': _job_id(job)}"]

    def t_invoke(self, t):
        cls = "ManagedWorkflowClient" if t["service"] == "managed_workflow" else "QiskitFunctionsCatalog"
        self.imports.add(f"from qiskit_ibm_catalog import {cls}")
        kw = self.account_kwargs(("name", "channel", "instance", "token"))
        L = [self._stage(t, "execute"), f"client = {cls}({kw})", "",
             "def submit():",
             f"    function = client.load({t['function']!r})",
             "    if function is None:",
             "        raise RuntimeError(" + repr(f"task {t['name']}: '{t['function']}' was not found for this account") + ")",
             "    return function.run("]
        L += [f"        {k}={emit(v)}," for k, v in t["args"].items()]
        L += ["    )", ""]
        L += self.submit(t, "submit()", fetch="client.job")
        L += [self.result(t), "return {'result': result, 'job_id': _job_id(job)}"]
        return L

    def t_compute(self, t):
        self.calls.append({"where": f"tasks.{t['name']}", "what": "compute", "ref": t["call"],
                           "args": sorted(t["args"]), "task": t["name"]})
        L = [self._stage(t, "post_process"), f"result = _function({t['call']!r})("]
        L += [f"    {k}={emit(v)}," for k, v in t["args"].items()]
        if "seed" not in t["args"]:         # a function that takes 'seed' follows the run's seed, unless one is written
            L.append(f"    **_seed_argument(_function({t['call']!r}), {t['name']!r}, _loop),")
        L += [")", "return {'result': result}"]
        return L

    def t_launch(self, t):
        self.imports.add("import subprocess")
        self.helpers.add("files")
        L = [self._stage(t, "post_process"), f"_dir = _task_dir({t['name']!r})"]
        for fname, value in (t.get("files") or {}).items():
            L.append(f"_write_file(_dir / {fname!r}, {emit(value)})")
        L.append(f"argv = [{', '.join(f'str({emit(x)})' if whole_ref(x) is not None else emit(x) for x in t['run'])}]")
        self.commands[t["name"]] = {"program": None if _has_ref(t["run"][0]) else t["run"][0], "launcher": None}
        if t.get("mpi"):
            self.imports.add("import shlex")
            n = (t.get("resources") or {}).get("mpi_tasks", 1)
            slurm = self.a.runtime == "slurm"
            launcher = self.rt.get("mpi_launcher", "srun --kill-on-bad-exit=1" if slurm else "mpirun")
            if "stdin" in t and slurm and "mpi_launcher" not in self.rt:
                launcher += " --input=0"          # only rank 0 reads standard input
            self.commands[t["name"]]["launcher"] = launcher
            L.append(f"argv = shlex.split(os.environ.get('QWL_MPI_LAUNCHER', {launcher!r})) + ['-n', '{n}'] + argv")
        env = t.get("env")
        L.append(f"env = dict(os.environ, **{emit(env)})" if env else "env = dict(os.environ)")
        cap = t.get("capture", "none")
        extra = ""
        if "stdin" in t:
            extra += f", input=json.dumps({emit(t['stdin'])}, default=_jsonable)"
        if "timeout" in t:
            extra += f", timeout={seconds(t['timeout'])}"
        if cap != "none":
            extra = ", stdout=subprocess.PIPE" + extra      # stderr stays visible in the log
        L.append(f"proc = subprocess.run(argv, env=env, cwd=BASE, check=True, text=True{extra})")
        L.append({"json": "return {'result': json.loads(proc.stdout)}", "text": "return {'result': proc.stdout}",
                  "none": "return {'result': {'returncode': proc.returncode}}"}[cap])
        return L

    def t_minimize(self, t):
        self.imports.add("import scipy.optimize")
        c, o = t["circuit"], t["observable"]
        if self.ideal:
            self.helpers.add("bare")
        circuit = f"_bare({c!r})" if self.ideal else f"_isa({c!r})"
        observable = f"_observable({o!r})" if self.ideal else f"_observable({o!r}).apply_layout(circuit.layout)"
        init = t["initial"]
        if isinstance(init, dict):
            r = init["random"]
            rng = repr(r["seed"]) if "seed" in r else f"_seed_for({t['name']!r}, _loop)"
            x0 = (f"np.random.default_rng({rng}).uniform({emit_number(r.get('low', '-pi'))}, "
                  f"{emit_number(r.get('high', 'pi'))}, circuit.num_parameters)")
        else:
            x0 = f"np.asarray({emit_number(init)}, dtype=float)"
        opt = t.get("optimizer") or {}
        kw = [f"method={opt.get('method', 'COBYLA')!r}"]
        if "tolerance" in opt:
            kw.append(f"tol={opt['tolerance']!r}")
        options = dict(opt.get("options") or {})
        if "max_iterations" in opt:
            options.setdefault("maxiter", opt["max_iterations"])
        if options:
            kw.append(f"options={_py(options, 8)}")
        prec = f", precision={emit(t['precision'])}" if "precision" in t and not self.ideal else ""
        self.helpers.add("minimize")
        fetch = "None"                      # how a job that was submitted and not collected is found again by its ID
        if self.a.access == "cloud":
            fetch = "lambda job_id: _service().job(job_id)"
        elif self.a.access == "qrmi":
            self.helpers.add("qrmi_job")
            fetch = "lambda job_id: _qrmi_job(job_id, 'estimate')"
        run = f"estimator.run([(circuit, [observable], [x])]{prec})"
        if self.a.access == "qrmi":
            run = f"_keep({run})"
        if self.metered:                    # each evaluation's job records what IBM charged for it
            self.helpers.add("usage")
            fetch = f"lambda job_id: _Metered({t['name']!r}, _service().job(job_id), _loop)"
            run = f"_Metered({t['name']!r}, {run}, _loop)"
        if self.job_limit:
            self.helpers.add("limit")
            run = f"(_one_more_job({t['name']!r}), {run})[1]"
        return [self._stage(t, "optimize"),
                f"circuit = {circuit}",
                f"observable = {observable}",
                f"estimator = {self._estimator(t)}",
                f"if _is_dry({t['name']!r}):",
                "    return {'dry_run': True, 'skipped': True}  # an optimisation cannot be priced without running it",
                "# Every evaluation is recorded as it completes. A run that is continued starts the optimiser again from",
                "# the same point and answers it from the record, so nothing that was evaluated is evaluated (or paid",
                "# for) twice.",
                f"evaluations = _Evaluations({t['name']!r}, _loop, {fetch})",
                "",
                "def cost(x):",
                f"    return evaluations.value(x, lambda x: {run})",
                "",
                self._stage(t, "execute"),
                f"x0 = {x0}",
                f"res = scipy.optimize.minimize(cost, x0, {', '.join(kw)})",
                "evaluations.finished()",
                "return {'parameters': [float(v) for v in res.x], 'value': float(res.fun),",
                "        'evaluations': int(res.nfev), 'history': evaluations.history}"]

    def t_repeat(self, t):
        self.helpers.add("loop")
        children = [x["name"] for x in t["tasks"]]
        inside = self.a.descendants(t["name"])
        L = [f"_loop, _done = _restore({t['name']!r}, S, {_lit(t.get('state') or {}, 8)}, _loop)",
             f"while not _done and _loop['index'] + 1 < {emit(t['max_iterations'])}:",
             "    _loop['index'] += 1",
             "    _log(" + repr(f"repeat {t['name']}: iteration ") + " + str(_loop['index'] + 1))"]
        L += [f"    S[{n!r}] = _inner({t['name']!r}, {[n] + self.a.descendants(n)!r}, S, mode, _loop)" for n in children]
        L += [f"    if any(S[n].get('dry_run') for n in {children!r}):",
              "        return {'dry_run': True, 'partial': True}  # a dry run stops after one iteration's submissions"]
        if t.get("update"):
            items = ", ".join(f"{k!r}: {emit(v)}" for k, v in t["update"].items())
            L.append(f"    _loop['state'].update({{{items}}})")
        until = t.get("until")
        if until is None:
            L.append("    _done = False")
        elif isinstance(until, str):
            L.append(f"    _done = bool({emit(until)})")
        elif "change_in" in until:
            L.append(f"    _done = _settled(_loop, {emit(until['change_in'])}, {emit(until['below'])})")
        else:
            op = next(k for k in until if k != "value")
            L.append(f"    _done = _compare({emit(until['value'])}, {op!r}, {emit(until[op])})")
        L.append(f"    _checkpoint({t['name']!r}, _loop, S, _done, {inside!r})")
        L.append("return {'iterations': _loop['index'] + 1, 'state': dict(_loop['state']), 'converged': _done}")
        return L

    # ------------------------------------------------------------------ account
    def account_kwargs(self, allowed):
        acc = self.target.get("account") or {}
        parts = [f"{k}={acc[k]!r}" for k in ("name", "channel", "instance", "region", "plans_preference", "tags")
                 if k in acc and k in allowed]
        if "token_env" in acc and "token" in allowed:
            parts.append(f"token=os.environ[{acc['token_env']!r}]")
        return ", ".join(parts)

    def use_primitive(self, cls):
        if self.a.access == "qrmi":
            src = {"Sampler": "ExecutorSampler as Sampler", "Estimator": "ExecutorEstimator as Estimator",
                   "Executor": "Executor"}[cls]
            self.imports.add(f"from qrmi.primitives.ibm import {src}")
        else:
            self.imports.add(f"from qiskit_ibm_runtime import {cls}")

    # ------------------------------------------------------------------- target
    def target_code(self):
        t, L = self.target, []
        frac = bool(t.get("use_fractional_gates"))
        if self.local:
            L += ["@functools.cache", "def _backend():"]
            kind = self.sim["kind"]
            if kind == "fake":
                cls = self.sim["fake"]
                L += [f'    """A device simulator: {cls} carries a real coupling map and noise model."""',
                      f"    from qiskit_ibm_runtime.fake_provider import {cls}", f"    return {cls}()"]
            else:
                L.append('    """The ideal simulator: no noise, no account. Name a backend to use an IBM QPU."""'
                         if kind == "ideal" else '    """A device simulator on Aer, driven by the IBM primitives."""')
                L.append("    from qiskit_aer import AerSimulator")
                if kind == "aer":   # the gate set of current IBM processors, so compilation behaves as on a QPU
                    args = {"basis_gates": ["cz", "rz", "sx", "x", "id"], **self.sim["aer"]}
                    L.append(f"    return AerSimulator(**{_py(args, 8)})")
                else:
                    L.append("    return AerSimulator()")
            return L
        if self.a.access == "qrmi":
            name = (self.rt.get("qpu") or [t.get("backend")])[0]
            L += ["@functools.cache", "def _resource():",
                  '    """The QPU this job was given, as QRMI presents it."""',
                  "    from qrmi.primitives import QRMIService",
                  "    try:",
                  f"        resource = QRMIService().resource({name!r})",
                  "    except Exception as exc:  # QRMI raises when the job was given no QPU at all",
                  f"        raise RuntimeError(f'QRMI has no resource for this job ({{exc}}); check the --qpu request '",
                  "                           'and the site qrmi_config.json') from exc",
                  "    if resource is None:",
                  f"        raise RuntimeError('QRMI resource {name} is not available to this job; '",
                  "                           'check the --qpu request and the site qrmi_config.json')",
                  "    if STATE_DIR is not None:",
                  "        STATE_DIR.mkdir(parents=True, exist_ok=True)",
                  f"        _atomic(STATE_DIR / 'backend.json', json.dumps({{'backend': {name!r}}}).encode())",
                  "    return resource",
                  "", "",
                  "@functools.cache", "def _backend():",
                  "    from qrmi.primitives.ibm import get_backend",
                  f"    return get_backend(_resource(), use_fractional_gates={frac})"]
            return L
        L += ["@functools.cache", "def _service():"]
        if self.managed:
            L += ["    from qiskit_serverless import get_runtime_service", "    return get_runtime_service()"]
        else:
            kw = self.account_kwargs(("name", "channel", "instance", "region", "plans_preference", "tags", "token"))
            L += ["    from qiskit_ibm_runtime import IBMQuantumComputeService",
                  f"    return IBMQuantumComputeService({kw})"]
        L += ["", "", "@functools.cache", "def _backend():"]
        if t.get("backend") == "least_busy":
            kw = ["operational=True", "simulator=False"]
            if "min_qubits" in t:
                kw.insert(0, f"min_num_qubits={t['min_qubits']}")
            if frac:
                kw.append("use_fractional_gates=True")
            again = ", use_fractional_gates=True" if frac else ""
            L += ["    chosen = (STATE_DIR or STATE_ROOT) / 'backend.json'",
                  "    if RESUME and chosen.exists():  # a resumed run stays on the machine it chose the first time",
                  f"        backend = _service().backend(json.loads(chosen.read_text())['backend']{again})",
                  "    else:",
                  f"        backend = _service().least_busy({', '.join(kw)})"]
        else:
            kw = [repr(t["backend"])]
            if frac:
                kw.append("use_fractional_gates=True")
            if t.get("calibration_id"):
                kw.append(f"calibration_id={t['calibration_id']!r}")
            L.append(f"    backend = _service().backend({', '.join(kw)})")
        L += ["    _log(f'backend: {backend.name}')",
              "    if STATE_DIR is not None:  # inside a run: the record says which machine it is on",
              "        STATE_DIR.mkdir(parents=True, exist_ok=True)",
              "        _atomic(STATE_DIR / 'backend.json', json.dumps({'backend': backend.name}).encode())",
              "        _event('backend_selected', backend=backend.name)",
              "    if getattr(backend, 'is_mock', False):  # a mock device returns random data",
              "        global DRY_RUN",
              "        DRY_RUN = True",
              "        _log('mock device: every quantum task runs as a dry run')",
              "    return backend"]
        return L

    def mode_code(self):
        L = ["@contextlib.contextmanager", "def _mode():",
             '    """Execution mode shared by the quantum tasks of one process."""']
        if self.mode == "job" or self.ideal or self.a.access == "qrmi":
            L.append("    yield _backend()")
            return L
        cls = "Batch" if self.mode == "batch" else "Session"
        mt = f", max_time={seconds(self.target['max_time'])}" if "max_time" in self.target else ""
        L.append(f"    from qiskit_ibm_runtime import {cls}")
        if not self.metered:
            return L + [f"    with {cls}(backend=_backend(){mt}) as mode:", "        yield mode"]
        self.helpers.add("usage")           # once it has closed, what IBM charged for the session is recorded
        return L + [f"    session = {cls}(backend=_backend(){mt})",
                    "    try:",
                    "        with session as mode:",
                    "            yield mode",
                    "    except BaseException as exc:",
                    "        if type(exc).__name__ != '_Waiting':   # --detach stopped at a queued job: not the end",
                    "            _session_charged(session)",
                    "        raise",
                    "    _session_charged(session)"]

    # ---------------------------------------------------------------------- map
    def map_code(self):
        a, L = self.a, []
        default_tp = self.target.get("transpile") or {}
        tp, boxing = {}, {}
        for name, info in a.circuits.items():
            self.imports |= info.imports
            self.calls += info.calls
            spec = self.doc["circuits"][name]
            L += [f"def _build_{name}():"]
            if spec.get("description"):
                L.append(f"    {spec['description']!r}")
            L += ["    " + ln for ln in info.body] + ["    return qc", "", ""]
            tp[name] = {**default_tp, **(spec.get("transpile") or {})}
            if spec.get("boxing") and not self.ideal:
                boxing[name] = spec["boxing"]
            if info.source == "qasm_file":
                self.helpers.add("qasm")
        L += [f"_BUILDERS = {{{', '.join(f'{n!r}: _build_{n}' for n in a.circuits)}}}",
              f"_TRANSPILE = {_py(tp)}"]
        if boxing:
            L.append(f"_BOXING = {_py(boxing)}")
        L += ["", "",
              "@functools.cache", "def _saved_circuits():",
              '    """The circuits a plan built and saved, when this run was approved from one: {name: circuit}, or None."""',
              "    path, want = os.environ.get('QWL_CIRCUITS'), os.environ.get('QWL_CIRCUITS_SHA256')",
              "    kept = STATE_DIR / 'circuits.pkl' if STATE_DIR is not None else None",
              "    if not path and RESUME and kept is not None and kept.exists():",
              "        path, want = kept, None  # a run that is continued keeps the circuits it started with",
              "    if not path:",
              "        return None",
              "    data = pathlib.Path(path).read_bytes()",
              "    if want and hashlib.sha256(data).hexdigest() != want:",
              "        raise SystemExit(f'{path} is not the file of circuits that was approved for this run: it has '",
              "                         'changed since the plan was made. Plan again, and approve the new plan.')",
              "    if kept is not None and pathlib.Path(path) != kept:",
              "        kept.parent.mkdir(parents=True, exist_ok=True)",
              "        _atomic(kept, data)  # the run's own copy: part of its record, and what --resume uses",
              "    return pickle.loads(data)", "", "",
              "@functools.cache", "def _circuit(name):",
              '    """The circuit as written (map stage): built here, or the one a plan built when the run was approved."""',
              "    saved = _saved_circuits()",
              "    return saved[name] if saved is not None else _BUILDERS[name]()", "", "",
              "@functools.cache", "def _isa(name):",
              '    """The circuit compiled for the target (optimize stage)."""',
              "    options = dict(_TRANSPILE[name])",
              "    if options.pop('skip', False):",
              "        return _circuit(name)",
              "    if SEED is not None:",
              "        options.setdefault('seed_transpiler', SEED)",
              "    from qiskit.transpiler import generate_preset_pass_manager",
              "    return generate_preset_pass_manager(backend=_backend(), **options).run(_circuit(name))", "", ""]
        if not self.ideal and (boxing or any(i.boxed for i in a.circuits.values())):
            L += ["@functools.cache", "def _boxed(name):",
                  '    """The ISA circuit with samplomatic boxes, when the workload asks for boxing."""']
            if boxing:
                L += ["    if name in _BOXING:",
                      "        from samplomatic.transpiler import generate_boxing_pass_manager",
                      "        return generate_boxing_pass_manager(**_BOXING[name]).run(_isa(name))"]
            L += ["    return _isa(name)", "", ""]
        obs = self.doc.get("observables") or {}
        if obs:
            self.imports.add("from qiskit.quantum_info import SparsePauliOp")
            L += ["@functools.cache", "def _observable(name):"]
            for name, spec in obs.items():
                L.append(f"    if name == {name!r}:")
                if "paulis" in spec:
                    terms = ", ".join(f"({k!r}, {emit(v)})" for k, v in spec["paulis"].items())
                    L.append(f"        return SparsePauliOp.from_list([{terms}])")
                elif "sparse" in spec:
                    terms = ", ".join(f"({t[0]!r}, {t[1]!r}, {emit(t[2])})" for t in spec["sparse"])
                    L.append(f"        return SparsePauliOp.from_sparse_list([{terms}], num_qubits={emit(spec['num_qubits'])})")
                elif "file" in spec:
                    L += [f"        with open(_path({spec['file']!r}), encoding='utf-8') as fh:",
                          "            data = json.load(fh)",
                          "        return SparsePauliOp.from_sparse_list([tuple(term) for term in data['terms']],",
                          "                                              num_qubits=data['num_qubits'])"]
                else:
                    self.calls.append({"where": f"observables.{name}", "what": "python", "ref": spec["python"],
                                       "args": sorted(spec.get("args") or {})})
                    kwargs = ", ".join(f"{k}={emit(v)}" for k, v in (spec.get("args") or {}).items())
                    L.append(f"        return _function({spec['python']!r})({kwargs})")
            L += ["    raise KeyError(name)", "", ""]
        return L

    HELPERS = {
        "qasm": '''
def _load_qasm(path):
    """Load an OpenQASM file, choosing the importer from the version header."""
    text = pathlib.Path(path).read_text()
    if "OPENQASM 2" in text.split(";", 1)[0]:
        return qiskit.QuantumCircuit.from_qasm_str(text)
    from qiskit import qasm3
    return qasm3.loads(text)
''',
        "bind": '''
def _span(start, stop, points=None, step=None, log=False):
    """A range of values from ``start`` to ``stop``, both ends included."""
    if step is not None:
        return start + step * np.arange(int(np.floor((stop - start) / step + 1e-9)) + 1)
    return np.geomspace(start, stop, int(points)) if log else np.linspace(start, stop, int(points))


def _bind(circuit, spec, grid=False):
    """Named parameter values -> one table with a row of values per sweep point.

    Keys name a parameter or a whole parameter vector. Swept parameters advance
    together, point by point; with ``grid`` each swept parameter gets an axis of
    its own, in the order written, so every combination is run.
    """
    params = list(circuit.parameters)
    given = {}
    for key, value in spec.items():
        value = np.asarray(value, dtype=float)
        scalar = [p for p in params if p.name == key]
        vector = sorted((p for p in params if getattr(p, "vector", None) is not None and p.vector.name == key),
                        key=lambda p: p.index)
        if scalar:
            given[key] = (scalar, value[..., None])
        elif vector:
            if value.shape[-1:] != (len(vector),):
                raise ValueError(f"bind '{key}': a value has {len(vector)} numbers, one per element of the vector")
            given[key] = (vector, value)
        else:
            raise KeyError(f"bind '{key}': circuit '{circuit.name}' has no such parameter")
    missing = [p.name for p in params if not any(p in ps for ps, _ in given.values())]
    if missing:
        raise KeyError(f"circuit '{circuit.name}': no values bound for {missing}")
    swept = [key for key, (_, value) in given.items() if value.ndim > 1]
    if grid:
        for axis, key in enumerate(swept):
            ps, value = given[key]
            if value.ndim != 2:
                raise ValueError(f"bind '{key}': with 'sweep: grid' a swept parameter is one flat list of values")
            given[key] = (ps, value.reshape((1,) * axis + (len(value),) + (1,) * (len(swept) - axis - 1) + (len(ps),)))
    try:
        shape = np.broadcast_shapes(*[value.shape[:-1] for _, value in given.values()])
    except ValueError:
        sizes = ", ".join(f"{key}: {len(given[key][1])}" for key in swept)
        raise ValueError(f"bind: swept parameters advance together and need the same number of points ({sizes}); "
                         "add 'sweep: grid' to run every combination") from None
    columns = {}
    for ps, value in given.values():
        value = np.broadcast_to(value, shape + (len(ps),))
        columns.update({p: value[..., i] for i, p in enumerate(ps)})
    return np.stack([columns[p] for p in params], axis=-1)
''',
        "counts": '''
def _counts(samples):
    """Histograms with the shape of the sweep: one dict for a single point, nested lists otherwise."""
    if samples.shape == ():
        return samples.get_counts()
    out = np.empty(samples.shape, dtype=object)
    for index in np.ndindex(samples.shape):
        out[index] = samples.get_counts(index)
    return out.tolist()
''',
        "item_counts": '''
def _item_counts(data, circuit):
    """Histograms of one Executor item, joined over registers, in the item's leading shape.

    Measurement twirling returns flipped bits together with the flips that were
    applied; the flips are undone here, so the counts are those of the circuit.
    """
    from qiskit.primitives import BitArray

    parts = []
    for register in circuit.cregs:
        bits = np.asarray(data[register.name]).astype(bool)
        flips = f"measurement_flips.{register.name}"
        if flips in data.keys():
            bits = np.bitwise_xor(bits, np.asarray(data[flips]).astype(bool))
        parts.append(BitArray.from_bool_array(bits, order="little"))
    return _counts(BitArray.concatenate_bits(parts))
''',
        "obs": '''
def _obs_column(names, layout, values):
    """Observables, laid out for the compiled circuit, shaped (len(names), 1, ..., 1) to broadcast over the sweep."""
    sweep = 0 if values is None else np.ndim(values) - 1
    column = np.empty((len(names),) + (1,) * sweep, dtype=object)
    for i, name in enumerate(names):
        observable = _observable(name)
        column[(i,) + (0,) * sweep] = observable if layout is None else observable.apply_layout(layout)
    return column
''',
        "by_name": '''
def _by_name(names, values):
    """Estimator data keyed by observable name; each value has the shape of the sweep (a float if none)."""
    values = np.asarray(values)
    return {name: (float(values[i]) if values[i].ndim == 0 else values[i]) for i, name in enumerate(names)}
''',
        "samplex": '''
@functools.cache
def _samplex(name):
    """(template circuit, samplex) for a boxed circuit."""
    import samplomatic
    return samplomatic.build(_boxed(name))


def _samplex_args(samplex, args):
    """Expand family keys: 'noise_scales' applies to every 'noise_scales.<ref>' input."""
    names = [spec.name for spec in samplex.inputs().specs]
    out = {}
    for key, value in args.items():
        if key in names:
            out[key] = value
            continue
        family = [n for n in names if n.startswith(key + ".")]
        if not family:
            raise KeyError(f"samplex has no input '{key}'; inputs are {names}")
        for n in family:
            out.setdefault(n, value)
    return out
''',
        "wide": '''
WIDE = 20   # a device simulator with more qubits than this is too wide for one statevector


@functools.cache
def _wide(mode):
    """Where an estimate runs on a device simulator. qiskit-ibm-runtime's Estimator measures and twirls every qubit of
    the machine in local testing mode, and Aer's default method holds them all in one statevector: fine for a small
    fake machine, out of memory for a 156-qubit one. For a machine wider than WIDE, the same machine's noise model on
    Aer's matrix-product-state method, which keeps the idle qubits cheap. The estimator and its options are the same."""
    from qiskit_aer import AerSimulator
    backend = _backend()
    if isinstance(backend, AerSimulator) or (getattr(backend, "num_qubits", 0) or 0) <= WIDE:
        return mode
    return AerSimulator.from_backend(backend, method="matrix_product_state")
''',
        "bare": '''
@functools.cache
def _bare(name):
    """The circuit without its final measurements: what an exact statevector calculation needs."""
    return _circuit(name).remove_final_measurements(inplace=False)
''',
        "journal": '''
def _journal(name, job, loop=None):
    """Record the provider job ID before waiting, so an interrupted run can find its job again."""
    record = {"task": name, "job_id": _job_id(job), "iteration": _iteration(loop)}
    path = STATE_DIR / f"{name}.job.json"
    if path.exists() and json.loads(path.read_text()) == record:
        return  # re-attached after a resume: this job is already on record
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    _atomic(path, json.dumps(record).encode())
    _event("job_submitted", **record)
    _log(f"task {name}: job {record['job_id']}")


def _finished(job):
    for name in ("in_final_state", "in_terminal_state", "done"):
        check = getattr(job, name, None)
        if callable(check):
            return bool(check())
    return True  # a job that cannot say is waited for in the ordinary way


def _result(name, job):
    """The job's result. With --detach, a job still queued or running ends this process instead of holding it."""
    if DETACH and not _finished(job):
        raise _Waiting(name, job)
    return job.result()


def _attach(name, loop, fetch):
    """With --resume, pick up the job this task already submitted instead of submitting (and paying) again."""
    path = STATE_DIR / f"{name}.job.json"
    if not (RESUME and path.exists()):
        return None
    record = json.loads(path.read_text())
    if record.get("job_id") is None or record.get("iteration") != _iteration(loop):
        return None
    _log(f"task {name}: re-attaching to job {record['job_id']}")
    return fetch(record["job_id"])
''',
        "usage": '''
def _used(name, job, fetch, loop=None):
    """The job's result. Once IBM has finished the job, what IBM charged for it is recorded too, once, as a
    job_usage event: an approval template's ledger is settled from it. A job still in the queue records nothing."""
    try:
        result = fetch()
    except _Waiting:
        raise
    except Exception:
        _charged(name, job, loop)           # a job that failed at IBM can still have used QPU time
        raise
    _charged(name, job, loop)
    return result


def _charged(name, job, loop):
    status, usage = _usage(job)
    final = status not in ("pending", "unavailable")
    _event("job_usage", task=name, job_id=_job_id(job), iteration=_iteration(loop), status=status,
           seconds=usage.get("qpu_charge_time_seconds") if final else None,
           session_id=getattr(job, "session_id", None))


def _session_charged(session):
    """What IBM charged for a session or a batch, recorded once it has closed, as a session_usage event. A session
    is charged for the time it holds the machine, between its jobs too, so this, not the sum of its jobs, is what
    the run used. A figure IBM has not finished in time is recorded as none, never as a zero."""
    sid = getattr(session, "session_id", None)
    if not sid:                             # no job ran in it
        return
    deadline, details = time.time() + USAGE_WAIT, {}
    while True:
        try:
            details = session.details() or {}
        except Exception:
            details = {}
        final = details.get("state") == "closed" and details.get("usage_time") is not None
        if final or time.time() >= deadline:
            break
        time.sleep(3)
    _event("session_usage", session_id=sid, mode=details.get("mode"), state=details.get("state"),
           seconds=details.get("usage_time") if final else None,
           resource_units=(details.get("usage") or {}).get("value") if final else None)


class _Metered:
    """A job whose result, once fetched, also records what IBM charged for it (a minimize's evaluations)."""

    def __init__(self, name, job, loop=None):
        self._name, self._job, self._loop = name, job, loop

    def __getattr__(self, attr):
        return getattr(self._job, attr)

    def result(self):
        return _used(self._name, self._job, self._job.result, self._loop)
''',
        "limit": '''
def _one_more_job(name):
    """A run under an approval template submits at most JOB_LIMIT jobs: the bound that each job's share of the
    per-run budget was worked out from. Jobs already on record count, so a continued run is held to it too."""
    stopped = STATE_DIR / "template-stopped"   # written by QWL when the template is no longer active
    if stopped.exists():
        raise RuntimeError(f"task {name}: not submitted: {stopped.read_text().strip()}")
    path, submitted = STATE_DIR / "events.jsonl", 0
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                submitted += json.loads(line).get("event") == "job_submitted"
            except ValueError:
                continue                    # a line cut short by an interruption
    if submitted >= JOB_LIMIT:
        raise RuntimeError(f"task {name}: not submitted: this run has submitted {submitted} job(s), as many as its "
                           f"approval template lets it ({JOB_LIMIT}); each job's time limit was worked out from that")
''',
        "qrmi_job": '''
def _keep(job):
    """Leave the job at IBM when this process lets go of it.

    QRMI's job handle stops a job that is still queued or running when the handle is discarded, which
    includes this process ending. A run that stops with --detach, or is interrupted, needs its job to
    go on, so that --resume can collect the result. This is how a job behaves on IBM's own client.
    """
    type(job).__del__ = lambda self: None
    return job


def _qrmi_job(job_id, kind):
    """A handle on a job this run submitted earlier through QRMI, made again from its ID."""
    from qrmi.primitives.ibm import ExecutorJob, executor

    # What turns the Executor's raw result into the primitive's: the one QRMI's own sampler or estimator attaches.
    decoder = {"sample": "ClientSideSamplerResultDecoder", "estimate": "ClientSideEstimatorDecoder"}.get(kind)
    return _keep(ExecutorJob(_resource(), job_id, post_processor=getattr(executor, decoder) if decoder else None))
''',
        "files": '''
def _task_dir(name):
    """A directory of the task's own inside the state directory, for files handed to external programs."""
    path = (STATE_DIR / name).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_file(path, value):
    """Materialise a value for an external program; the extension picks the format."""
    if path.suffix == ".npy":
        if hasattr(value, "to_bool_array"):  # BitArray -> (shots, bits) boolean matrix, pooled over any sweep
            value = value.to_bool_array().reshape(-1, value.num_bits)
        np.save(path, np.asarray(value))
    elif path.suffix == ".txt" and hasattr(value, "get_bitstrings"):  # samples -> one bitstring per shot, per line
        lines = [bits for index in np.ndindex(value.shape) for bits in value.get_bitstrings(index)]
        _atomic(path, ("\\n".join(lines) + "\\n").encode())
    elif path.suffix == ".json":
        _atomic(path, json.dumps(value, default=_jsonable).encode())
    elif path.suffix == ".pkl":
        _atomic(path, pickle.dumps(value))
    else:
        _atomic(path, str(value).encode())
''',
        "minimize": '''
class _Evaluations:
    """The record of a minimize task's evaluations, kept in the run's directory as <task>.evals.jsonl.

    Each evaluation is written when it completes (and flushed): its number, the parameter values, the value,
    the standard error and, on a quantum computer, the job's ID, which is written before the job is waited for.
    When a run is continued, the optimiser starts again from the same point with the same seed and asks for the
    same points; each is answered from the record, matched on the exact parameter values, and a job that was
    submitted but not collected is fetched by its ID. Only points that are not in the record are evaluated.
    """

    def __init__(self, task, loop, fetch=None):
        self.task, self.iteration, self.fetch = task, _iteration(loop), fetch
        self.path = STATE_DIR / f"{task}.evals.jsonl"
        self.history, self.asked, self.reused, self.diverged, self.best, self.said = [], 0, 0, False, None, 0.0
        self.done, self.waiting = {}, {}        # exact parameter bytes -> recorded evaluations / submitted job
        if RESUME and self.path.exists():
            for line in self.path.read_text().splitlines():
                try:
                    record = json.loads(line)
                except ValueError:
                    continue                    # a line cut short by the interruption
                if record.get("iteration") != self.iteration:
                    continue
                key = np.asarray(record["x"], dtype=float).tobytes()
                if "value" in record:
                    self.done.setdefault(key, []).append(record)
                    self.waiting.pop(key, None)
                elif record.get("job_id"):
                    self.waiting[key] = record
        self.recorded = sum(len(found) for found in self.done.values())
        if self.recorded or self.waiting:
            _progress(f"minimize {task}: continuing; {self.recorded} evaluation(s) are on record and are not run again")

    def _write(self, record):
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({**record, "iteration": self.iteration}) + "\\n")
            fh.flush()
            os.fsync(fh.fileno())

    def value(self, x, submit):
        x = np.asarray(x, dtype=float)
        key, self.asked = x.tobytes(), self.asked + 1
        if self.done.get(key):                  # evaluated before the interruption: answered from the record
            record = self.done[key].pop(0)
            self.reused += 1
            return self._answer(record["value"])
        if self.reused < self.recorded and not self.diverged:
            self.diverged = True                # the optimiser left the recorded path before the record ran out
            left = self.recorded - self.reused
            _event("replay_diverged", task=self.task, evaluation=self.asked, unused=left)
            _progress(f"minimize {self.task}: evaluation {self.asked} asks for a point that is not on record, so the "
                      f"replay has diverged from the interrupted run. Continuing from here: {self.reused} recorded "
                      f"evaluation(s) were reused, {left} are not on this path, and only new points are evaluated.")
        job, held = None, self.waiting.pop(key, None)
        if held is not None and self.fetch is not None:
            _log(f"task {self.task}: evaluation {self.asked}: re-attaching to job {held['job_id']}")
            job = self.fetch(held["job_id"])
        if job is None:
            job = submit(x)
            if self.fetch is not None:          # a job that can be found again: its ID is on record before the wait
                self._write({"index": self.asked, "x": x.tolist(), "job_id": _job_id(job)})
                _event("job_submitted", task=self.task, job_id=_job_id(job), iteration=self.iteration,
                       evaluation=self.asked)
        data = job.result()[0].data
        stds = getattr(data, "stds", None)
        record = {"index": self.asked, "x": x.tolist(), "value": float(np.ravel(data.evs)[0]),
                  "std_error": None if stds is None else float(np.ravel(stds)[0]),
                  "job_id": _job_id(job) if self.fetch is not None else None}
        self._write(record)
        return self._answer(record["value"])

    def _answer(self, value):
        self.history.append(value)
        self.best = value if self.best is None else min(self.best, value)
        if time.monotonic() - self.said >= 2:   # a line every two seconds at most
            self.said = time.monotonic()
            _progress(f"minimize {self.task}: evaluation {self.asked}, best value so far {self.best:.8g}"
                      + (f" ({self.reused} from the record)" if self.reused else ""))
        return value

    def finished(self):
        _progress(f"minimize {self.task}: {self.asked} evaluation(s), best value {self.best:.8g}"
                  + (f"; {self.reused} answered from the record, {self.asked - self.reused} run" if self.reused else ""))
''',
        "loop": '''
def _restore(name, S, initial, outer):
    """State of a repeat at its start: fresh, or with --resume its last completed iteration."""
    here = _iteration(outer) or []
    path = STATE_DIR / f"{name}.loop.pkl"
    if RESUME and path.exists():
        saved = pickle.loads(path.read_bytes())
        if saved["path"] == here:
            S.update(saved["inner"])
            _log(f"repeat {name}: resuming after iteration {saved['index'] + 1}")
            return {"index": saved["index"], "state": saved["state"], "path": here, "memory": saved["memory"]}, saved["done"]
    return {"index": -1, "state": initial, "path": here, "memory": None}, False


def _inner(repeat, members, S, mode, loop):
    """One task of one iteration (``members``: the task and what is inside it). Its result is kept as soon as it
    is there, so an iteration that is interrupted after it is continued from it and the task is not run, or
    paid for, again."""
    name, here, path = members[0], _iteration(loop), STATE_DIR / f"{repeat}.partial.pkl"
    kept = {}
    if path.exists():
        try:
            saved = pickle.loads(path.read_bytes())
            kept = saved["tasks"] if saved["iteration"] == here else {}
        except Exception:
            kept = {}
    if RESUME and name in kept:
        _log(f"task {name}: kept from before the interruption")
        _event("task_kept", task=name, iteration=here)
        S.update(kept[name])
        return S[name]
    out = _call(name, S, mode, loop)
    if not (isinstance(out, dict) and out.get("dry_run")):
        try:
            kept[name] = {m: (out if m == name else S[m]) for m in members if m == name or m in S}
            _atomic(path, pickle.dumps({"iteration": here, "tasks": kept}))
        except Exception as exc:  # the result stays in memory for this process
            _log(f"repeat {repeat}: could not keep the result of '{name}': {exc}")
    return out


def _checkpoint(name, loop, S, done, inner):
    """Persist a completed iteration so an interrupted repeat continues instead of starting over."""
    record = {"index": loop["index"], "state": loop["state"], "path": loop["path"], "memory": loop["memory"],
              "done": done, "inner": {n: S[n] for n in inner if n in S}}
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        _atomic(STATE_DIR / f"{name}.loop.pkl", pickle.dumps(record))
    except Exception as exc:
        _log(f"repeat {name}: could not checkpoint: {exc}")


def _settled(loop, value, tolerance):
    """True once ``value`` has moved by less than ``tolerance`` since the previous iteration."""
    value = float(value)
    previous, loop["memory"] = loop["memory"], value
    return previous is not None and abs(value - previous) < tolerance
''',
    }


    # ------------------------------------------------------------------- module
    def module(self):
        a, doc = self.a, self.doc
        task_blocks = []
        for name, t in a.tasks.items():
            task_blocks += self.task_fn(t) + ["", ""]
        target = self.target_code()
        mode = self.mode_code()
        mapping = self.map_code()
        inputs = {k: v["default"] for k, v in doc["inputs"].items()}
        src_dir = os.path.dirname(os.path.abspath(doc.get("x-source", ".")))
        if self.managed:
            base = "os.path.dirname(os.path.abspath(__file__))"
            root = f"os.environ.get('QWL_STATE_DIR', '/tmp/qwl/{doc['name']}')"
            state = [f"STATE_ROOT = pathlib.Path(os.path.expandvars({root}))",
                     "STATE_DIR = STATE_ROOT          # a managed workflow job has one run, in one directory"]
        else:
            base = f"os.environ.get('QWL_BASE_DIR', {src_dir!r})"
            sd = self.rt.get("state_dir", os.path.join(".qwl", doc["name"]))
            state = [f"STATE_ROOT = pathlib.Path(os.path.expandvars({sd!r}))       # every run has a directory of its own under runs/",
                     "# The directory of this run. Whoever starts the script may name it (QWL_STATE_DIR); otherwise it is",
                     "# chosen when the run starts: a new one, or with --resume the one being continued.",
                     "STATE_DIR = pathlib.Path(os.path.expandvars(os.environ['QWL_STATE_DIR'])) if os.environ.get('QWL_STATE_DIR') else None"]
        members = {n: [n] + a.descendants(n) for n in a.order}
        quantum = sorted(n for n in a.order if any(a.tasks[m]["type"] in QUANTUM for m in members[n]))
        uses = {n: sorted(u for u in a.uses.get(n, ()) if u not in a.descendants(n)) for n in a.tasks}
        dry_tasks = sorted(n for n, t in a.tasks.items() if t.get("dry_run"))
        outputs = doc.get("outputs") or {}
        fingerprint = _document_fingerprint(doc)
        expect, values = [], []
        for n, entry in enumerate(doc.get("expect") or []):
            word = next(k for k in ("below", "at_most", "above", "at_least", "equals", "only_keys") if k in entry)
            spec = {"name": entry.get("name") or f"expect[{n}]", "word": word,
                    "text": f"{entry['value']} {word} {entry[word]}"}
            if "note" in entry:
                spec["note"] = entry["note"]
            if word == "only_keys":
                spec["tolerance"] = entry.get("tolerance", 0)
            expect.append(spec)
            values.append(f"        (lambda: {emit(entry['value'])}, lambda: {emit(entry[word])}),")
        # Every package requirements.txt lists for this script, checked before anything runs: some are never
        # imported by name (qiskit-noise-learning is loaded by the runtime client, qiskit-aer by a fake backend,
        # qiskit-qasm3-import by qiskit.qasm3), so a missing one would otherwise surface only mid-run. The
        # packages under requires.python are checked as REQUIRES, with the document's own specifiers. A managed
        # workflow's deploy.py, not its entrypoint, needs qiskit-ibm-catalog (an invoke task cannot run there).
        given = (doc.get("requires") or {}).get("python") or {}
        needs = {name: spec for name, spec in sorted(a.packages.items()) if name not in given}
        if self.managed:
            needs.pop("qiskit-ibm-catalog", None)
        if self.managed:
            self.imports.add("import qiskit_serverless")

        H = ["#!/usr/bin/env python3",
             f'"""{doc["name"]} - generated by qwl {__version__} from {os.path.basename(doc.get("x-source", "?"))}.', ""]
        if doc.get("description"):
            H += [doc["description"].strip(), ""]
        H += ["Do not edit: change the workload document and recompile.", '"""']
        sim_kind = (self.sim or {}).get("fake") or (self.sim or {}).get("kind")
        where = {"kind": a.access, "backend": None if self.local else self.target.get("backend"),
                 "simulator": sim_kind if self.local else None}
        body = ["", f"NAME = {doc['name']!r}", *state,
                f"FINGERPRINT = {fingerprint!r}       # identifies the workload these results belong to",
                f"DOCUMENT = {_experiment(doc)!r}          # the same, whatever the target: a simulator run and a "
                "hardware run of one document share it",
                f"TARGET = {where!r}",
                f"DRY_RUN = {bool(self.target.get('dry_run', False))}             # --dry-run: price the quantum tasks, run nothing for real",
                f"DRY_TASKS = {dry_tasks!r}",
                *([(f"JOB_LIMIT = {self.job_limit!r}          # the most jobs this run may submit, under its "
                    "approval template")] if self.job_limit else []),
                f"SEED = {self.seed!r}" + " " * 12
                + ("# target.seed: every source of randomness in a run starts from it" if self.seed is not None else
                   "# no target.seed: each run chooses a seed and records it; --seed N repeats a run"),
                f"SEED_FROM = {('document' if self.seed is not None else None)!r}",
                "RESUME = False",
                "DETACH = False            # --detach: stop instead of waiting for a job that can be fetched again by its ID",
                "",
                "# Workload inputs; override with --set name=value.",
                f"INPUTS = {_py(inputs)}", "", "",
                *inspect.getsource(refs.number_expr).rstrip("\n").split("\n"), "", "",
                "def _input(name, value):",
                "    \"\"\"An input given from outside, as JSON or text. A number input also takes an expression such as pi/3.\"\"\"",
                "    if isinstance(value, str):",
                "        try:",
                "            value = json.loads(value)",
                "        except json.JSONDecodeError:",
                "            pass",
                "    default = INPUTS.get(name)",
                "    if isinstance(value, str) and isinstance(default, (int, float)) and not isinstance(default, bool):",
                "        number = number_expr(value)",
                "        if number is None:",
                "            raise ValueError(f'input {name}: expected a number, got {value!r} (an expression such as pi/3 also works)')",
                "        return number",
                "    return value", "", "",
                "def _log(message):",
                "    if not os.environ.get('QWL_QUIET'):",
                "        print(f'[qwl] {message}', file=sys.stderr, flush=True)", "", "",
                "def _progress(message):",
                '    """How a long loop is getting on. Shown unless the run is quiet (QWL_QUIET=1); QWL_QUIET=progress shows only this."""',
                "    if os.environ.get('QWL_QUIET') != '1':",
                "        print(f'[qwl] {message}', file=sys.stderr, flush=True)", "", "",
                "def _path(path):", "    return path if os.path.isabs(path) else os.path.join(BASE, path)", "", "",
                "def _get(value, name):",
                '    """Select ``name`` from a reference path: a mapping key, or else an attribute."""',
                "    return value[name] if isinstance(value, dict) else getattr(value, name)", "", "",
                "@functools.cache", "def _function(ref):",
                '    """What the workload names as module:attribute (its own code, or a library\'s), imported when first used."""',
                "    module, _, path = ref.partition(':')",
                "    found = importlib.import_module(module)",
                "    for name in path.split('.'):",
                "        found = getattr(found, name)",
                "    return found", "", "",]
        if self.managed:
            body += ["_STATUS = {'map': qiskit_serverless.Job.MAPPING, 'optimize': qiskit_serverless.Job.OPTIMIZING_HARDWARE,",
                     "           'execute': qiskit_serverless.Job.EXECUTING_QPU,",
                     "           'post_process': qiskit_serverless.Job.POST_PROCESSING}", "", "",
                     "def _stage(stage, task):", "    _log(f'{task}: {stage}')",
                     "    qiskit_serverless.update_status(_STATUS[stage])", "", ""]
        else:
            body += ["def _stage(stage, task):", "    _log(f'{task}: {stage}')", "", ""]
        body += ["# --- target " + "-" * 66] + target + ["", ""] + mode + ["", ""]
        body += ["# --- circuits and observables " + "-" * 48] + mapping
        order = ("qasm", "wide", "bare", "bind", "counts", "item_counts", "obs", "by_name", "samplex", "journal", "usage",
                 "limit", "qrmi_job", "files", "minimize", "loop")
        helper_src = "".join(self.HELPERS[h] for h in order if h in self.helpers)
        if helper_src:
            body += ["# --- helpers " + "-" * 65] + helper_src.strip("\n").split("\n") + ["", ""]
        body += ["# --- tasks " + "-" * 67] + task_blocks
        body += [DRIVER_MARK,
                 f"ORDER = {a.order!r}",
                 f"LAYERS = {(a.layers if self.batch else [[n] for n in a.order])!r}"
                 + ("      # batch mode: a layer's jobs are submitted together" if self.batch else ""),
                 f"MODE = {self.mode!r}",
                 f"ACCESS = {a.access!r}",
                 f"NEEDS = {_py(needs)}        # the packages requirements.txt lists: checked before anything runs",
                 f"COMMANDS = {_py(self.commands)}",
                 f"REQUIRES = {_py(dict((doc.get('requires') or {}).get('python') or {}))}"
                 "        # requires.python: checked before anything runs",
                 f"CALLS = {_py(self.calls)}",
                 f"FUNCS = {{{', '.join(f'{n!r}: task_{n}' for n in a.tasks)}}}",
                 f"DEPS = {_py({n: sorted(a.deps[n]) for n in a.order})}",
                 f"USES = {_py(uses)}",
                 f"MEMBERS = {_py(members)}",
                 f"QUANTUM = {quantum!r}", "", "",
                 "def _outputs(S):",
                 "    return {" + ", ".join(f"{k!r}: {emit(v)}" for k, v in outputs.items()) + "}", "", "",
                 "# The circuits of the plan this script was approved from, each by the hash of its canonical form. They",
                 "# are compared with the circuits built here before any task runs. Empty: nothing to compare with.",
                 f"APPROVED_CIRCUITS = {_py(self.approved)}",
                 "# A managed workflow that uses QPU time: the backend, and the approval code of the plan it was compiled",
                 "# with. IBM runs an uploaded workflow for any program that calls it and does not ask for QWL's code, so",
                 "# one compiled without the code (uploaded with 'qwl deploy --no-run') refuses to start. None elsewhere.",
                 f"MANAGED_QPU = {self.qpu!r}",
                 f"APPROVAL = {self.approval!r}",
                 f"PLANNED_WITH = {_qiskit_version()!r}        # the Qiskit that built them for the plan", "", "",
                 "# What a correct result looks like ('expect' in the workload), checked after every run.",
                 f"EXPECT = {_py(expect)}", "", "",
                 "def _expect_values(S):",
                 "    # For each expectation: how to read the value, and what it is compared with.",
                 "    return [", *values, "    ]", "", ""]
        body += DRIVER.strip("\n").split("\n")
        body += ["", "", "# --- run directories: one per run, nothing replaced (the same code 'qwl run' uses) " + "-" * 4]
        for n, piece in enumerate(runs.EMBEDDED):
            body += ([""] * 2 if n else []) + inspect.getsource(piece).rstrip("\n").split("\n")
        body += ["", "", "# --- preflight: the classical side is checked before any quantum task (as 'qwl plan' does) " + "-" * 2]
        for n, piece in enumerate(preflight.EMBEDDED):
            body += ([""] * 2 if n else []) + inspect.getsource(piece).rstrip("\n").split("\n")
        if self.approved:
            from . import build

            self.imports.add("import re")
            body += ["", "", "# --- the canonical form of a circuit: what the approval code covers (as 'qwl plan' writes it) " + "-" * 2]
            for n, piece in enumerate((build._annotation_handlers, build._listing, build.canonical)):
                body += ([""] * 2 if n else []) + inspect.getsource(piece).rstrip("\n").split("\n")
        body += ["", "", "# --- when IBM cannot be reached: which host it was, instead of a message about the key " + "-" * 4]
        for n, piece in enumerate(hosts.EMBEDDED):
            body += ([""] * 2 if n else []) + inspect.getsource(piece).rstrip("\n").split("\n")
        if self.managed:
            body += ["", "", "def _facts():",
                     "    # What the run says about itself (its seed, its expectations, how it ended), from its record. The",
                     "    # state folder goes with the job, so this is saved beside the outputs, under a name no output can have.",
                     "    try:",
                     "        record = json.loads((STATE_DIR / 'run.json').read_text())",
                     "    except (OSError, ValueError):",
                     "        return {}",
                     "    record.pop('pid', None)",
                     "    return record",
                     "", "",
                     "if __name__ == '__main__':",
                     "    INPUTS.update({k: _input(k, v) for k, v in qiskit_serverless.get_arguments().items() if k in INPUTS})",
                     "    qiskit_serverless.save_result({**(run() or {}), '_qwl': _facts()})"]
        else:
            body += ["", "", "if __name__ == '__main__':", "    main()"]
        stdlib = {"argparse", "contextlib", "datetime", "functools", "hashlib", "importlib", "inspect", "json", "math", "os",
                  "pathlib", "pickle", "random", "re", "shlex", "shutil", "subprocess", "sys", "time"}
        first = sorted(i for i in self.imports if i.split()[1].split(".")[0] in stdlib)
        rest = sorted(i for i in self.imports if i not in first and i.startswith("import ")) + \
            sorted(i for i in self.imports if i not in first and i.startswith("from "))
        boot = ["", "# Files and user modules named in the workload are resolved against BASE.",
                f"BASE = {base}", "sys.path.insert(0, BASE)", ""]
        if self.managed:
            boot += ["# --- the files beside the entrypoint. IBM keeps what earlier uploads under this title left there, so",
                     "# before anything is imported from them: each uploaded file has to be the planned one (as its",
                     "# SHA-256 says), and no module the plan does not name may be there.",
                     f"SOURCES = {_py(self.sources)}", ""]
            boot += [""] + inspect.getsource(wheels.source_problems).rstrip("\n").split("\n") + [""]
            boot += ["", "_AREA = os.environ.get('QISKIT_FUNCTIONS_WHEELHOUSE') or '/function_user_data/wheels'",
                     "_UNPLANNED = source_problems(SOURCES, BASE, skip=[_AREA])",
                     "if _UNPLANNED:",
                     "    raise SystemExit('cannot start: the files beside the entrypoint are not the ones of the plan, so '",
                     "                     'nothing was run and no QPU time was used: ' + '; '.join(_UNPLANNED))", ""]
        if self.managed and self.wheels:
            boot += ["# --- the wheels uploaded with the workflow, for what IBM's environment lacks. Before anything imports",
                     "# them: the workflow's file area has to hold exactly the planned files (their SHA-256 is part of",
                     "# what the approval code covers), and then they are installed, offline, first on the path.",
                     f"WHEELS = {_py(self.wheels)}", ""]
            for piece in wheels.EMBEDDED:
                boot += [""] + inspect.getsource(piece).rstrip("\n").split("\n") + [""]
            boot += ["", "_UNPLANNED = wheel_problems(WHEELS, _AREA)",
                     "if _UNPLANNED:",
                     "    raise SystemExit('cannot start: the uploaded wheels are not the ones of the plan, so nothing was '",
                     "                     'run and no QPU time was used: ' + '; '.join(_UNPLANNED))",
                     "install_wheels(WHEELS, _AREA, os.environ.get('QWL_WHEEL_TARGET') or '/tmp/qwl-site')", ""]
        return "\n".join(H + first + boot + rest + body) + "\n"


    def circuits_module(self):
        """A module that only builds and compiles the workload's circuits: no tasks, no driver, and so none of
        the imports the tasks need. ``qwl.build`` uses it to build the circuits where they are checked, which may
        be a machine that has Qiskit and not the IBM or QRMI client."""
        target = self.target_code()
        mapping = self.map_code()
        inputs = {k: v["default"] for k, v in self.doc["inputs"].items()}
        src_dir = os.path.dirname(os.path.abspath(self.doc.get("x-source", ".")))
        head = [f'"""Circuits of {self.doc["name"]} - generated by qwl {__version__} to build and check them."""']
        boot = ["", f"BASE = os.environ.get('QWL_BASE_DIR', {src_dir!r})", "sys.path.insert(0, BASE)", ""]
        body = ["", f"NAME = {self.doc['name']!r}", "STATE_ROOT = STATE_DIR = None", "RESUME = False",
                f"SEED = {self.seed!r}", f"INPUTS = {_py(inputs)}", "", "",
                "def _log(message):", "    pass", "", "",
                "def _event(event, **data):", "    pass", "", "",
                "def _atomic(path, data):", "    path.write_bytes(data)", "", "",
                "def _path(path):", "    return path if os.path.isabs(path) else os.path.join(BASE, path)", "", "",
                "def _get(value, name):", "    return value[name] if isinstance(value, dict) else getattr(value, name)", "", "",
                "@functools.cache", "def _function(ref):",
                '    """What the workload names as module:attribute (its own code, or a library\'s), imported when first used."""',
                "    module, _, path = ref.partition(':')",
                "    found = importlib.import_module(module)",
                "    for name in path.split('.'):",
                "        found = getattr(found, name)",
                "    return found", "", "",]
        body += target + ["", ""] + mapping
        if "qasm" in self.helpers:
            body += self.HELPERS["qasm"].strip("\n").split("\n") + [""]
        stdlib = {"argparse", "contextlib", "datetime", "functools", "hashlib", "importlib", "inspect", "json", "math", "os",
                  "pathlib", "pickle", "random", "re", "shlex", "shutil", "subprocess", "sys", "time"}
        first = sorted(i for i in self.imports if i.split()[1].split(".")[0] in stdlib)
        rest = sorted(i for i in self.imports if i not in first and i.startswith("import ")) + \
            sorted(i for i in self.imports if i not in first and i.startswith("from "))
        return "\n".join(head + first + boot + rest + body) + "\n"


DRIVER_MARK = "# --- driver: ordering, state, recovery " + "-" * 39

DRIVER = r'''
FAILED = None
HINTS = {
    "AccountNotFoundError": "\n  hint: save an IBM Quantum account once with QiskitRuntimeService.save_account(...),"
                            " or name it under target.account; simulators need no account",
    "ModuleNotFoundError": "\n  hint: install what this workload needs with  pip install -r requirements.txt"
                           "  (written next to the generated script)",
    "InvalidAccountError": "\n  hint: if the message is about retrieving instances, check the network before the key:"
                           " IBM's client needs quantum.cloud.ibm.com, iam.cloud.ibm.com,"
                           " api.global-search-tagging.cloud.ibm.com and globalcatalog.cloud.ibm.com",
}


def _jsonable(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (np.integer, np.floating, np.bool_)):
        return value.item()
    if isinstance(value, complex):
        return [value.real, value.imag]
    if hasattr(value, "get_counts") and hasattr(value, "shape"):  # BitArray
        if value.shape == ():
            return value.get_counts()
        return [value.get_counts(index) for index in np.ndindex(value.shape)]
    if hasattr(value, "to_sparse_list") and hasattr(value, "num_qubits"):  # an observable, as its Pauli terms
        number = lambda c: c.real if c.imag == 0 else [c.real, c.imag]  # noqa: E731
        return {"num_qubits": value.num_qubits,
                "terms": [[label, list(qubits), number(complex(c))] for label, qubits, c in value.to_sparse_list()]}
    return repr(value)


def _dumps(value):
    # Strict JSON: NaN and infinities are not JSON, so they are written as null.
    dropped = []

    def strict(node):
        if isinstance(node, float) and not math.isfinite(node):
            dropped.append(node)
            return None
        if isinstance(node, dict):
            return {key: strict(child) for key, child in node.items()}
        if isinstance(node, list):
            return [strict(child) for child in node]
        return node

    text = json.dumps(strict(json.loads(json.dumps(value, default=_jsonable))), indent=2, allow_nan=False)
    if dropped:
        _log(f"{len(dropped)} non-finite number(s) written as null")
    return text


def _atomic(path, data):
    # An interruption leaves the old file or the new one, never half of it.
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _event(event, **data):
    # Append one timestamped line to the run log in the state directory.
    if STATE_DIR is None:
        return  # not inside a run (a circuit is being drawn or checked)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    entry = {"time": datetime.datetime.now(datetime.timezone.utc).isoformat(), "event": event, **data}
    with open(STATE_DIR / "events.jsonl", "a", encoding="utf-8") as log:
        log.write(json.dumps(entry, default=_jsonable) + "\n")


def _record(**fields):
    # The run record: what this run is and how to repeat it. Kept in the state directory as run.json.
    path = STATE_DIR / "run.json"
    try:
        record = json.loads(path.read_text())
    except (OSError, ValueError):
        record = {}
    record.update(fields)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    _atomic(path, (json.dumps(record, indent=2, default=_jsonable) + "\n").encode())
    return record


def _choose_seed(given, resume, reuse):
    # The seed of this run. One written in the document always wins. Otherwise a resumed run keeps the seed
    # it started with, --seed N (or QWL_SEED) repeats an earlier run, and a new run chooses its own.
    global SEED, SEED_FROM
    try:
        recorded = json.loads((STATE_DIR / "run.json").read_text()).get("seed") if reuse else None
    except (OSError, ValueError):
        recorded = None
    shared = os.environ.get("QWL_SEED")
    if SEED_FROM == "document":
        if given is not None and given != SEED:
            _log(f"--seed {given} is not used: the document sets target.seed to {SEED}")
    elif resume and recorded is not None:
        if given is not None and given != recorded:
            _log(f"--seed {given} is not used: this run started with seed {recorded} and keeps it")
        SEED, SEED_FROM = recorded, "the run being continued"
    elif given is not None:
        SEED, SEED_FROM = given, "--seed"
    elif shared:
        SEED, SEED_FROM = int(shared), os.environ.get("QWL_SEED_FROM", "chosen for this run")
    elif recorded is not None:
        SEED, SEED_FROM = recorded, "the run being continued"
    else:
        SEED, SEED_FROM = int.from_bytes(os.urandom(4), "big"), "chosen for this run"
    _log(f"seed {SEED} ({SEED_FROM})")
    return SEED


def _derived(*key):
    # A seed for one use, worked out from the run's seed: the same whenever the run is repeated with that seed.
    return int.from_bytes(hashlib.sha256(json.dumps([SEED, *key]).encode()).digest()[:4], "big")


def _seed_for(task, loop=None):
    # The seed of a task's classical randomness: its own for every task and every iteration of a repeat.
    return None if SEED is None else _derived(task, _iteration(loop))


def _sim_seed(task, loop=None):
    # The seed a simulator samples with. A seed written in the document is used as written by every task,
    # as it always was; a seed chosen for the run gives every task and iteration its own.
    return SEED if SEED is None or SEED_FROM == "document" else _derived(task, _iteration(loop))


def _seeded(options, task, loop=None):
    # Options of an IBM primitive on a simulator, with the seed it samples with unless the workload wrote one.
    seed = _sim_seed(task, loop)
    if seed is None or not isinstance(options, dict):
        return options
    simulator = dict(options.get("simulator") or {})
    simulator.setdefault("seed_simulator", seed)
    return {**options, "simulator": simulator}


def _seed_argument(function, task, loop=None):
    # A compute function that has a parameter named 'seed' is given the task's seed, so that its own
    # randomness repeats with the run.
    try:
        takes = inspect.signature(function).parameters.get("seed")
    except (TypeError, ValueError):
        return {}
    if takes is None or takes.kind in (takes.VAR_KEYWORD, takes.VAR_POSITIONAL, takes.POSITIONAL_ONLY):
        return {}
    return {"seed": _seed_for(task, loop)}


def _job_id(job):
    job_id = getattr(job, "job_id", None)
    return job_id() if callable(job_id) else job_id


def _compare(value, op, bound):
    return {"below": value < bound, "at_most": value <= bound, "above": value > bound,
            "at_least": value >= bound, "equals": value == bound}[op]


def _is_number(value):
    return isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, (bool, np.bool_))


def _histograms(value):
    # The histograms of counts in a value: one for a single circuit, several for a sweep or for several circuits.
    value = json.loads(json.dumps(value, default=_jsonable))
    if isinstance(value, dict) and value and all(
            isinstance(k, str) and isinstance(n, int) and not isinstance(n, bool) for k, n in value.items()):
        return [value]
    if isinstance(value, list) and value:
        found = [_histograms(item) for item in value]
        return None if any(f is None for f in found) else [h for f in found for h in f]
    return None


def _expectations(S):
    # Check what the workload says a correct result looks like. Each expectation passes, fails, or cannot be
    # evaluated (and says why). Nothing here changes the outputs.
    results = []
    for spec, (value, bound) in zip(EXPECT, _expect_values(S)):
        entry = {"name": spec["name"], "expect": spec["text"]}
        if spec.get("note"):
            entry["note"] = spec["note"]
        results.append(entry)
        try:
            got, want = value(), bound()
        except Exception as exc:
            entry.update(status="not evaluated", reason=f"{type(exc).__name__}: {exc}")
            continue
        word = spec["word"]
        if word == "only_keys":
            found = _histograms(got)
            if found is None:
                entry.update(status="not evaluated", reason="only_keys checks a histogram of counts, and the value is not one")
                continue
            allowed, worst, stray = {key.replace(" ", "") for key in want}, 0.0, {}
            for histogram in found:
                outside = {k: n for k, n in histogram.items() if k.replace(" ", "") not in allowed}
                fraction = sum(outside.values()) / (sum(histogram.values()) or 1)
                if fraction >= worst:
                    worst, stray = fraction, outside
            entry.update(status="passed" if worst <= spec["tolerance"] else "failed", outside_fraction=worst,
                         tolerance=spec["tolerance"])
            if stray:
                entry["outside"] = dict(sorted(stray.items(), key=lambda item: -item[1])[:5])
        elif word == "equals":
            got, want = (json.loads(json.dumps(x, default=_jsonable)) for x in (got, want))
            entry.update(status="passed" if got == want else "failed")
            if len(json.dumps([got, want])) < 400:
                entry.update(value=got, compared_with=want)
        elif not (_is_number(got) and _is_number(want)):
            odd = got if not _is_number(got) else want
            entry.update(status="not evaluated", reason=("the value" if not _is_number(got) else "what it is compared with")
                         + f" is {type(odd).__name__}, not a number")
        elif got != got or want != want:
            entry.update(status="not evaluated", reason="a number to compare is NaN")
        else:
            entry.update(status="passed" if _compare(got, word, want) else "failed", value=float(got),
                         compared_with=float(want))
    return results


def _checked(S):
    # Evaluate the expectations, and put the result in the run's record, its event log and expect.json.
    if not EXPECT:
        return
    results = _expectations(S)
    _atomic(STATE_DIR / "expect.json", (_dumps(results) + "\n").encode())
    _record(expectations=json.loads(_dumps(results)))
    count = {status: sum(r["status"] == status for r in results) for status in ("passed", "failed", "not evaluated")}
    _event("expectations", passed=count["passed"], failed=count["failed"], not_evaluated=count["not evaluated"])
    for r in results:
        _log(f"expect {r['name']}: {r['status']}" + (f" ({r['reason']})" if r.get("reason") else ""))


def _is_dry(name):
    return DRY_RUN or name in DRY_TASKS


def _iteration(loop):
    # Where a task is inside nested repeats, e.g. [2, 0]; None outside any repeat.
    return None if loop is None else loop["path"] + [loop["index"]]


def _dry(job):
    # A dry run validates the job and prices it. Its measurement data is random mock data: discard it.
    job.result()
    status, usage = _usage(job)
    final = status not in ("pending", "unavailable")
    return {"dry_run": True, "job_id": _job_id(job),
            "usage_seconds": usage.get("qpu_charge_time_seconds") if final else None,
            "usage_resource_units": usage.get("value") if final else None,
            "usage_status": status}


USAGE_WAIT = float(os.environ.get("QWL_USAGE_WAIT", "120"))    # seconds to wait for IBM's usage calculation


def _usage(job):
    # IBM finishes calculating usage a little after the job itself ends. Until then the client reports 0,
    # which reads like a free job. Wait for the calculation, and say so if it has not finished in time.
    deadline = time.time() + USAGE_WAIT
    while True:
        try:
            usage = (job.metrics() or {}).get("usage") or {}
        except Exception:  # a local simulator job has no service-side metrics
            return "unavailable", {}
        status = usage.get("status", "pending")
        if status != "pending" or time.time() >= deadline:
            return status, usage
        time.sleep(3)


def _start(name, S, mode, loop=None):
    # Run a task up to the submission of its job; a task that submits nothing runs to completion.
    blocked = [u for u in USES[name] if isinstance(S.get(u), dict) and S[u].get("dry_run")]
    if blocked:
        _log(f"task {name}: not run, it needs results of dry-run task(s) {blocked}")
        return {"dry_run": True, "skipped": True}
    if SEED is not None:  # code that draws from the global generators repeats with the run as well
        np.random.seed(_seed_for(name, loop))
        random.seed(_seed_for(name, loop))
    out = FUNCS[name](S, mode, loop)
    if inspect.isgenerator(out):
        try:
            next(out)
        except StopIteration as stop:
            return stop.value
    return out


def _finish(pending):
    # Wait for a started task and return its outputs.
    if not inspect.isgenerator(pending):
        return pending
    try:
        next(pending)
    except StopIteration as stop:
        return stop.value
    raise RuntimeError("a task yielded twice")


def _call(name, S, mode, loop=None):
    return _finish(_start(name, S, mode, loop))


def _save(name, S):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    for member in MEMBERS[name]:
        if member in S and not S[member].get("dry_run"):
            try:
                _atomic(STATE_DIR / f"{member}.pkl", pickle.dumps(S[member]))
            except Exception as exc:  # results stay in memory for this process
                _log(f"could not persist '{member}': {exc}")


def _load(name, S):
    for member in MEMBERS[name]:
        path = STATE_DIR / f"{member}.pkl"
        if path.exists():
            S[member] = pickle.loads(path.read_bytes())


def _closure(name, seen=None):
    seen = set() if seen is None else seen
    for dep in DEPS[name]:
        if dep not in seen:
            seen.add(dep)
            _closure(dep, seen)
    return seen


def _fingerprint():
    # Identifies one workload document together with one set of input values.
    return hashlib.sha256((FINGERPRINT + json.dumps(INPUTS, sort_keys=True, default=str)).encode()).hexdigest()[:16]


def _open_run(resume, only, force):
    # Decide which directory this run works in, and make sure it belongs to this workload and these inputs.
    # Results of earlier runs are never replaced: a new run gets a directory of its own.
    global STATE_DIR
    current, reuse = _fingerprint(), bool(resume) or only is not None
    if STATE_DIR is None:
        try:
            STATE_DIR, note = run_open(STATE_ROOT, NAME, current, resume=resume, only=only, force=force)
        except RunChoice as problem:
            raise SystemExit(str(problem)) from None
        if note:
            _log(note)
    else:  # the directory was named by whoever started the script: it holds this one run
        mark = STATE_DIR / "fingerprint"
        if reuse:
            if mark.exists() and mark.read_text().strip() != current and not force:
                raise SystemExit(f"{STATE_DIR} holds a run of a different version of this workload, or of different "
                                 "inputs, so it is not continued. It is kept as it is. Start a new run instead: run "
                                 "without --resume (and without --task), or name another directory in QWL_STATE_DIR.")
        elif STATE_DIR.exists():
            log = STATE_DIR / "events.jsonl"
            last = json.loads(log.read_text().splitlines()[-1]) if log.exists() and log.read_text().strip() else {}
            if last.get("event") == "run_waiting" and not force:  # starting over could pay for a second job
                raise SystemExit(f"{STATE_DIR} holds a run that is waiting for job {last.get('job_id')}. Collect it "
                                 "with --resume --detach. To start another run instead, pass --force: the record of "
                                 "that run is kept (under 'earlier'), and its job is not cancelled.")
            names = ("outputs.json", "dry-run.json", "run.json", "fingerprint", "backend.json")
            earlier = [item for item in STATE_DIR.iterdir()
                       if item.name in names or item.name in FUNCS or item.suffix in (".pkl", ".jsonl")
                       or item.name.endswith(".job.json")]
            if any(item.name != "fingerprint" for item in earlier):
                stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
                aside = STATE_DIR / "earlier" / f"{stamp}-{os.urandom(2).hex()}"
                aside.mkdir(parents=True)
                for item in earlier:  # the run that was here before is moved aside, not deleted
                    os.replace(item, aside / item.name)
                _log(f"the earlier run in {STATE_DIR} is kept in {aside}")
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    (STATE_DIR / "fingerprint").write_text(current + "\n")
    return current


def _now():
    return datetime.datetime.now().astimezone().isoformat()


def _preflight(todo):
    # Find what would stop the run before any job is submitted, not after the QPU time is spent: a package that
    # is not installed, a function that does not exist or does not take its arguments, a missing program.
    problems = []
    if DRY_RUN and MODE == "session":
        problems.append("dry runs are available in job and batch modes only, not in a session")
    if DRY_RUN and ACCESS == "ideal":
        problems.append("a dry run prices a job on an IBM backend; the ideal simulator has nothing to price")
    from importlib import metadata

    for package, spec in NEEDS.items():
        name = package.split("[")[0].strip()
        try:
            found = metadata.version(name)
        except metadata.PackageNotFoundError:
            problems.append(f"{name} is not installed" + (f" (this script needs {name}{spec})" if spec else ""))
            continue
        if spec and version_fits(found, spec) is False:
            problems.append(f"{name} {found} is installed, and this script needs {spec}")
    members = [name for top in todo for name in MEMBERS[top]]
    calls = [call for call in CALLS if call.get("task") is None or call["task"] in members]
    commands = {name: COMMANDS[name] for name in members if COMMANDS.get(name)}
    problems += preflight_problems(REQUIRES, calls, commands, BASE, os.environ.get("QWL_MPI_LAUNCHER"))
    if problems:
        raise SystemExit("cannot start: " + "; ".join(problems) + preflight_hint(problems))
    return len(NEEDS) + len(REQUIRES), len(calls), len(commands)


def _check_approval():
    # A managed workflow that uses QPU time runs only as compiled with the approval code of its plan. deploy.py
    # does not run one compiled without it, but uploads it; at IBM any program with the key can then call it, and
    # IBM does not ask for QWL's code. So it is checked here, where it runs, before anything else.
    if MANAGED_QPU and not APPROVAL:
        raise SystemExit(
            f"cannot start: this workflow uses QPU time on {MANAGED_QPU} and was compiled without the approval code "
            "of its plan, so it was uploaded to be looked at, not run: nothing was run and no QPU time was used. "
            "Plan it ('qwl plan'), and upload it again with the plan's code ('qwl deploy --approve CODE').")


def _check_circuits():
    # A run approved from a plan runs the circuits of that plan. Where they are built again, away from where
    # the plan was made, each is compared with the plan first: before any task, so before any QPU time.
    changed = [name for name, planned in APPROVED_CIRCUITS.items()
               if hashlib.sha256(canonical(_circuit(name))[0].encode()).hexdigest() != planned]
    if changed:
        raise SystemExit(
            "cannot start: " + ", ".join(f"circuit '{name}'" for name in changed) + " as built here "
            + ("is" if len(changed) == 1 else "are") + " not what the approved plan holds, so nothing was run and no "
            "QPU time was used. The plan was made with Qiskit " + str(PLANNED_WITH) + "; here it is "
            + qiskit.__version__ + ". If the workload's own code builds the circuit, make it build the same one "
            "everywhere (keep fitted parameters in a file that is uploaded with it). Then plan again and approve "
            "the new plan.")


def run(only=None, resume=False, force=False, seed=None):
    # Run every task in dependency order, or just ``only`` using saved upstream results.
    global RESUME
    RESUME = resume
    todo = ORDER if only is None else [only]
    current = _open_run(resume, only, force)
    resume = bool(resume)
    _choose_seed(seed, resume, reuse=resume or only is not None)
    try:
        started = json.loads((STATE_DIR / "run.json").read_text()).get("started")
    except (OSError, ValueError):
        started = None
    document = hashlib.sha256((DOCUMENT + json.dumps(INPUTS, sort_keys=True, default=str)).encode()).hexdigest()[:16]
    _record(run_id=os.environ.get("QWL_RUN_ID") or STATE_DIR.name, workload=NAME, started=started or _now(),
            fingerprint=current, document=document, target=TARGET, inputs=INPUTS, seed=SEED, seed_from=SEED_FROM,
            status="running", pid=os.getpid(), finished=None, error=None, waiting=None)
    _event("run_started", workload=NAME, task=only, resume=resume, dry_run=DRY_RUN, seed=SEED)
    try:
        _check_approval()
        _preflight(todo)
        _check_circuits()
        outcome = _run(only, resume, todo)
    except _Waiting as waiting:
        return _paused(waiting)
    except BaseException as exc:
        stopped = isinstance(exc, KeyboardInterrupt)
        _event("run_interrupted" if stopped else "run_failed", error=str(exc))
        _record(status="interrupted" if stopped else "failed", pid=None, finished=_now(),
                error=f"{type(exc).__name__}: {exc}")
        raise
    _event("run_completed")
    # One task of several (--task) ends this process, not the run: the run is complete when every task has a result.
    _record(status="completed" if outcome is not None else "partial", pid=None, finished=_now())
    return outcome


class _Waiting(Exception):
    """With --detach: a submitted job has not finished, so the run stops here and is continued later."""

    def __init__(self, task, job):
        super().__init__(f"task {task} is waiting for job {_job_id(job)}")
        self.task, self.job = task, job


def _paused(waiting):
    # Detached: say which job the run is waiting for, and stop without an error.
    try:
        status = waiting.job.status()
        status = str(getattr(status, "name", status))   # IBM's client gives a word, QRMI's job an enumeration
    except Exception:
        status = "unknown"
    chosen = STATE_DIR / "backend.json"
    report = {"waiting": {"task": waiting.task, "job_id": _job_id(waiting.job), "job_status": status,
                          "backend": json.loads(chosen.read_text())["backend"] if chosen.exists() else None},
              "next": "run again with --resume --detach: it collects this job if it has finished, and goes on"}
    _event("run_waiting", **report["waiting"])
    _record(status="waiting", pid=None, waiting=report["waiting"])
    _log(f"task {waiting.task}: job {report['waiting']['job_id']} is {status}; stopping here (--detach)")
    print(_dumps(report))
    return report


def _failed(name, exc):
    global FAILED
    if isinstance(exc, _Waiting):
        return  # waiting for a job is not a failure
    FAILED = name
    _event("task_failed", task=name, error=f"{type(exc).__name__}: {exc}")


def _run(only, resume, todo):
    S = {}
    if only is not None:
        for dep in _closure(only):
            _load(dep, S)
            if dep not in S:
                raise SystemExit(f"task '{only}' needs the result of '{dep}', which has not run yet")
        for later in ORDER:  # results computed from an older run of this task are no longer valid
            if only in _closure(later):
                for member in MEMBERS[later]:
                    (STATE_DIR / f"{member}.pkl").unlink(missing_ok=True)
    if resume:
        for name in ORDER:
            _load(name, S)
        todo = [n for n in todo if n not in S]
    with contextlib.ExitStack() as stack:
        mode = stack.enter_context(_mode()) if any(n in QUANTUM for n in todo) else None
        for layer in LAYERS:
            pending = {}
            for name in [n for n in layer if n in todo]:
                _log(f"task {name}: start")
                _event("task_started", task=name)
                try:
                    pending[name] = _start(name, S, mode)
                except BaseException as exc:
                    _failed(name, exc)
                    raise
                if inspect.isgenerator(pending[name]):
                    _event("task_submitted", task=name)
            for name, started in pending.items():
                try:
                    S[name] = _finish(started)
                except BaseException as exc:
                    _failed(name, exc)
                    raise
                _save(name, S)
                _event("task_completed", task=name)
                _log(f"task {name}: done")
    if only is not None:
        for name in ORDER:
            if name not in S:
                _load(name, S)
    dry = {n: v for n, v in S.items() if isinstance(v, dict) and v.get("dry_run")}
    if dry:
        report = {"dry_run": True,
                  "estimated": {n: {k: v[k] for k in ("job_id", "usage_seconds", "usage_resource_units", "usage_status")}
                                for n, v in dry.items() if "usage_seconds" in v},
                  "not_run": sorted(n for n, v in dry.items() if "usage_seconds" not in v)}
        text = _dumps(report)
        _atomic(STATE_DIR / "dry-run.json", (text + "\n").encode())
        print(text)
        return report
    if all(name in S for name in ORDER):
        outputs = _outputs(S)
        text = _dumps(outputs)
        _atomic(STATE_DIR / "outputs.json", (text + "\n").encode())
        _checked(S)  # a failed expectation is reported; the outputs are kept and printed all the same
        print(text)
        return json.loads(text)
    return None


def main(argv=None):
    global DRY_RUN, DETACH
    parser = argparse.ArgumentParser(description=f"Run the '{NAME}' workload.")
    parser.add_argument("--task", choices=ORDER, help="run one task, reading upstream results from the state directory")
    parser.add_argument("--resume", nargs="?", const=True, default=False, metavar="RUN_ID",
                        help="continue an interrupted run: keep finished tasks and loop iterations, re-attach to "
                             "submitted jobs. Without RUN_ID: the latest run of this workload and these inputs "
                             "that did not finish")
    parser.add_argument("--dry-run", action="store_true",
                        help="price the quantum tasks as IBM dry runs; nothing that needs their results runs")
    parser.add_argument("--force", action="store_true",
                        help="with --resume: continue a run made from another version of the workload or other "
                             "inputs; without: start a new run although one is waiting for a job")
    parser.add_argument("--detach", action="store_true",
                        help="do not wait for a submitted job: record its ID and stop; --resume --detach collects it later")
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="override an input")
    parser.add_argument("--preflight", action="store_true",
                        help="only check that the classical side can run here (packages, functions, programs), and stop")
    parser.add_argument("--seed", type=int, metavar="N",
                        help="the seed of this run, to repeat a recorded run exactly (a seed in the document wins)")
    args = parser.parse_args(argv)
    if args.seed is not None and not 0 <= args.seed < 2 ** 32:
        parser.error("--seed takes a whole number from 0 to 4294967295")
    for pair in args.set:
        key, _, text = pair.partition("=")
        if key not in INPUTS:
            parser.error(f"unknown input '{key}'; inputs are {sorted(INPUTS)}")
        try:
            INPUTS[key] = _input(key, text)
        except ValueError as exc:
            parser.error(str(exc))
    DRY_RUN = DRY_RUN or args.dry_run
    DETACH = args.detach
    if args.preflight:  # as a job of its own, this is what every task's job waits for under Slurm
        packages, functions, programs = _preflight(ORDER)
        _event("preflight_passed", packages=packages, functions=functions, programs=programs)
        print(f"preflight: ready ({packages} package(s), {functions} function(s), {programs} program(s) checked)",
              file=sys.stderr)
        return
    try:
        run(only=args.task, resume=args.resume, force=args.force, seed=args.seed)
    except Exception as exc:
        unreached = network_hint(exc)  # a host that could not be reached is said to be that, not a bad key
        if not os.environ.get("QWL_BRIEF_ERRORS"):
            if unreached:
                print(f"[qwl] hint: {unreached}", file=sys.stderr, flush=True)
            raise  # the full traceback belongs in a batch log
        where = f"task {FAILED}: " if FAILED else ""
        hint = f"\n  hint: {unreached}" if unreached else HINTS.get(type(exc).__name__, "")
        raise SystemExit(f"error: {where}{type(exc).__name__}: {exc}{hint}")
'''



def _qiskit_version():
    from importlib import metadata

    try:
        return metadata.version("qiskit")
    except metadata.PackageNotFoundError:
        return None


def _experiment(doc) -> str:
    """Identifies a document whatever its target and inputs: what a simulator run and a hardware run of the same
    workload have in common. The inputs are added by ``document_id`` (and by the script, which may be given others)."""
    canonical = json.dumps({k: v for k, v in doc.items() if k not in ("x-source", "target", "inputs")},
                           sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def document_id(a: Analysis) -> str:
    """The ``document`` a run of this workload records: the workload and its inputs, without the target."""
    inputs = {k: v["default"] for k, v in a.doc["inputs"].items()}
    text = _experiment(a.doc) + json.dumps(inputs, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _document_fingerprint(doc) -> str:
    canonical = json.dumps({k: v for k, v in doc.items() if k != "x-source"}, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def run_fingerprint(a: Analysis) -> str:
    """What identifies the runs of one document with one set of inputs: the value the generated script works out
    for itself (``_fingerprint``) and writes into each run's record."""
    inputs = {k: v["default"] for k, v in a.doc["inputs"].items()}
    text = _document_fingerprint(a.doc) + json.dumps(inputs, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def classical_side(a: Analysis) -> dict:
    """What the preflight checks, as the generated script holds it: the packages the workload requires, the
    Python callables it names, and the programs its launch tasks start."""
    gen = Gen(a)
    gen.module()
    return {"requires": dict((a.doc.get("requires") or {}).get("python") or {}), "calls": gen.calls,
            "commands": gen.commands}


def generate_circuits(a: Analysis) -> str:
    """The part of the generated script that builds and compiles the circuits, as a module of its own."""
    return Gen(a).circuits_module()


def generate(a: Analysis, managed=False, approved=None, wheels=None, sources=None, qpu=None, approval=None) -> str:
    """The workload as a script. ``approved`` ({circuit: hash}) is for a script that builds its circuits away from
    where the plan was made (a managed workflow builds them at IBM): before any task runs, it compares each
    circuit it builds with the one of the approved plan, and stops if they differ. ``wheels`` ({file: SHA-256}) is
    for a managed workflow's entrypoint: the wheels uploaded with it, checked and installed before anything else;
    ``sources`` ({path: SHA-256}) the files uploaded beside it, checked before anything is imported from them.
    ``qpu`` is the backend a managed workflow uses QPU time on, and ``approval`` the code of the plan it is compiled
    with: without the code, such a workflow refuses to start where it runs."""
    return Gen(a, managed=managed, approved=approved, wheels=wheels, sources=sources, qpu=qpu,
               approval=approval).module()
