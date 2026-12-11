"""The short Qiskit listing of a workload: the code a person would write to do what it does (the qwl_code tool).

QWL's generated script (``qwl.codegen``) is what runs: it records jobs, resumes, checks approval codes and more, so
even a Bell state takes over a thousand lines. This listing is for reading instead: the circuits, the backend, the
compilation, the primitives and the outputs, about twenty lines for a Bell state, with a comment naming the part of
the YAML each piece comes from. It covers workloads whose tasks sample or estimate, with circuits written as ops
or OpenQASM; anything else is refused with the reason. The circuit code is QWL's own (``CircuitInfo.body``), so
the listing builds the same circuits QWL runs.
"""

from __future__ import annotations

import keyword
import re

TASKS = ("sample", "estimate")
SOURCES = ("ops", "qasm3")


class Unsupported(ValueError):
    """A workload this listing does not cover, with the reason."""


def _ident(name, taken, suffix):
    """A Python name for ``name`` that is not a keyword and not already taken."""
    base = re.sub(r"\W", "_", str(name))
    if not base or base[0].isdigit():
        base = "_" + base
    out = base
    while keyword.iskeyword(out) or out in taken or out in ("np", "qc", "pm", "backend", "sampler", "estimator",
                                                             "service", "data"):
        out = f"{base}_{suffix}"
        suffix += "_"
    taken.add(out)
    return out


class _Listing:
    def __init__(self, a, inputs=None):
        self.a, self.doc = a, a.doc
        self.inputs = {k: (v or {}).get("default") for k, v in (self.doc.get("inputs") or {}).items()}
        self.inputs.update(inputs or {})
        self.imports, self.taken = set(), set()
        self.used_inputs = []
        self.names = {}                          # circuit name -> its variable
        self.isa = {}                            # circuit name -> its compiled variable
        self.observables = {}                    # observable name -> its variable
        self.check()

    # ---------------------------------------------------------------- scope
    def check(self):
        a = self.a
        if a.runtime != "client":
            raise Unsupported(f"it runs as {'a managed workflow' if a.runtime == 'managed_workflow' else 'Slurm jobs'}")
        for t in self.doc.get("tasks") or []:
            if t["type"] not in TASKS:
                article = "an" if t["type"][0] in "aeiou" else "a"
                raise Unsupported(f"task '{t['name']}' is {article} {t['type']} task; the listing covers tasks that "
                                  "sample or estimate")
        for name, info in a.circuits.items():
            if info.source not in SOURCES:
                raise Unsupported(f"circuit '{name}' is built from {info.source.replace('_', ' ')}; the listing "
                                  "covers circuits written as ops or OpenQASM")
            if getattr(info, "needs_samplomatic", False) or getattr(info, "boxed", False):
                raise Unsupported(f"circuit '{name}' uses boxes and annotations, which the listing does not cover")
        for spec in (self.doc.get("observables") or {}).values():
            if "paulis" not in spec and "sparse" not in spec:
                raise Unsupported("an observable comes from a file or Python code, which the listing does not cover")

    # ---------------------------------------------------------------- values
    def input_name(self, name):
        if name not in self.inputs:
            raise Unsupported(f"it refers to an input '{name}' with no value")
        if name not in self.used_inputs:
            self.used_inputs.append(name)
        return name

    def expr(self, value) -> str:
        """A value of the YAML as Python: numbers as they are, 'pi' as np.pi, ${inputs.x} as the constant x."""
        if isinstance(value, bool) or value is None:
            return repr(value)
        if isinstance(value, (int, float)):
            return repr(value)
        if isinstance(value, list):
            return "[" + ", ".join(self.expr(v) for v in value) + "]"
        text = str(value)
        if re.fullmatch(r"\$\{inputs\.(\w+)\}", text):
            return self.input_name(text[9:-1])
        if "${" in re.sub(r"\$\{inputs\.\w+\}", "", text):
            raise Unsupported(f"a value refers to another task's result ({text}), which the listing does not cover")
        text = re.sub(r"\$\{inputs\.(\w+)\}", lambda m: self.input_name(m.group(1)), text)
        if re.search(r"\bpi\b", text):
            self.imports.add("import numpy as np")
            text = re.sub(r"\bpi\b", "np.pi", text)
        return text

    # ---------------------------------------------------------------- circuits
    def circuit(self, name) -> list:
        info, var = self.a.circuits[name], self.names[name]
        lines, params = [], []
        for ln in info.body:
            m = re.fullmatch(r"P = \{(.*)\}", ln)
            if m:                                  # one line per parameter, named as the YAML names it
                for pname, cls, rest in re.findall(r"'(\w+)': qiskit\.circuit\.(Parameter|ParameterVector)\(([^)]*)\)",
                                                   m.group(1)):
                    self.imports.add(f"from qiskit.circuit import {cls}")
                    params.append(f"{pname} = {cls}({rest})")
                continue
            ln = re.sub(r"P\['(\w+)'\]", r"\1", ln)
            ln = re.sub(r"INPUTS\['(\w+)'\]", lambda m: self.input_name(m.group(1)), ln)
            ln = re.sub(r"^qc = qiskit\.QuantumCircuit\(qiskit\.QuantumRegister\((\w+), 'q'\), name='[^']*'\)$",
                        r"qc = QuantumCircuit(\1)", ln)
            ln = re.sub(r", name='[^']*'\)$", ")", ln) if ln.startswith("qc = qiskit.QuantumCircuit(") else ln
            for cls in ("QuantumCircuit", "QuantumRegister", "ClassicalRegister"):
                if f"qiskit.{cls}(" in ln:
                    self.imports.add(f"from qiskit import {cls}")
                    ln = ln.replace(f"qiskit.{cls}(", f"{cls}(")
            if "qiskit.qasm3." in ln:
                self.imports.add("from qiskit import qasm3")
                ln = ln.replace("qiskit.qasm3.", "qasm3.")
            if "QuantumCircuit(" in ln and "qasm3" not in ln:
                self.imports.add("from qiskit import QuantumCircuit")
            ln = re.sub(r"\bqc\b", var, ln)
            leftover = [w for w in re.findall(r"\b(_\w+|INPUTS|samplomatic)\b", ln)]
            if leftover:
                raise Unsupported(f"circuit '{name}' uses QWL helpers ({', '.join(sorted(set(leftover)))}) that the "
                                  "listing does not cover")
            if "qiskit." in ln:
                self.imports.add("import qiskit")
            if re.search(r"\bnp\.", ln):
                self.imports.add("import numpy as np")
            if re.search(r"\bmath\.", ln):
                self.imports.add("import math")
            lines.append(ln)
        spec = self.doc["circuits"][name]
        where = f"circuits.{name}"
        qubits = spec.get("qubits")
        if info.source == "ops" and isinstance(qubits, int):
            where += f": {qubits} qubit{'s' if qubits != 1 else ''}"
        elif info.source == "ops" and isinstance(qubits, dict):
            where += ": " + ", ".join(f"{r} ({n} qubit{'s' if n != 1 else ''})" for r, n in qubits.items())
        elif info.source == "qasm3":
            where += ": OpenQASM 3"
        return [f"# {where}"] + params + [self.qasm_block(ln) for ln in lines]

    @staticmethod
    def qasm_block(line) -> str:
        """``x = qasm3.loads('...')`` with the program over several lines, as the YAML has it."""
        import ast

        m = re.fullmatch(r"(\w+) = qasm3\.loads\((.*)\)", line)
        if not m:
            return line
        try:
            program = ast.literal_eval(m.group(2))
        except (ValueError, SyntaxError):
            return line
        if not isinstance(program, str) or '"""' in program or "\\" in program:
            return line
        return f'{m.group(1)} = qasm3.loads("""\n{program.rstrip()}\n""")'

    # ---------------------------------------------------------------- target
    def target(self) -> tuple:
        t = self.doc.get("target") or {}
        if t.get("backend"):
            self.imports.add("from qiskit_ibm_runtime import QiskitRuntimeService")
            name = t["backend"]
            pick = ("service.least_busy(operational=True, simulator=False)" if name == "least_busy"
                    else f"service.backend({name!r})")
            return ([f"# target.backend: {name}, a real IBM quantum computer (running this uses QPU time)",
                     "service = QiskitRuntimeService()      # your saved IBM Quantum account",
                     f"backend = {pick}"], True)
        sim = t.get("sim") or {}
        if sim.get("kind") == "fake":
            fake = sim.get("fake")
            self.imports.add(f"from qiskit_ibm_runtime.fake_provider import {fake}")
            line = f"backend = {fake}()"
            what = f"# target: {fake}, a simulator of an IBM machine, with its noise"
        else:
            self.imports.add("from qiskit_aer import AerSimulator")
            line = "backend = AerSimulator()"
            what = ("# target: the ideal simulator (no noise)" if sim.get("kind", "ideal") == "ideal"
                    else "# target: the Aer simulator")
        return [what, line], False

    # ---------------------------------------------------------------- parameters
    def values(self, pub, task, n_pub) -> tuple:
        """The parameter values of one PUB as Qiskit takes them: -> (lines, the dict's text or None, sweep rank)."""
        bind = pub.get("bind") or {}
        if not bind:
            return [], None, 0
        circuit = self.a.circuits[pub["circuit"]]
        vectors = set(getattr(circuit, "vectors", {}) or {})
        lines, swept, fixed = [], [], []
        for key, value in bind.items():
            var = _ident(f"{key}_values", self.taken, "p")
            if isinstance(value, dict):            # a range: from, to, and points or step
                start, stop = self.expr(value["from"]), self.expr(value["to"])
                self.imports.add("import numpy as np")
                if "step" in value:
                    step = self.expr(value["step"])
                    lines.append(f"{var} = {start} + {step} * np.arange(int(round(({stop} - {start}) / {step})) + 1)")
                else:
                    fn = "np.geomspace" if value.get("log") else "np.linspace"
                    lines.append(f"{var} = {fn}({start}, {stop}, {self.expr(value['points'])})")
                swept.append((key, var))
            elif isinstance(value, list) and key not in vectors:
                self.imports.add("import numpy as np")
                lines.append(f"{var} = np.array({self.expr(value)})")
                swept.append((key, var))
            elif isinstance(value, list) and value and isinstance(value[0], list):
                self.imports.add("import numpy as np")
                lines.append(f"{var} = np.array({self.expr(value)})")       # a vector, swept: one row per point
                swept.append((key, var))
            else:
                fixed.append((key, self.expr(value)))
        grid = pub.get("sweep") == "grid" and len(swept) > 1
        if grid:
            if len(swept) > 2:
                raise Unsupported("a grid of more than two swept parameters, which the listing does not cover")
            self.imports.add("import numpy as np")
            (k1, v1), (k2, v2) = swept
            if k1 in vectors or k2 in vectors:
                raise Unsupported("a grid over a parameter vector, which the listing does not cover")
            lines.append(f"{v1}, {v2} = np.meshgrid({v1}, {v2}, indexing='ij')   # every combination")
            shape = f"{v1}.shape"
        elif swept:
            shape = f"{swept[0][1]}.shape[:1]" if swept[0][0] in vectors else f"{swept[0][1]}.shape"
        rank = 2 if grid else (1 if swept else 0)
        items = []
        for key, var in swept:
            items.append(f"tuple({key}): {var}" if key in vectors else f"{key!r}: {var}")
        for key, val in fixed:
            if swept:                               # Qiskit wants every value with the sweep's shape
                self.imports.add("import numpy as np")
                val = (f"np.broadcast_to({val}, {shape} + (len({key}),))" if key in vectors
                       else f"np.full({shape}, {val})")
            items.append(f"tuple({key}): {val}" if key in vectors else f"{key!r}: {val}")
        return lines, "{" + ", ".join(items) + "}", rank

    # ---------------------------------------------------------------- tasks
    def task(self, t) -> list:
        name, verb = t["name"], t["type"]
        var = _ident(name, self.taken, "result")
        t["_var"] = var
        what = ", ".join(p["circuit"] for p in t["pubs"])
        detail = (f", {t['shots']} shots" if verb == "sample" and "shots" in t else "")
        L = [f"# tasks.{name}: {verb} {what}{detail}"]
        pubs, ranks = [], []
        many = len(t["pubs"]) > 1
        for i, pub in enumerate(t["pubs"]):
            lines, values, rank = self.values(pub, t, i)
            L += lines
            ranks.append(rank)
            isa = self.isa[pub["circuit"]]
            parts = [isa]
            if verb == "estimate":                  # one row per observable, so each pairs with every point
                laid = [f"{self.observables[o]}.apply_layout({isa}.layout)" for o in pub["observables"]]
                column = "[" + ", ".join((f"[{x}]" if rank == 1 else f"[[{x}]]" if rank == 2 else x)
                                         for x in laid) + "]"
                obs_var = _ident(f"{name}_observables" if many else "observables", self.taken, "o")
                L.append(f"{obs_var} = {column}")
                parts.append(obs_var)
            if values:
                val_var = _ident(f"{name}_values" if many else "values", self.taken, "v")
                L.append(f"{val_var} = {values}")
                parts.append(val_var)
            pubs.append(f"({', '.join(parts)})" if len(parts) > 1 else isa)
        t["_ranks"] = ranks
        args = []
        if verb == "sample" and "shots" in t:
            args.append(f"shots={self.expr(t['shots'])}")
        if verb == "estimate" and "precision" in t:
            args.append(f"precision={self.expr(t['precision'])}")
        prim = "Sampler" if verb == "sample" else "Estimator"
        self.imports.add(f"from qiskit_ibm_runtime import {prim}V2 as {prim}")
        options = {} if self.aer else dict(t.get("options") or {})
        if self.aer and t.get("options"):
            L.append(f"# (the workload's options, {', '.join(t['options'])}, are for a real machine: left out here)")
        make = f"{prim}(mode=backend" + (f", options={options!r})" if options else ")")
        L.append(f"{prim.lower()} = {make}")
        L.append(f"{var} = {prim.lower()}.run([{', '.join(pubs)}]{''.join(', ' + x for x in args)}).result()")
        return L

    # ---------------------------------------------------------------- outputs
    def output(self, name, expr, tasks) -> list:
        var = _ident(name, self.taken, "out")
        m = re.fullmatch(r"\$\{tasks\.(\w+)\.(counts|registers|values|std_errors)((?:\[-?\d+\]|\.\w+)*)\}", str(expr))
        head = [f"# outputs.{name}: {expr}"]
        if not m or m.group(1) not in tasks:
            return head + [f"# (QWL works this out from the results above)"]
        t, what, rest = tasks[m.group(1)], m.group(2), m.group(3)
        steps = re.findall(r"\[(-?\d+)\]|\.(\w+)", rest)
        pub = 0
        if not t["single"]:
            if not steps or not steps[0][0]:
                return head + [f"# (one value per circuit of tasks.{t['name']}: {t['_var']}[0], {t['_var']}[1], ...)"]
            pub = int(steps[0][0])
            steps = steps[1:]
        rank = t["_ranks"][pub]
        res = f"{t['_var']}[{pub}]"
        if what in ("counts", "registers"):
            if what == "registers":
                if not steps or not steps[0][1]:
                    return head + ["# (the counts of each classical register, as below for one of them)"]
                data, steps = f"{res}.data.{steps[0][1]}", steps[1:]
            else:
                data = f"{res}.join_data()"
            if steps and steps[0][0] and rank == 1:
                return head + [f"{var} = {data}.get_counts({steps[0][0]})", f"print({name!r}, {var})"]
            if steps:
                return head + [f"# (QWL works this out from the results above)"]
            if rank == 0:
                return head + [f"{var} = {data}.get_counts()", f"print({name!r}, {var})"]
            if rank == 1:
                return head + [f"{var} = [{data}.get_counts(i) for i in range({res}.data.shape[0])]   # one per point",
                               f"print({name!r}, {var})"]
            return head + [f"{var} = [[{data}.get_counts((i, j)) for j in range({res}.data.shape[1])]",
                           f"        for i in range({res}.data.shape[0])]", f"print({name!r}, {var})"]
        names = t["pubs"][pub]["observables"]
        field = "evs" if what == "values" else "stds"
        if not steps:                                  # all of them, by observable name
            return head + [f"{var} = dict(zip({names!r}, {res}.data.{field}.tolist()))", f"print({name!r}, {var})"]
        if not steps[0][1]:
            return head + [f"# (QWL works this out from the results above)"]
        if steps[0][1] not in names:
            return head + [f"# (QWL works this out from the results above)"]
        k = names.index(steps[0][1])
        value = f"{res}.data.{field}[{k}]" + (".tolist()" if rank else "")
        return head + [f"{var} = {value}", f"print({name!r}, {var})"]

    # ---------------------------------------------------------------- the whole
    def build(self) -> str:
        doc = self.doc
        target, hardware = self.target()
        kind = (doc.get("target") or {}).get("sim", {}).get("kind", "ideal")
        self.aer = not hardware and kind != "fake"   # an Aer simulator: the options for a real machine are left out
        for name in self.a.circuits:
            self.names[name] = _ident(name, self.taken, "circuit")
        for name in (doc.get("observables") or {}):
            self.observables[name] = _ident(name, self.taken, "observable")
        circuits = []
        for name in self.a.circuits:
            circuits += self.circuit(name) + [""]
        observables = []
        if self.observables:
            self.imports.add("from qiskit.quantum_info import SparsePauliOp")
            observables.append("# observables")
            for name, spec in doc["observables"].items():
                var = self.observables[name]
                if "paulis" in spec:
                    terms = ", ".join(f"({k!r}, {self.expr(v)})" for k, v in spec["paulis"].items())
                    observables.append(f"{var} = SparsePauliOp.from_list([{terms}])")
                else:
                    terms = ", ".join(f"({s[0]!r}, {s[1]!r}, {self.expr(s[2])})" for s in spec["sparse"])
                    observables.append(f"{var} = SparsePauliOp.from_sparse_list([{terms}], "
                                       f"num_qubits={self.expr(spec['num_qubits'])})")
            observables.append("")
        used = []
        for t in doc.get("tasks") or []:
            for p in t["pubs"]:
                if p["circuit"] not in used:
                    used.append(p["circuit"])
        self.imports.add("from qiskit.transpiler import generate_preset_pass_manager")
        level = ((doc.get("target") or {}).get("transpile") or {}).get("optimization_level")
        pm_args = ["backend=backend"] + ([f"optimization_level={level}"] if level is not None else [])
        compile_lines = ["# compile each circuit for the backend",
                         f"pm = generate_preset_pass_manager({', '.join(pm_args)})"]
        for name in used:
            self.isa[name] = _ident(f"{self.names[name]}_isa", self.taken, "c")
            compile_lines.append(f"{self.isa[name]} = pm.run({self.names[name]})")
        compile_lines.append("")
        task_lines, tasks = [], {}
        for t in doc.get("tasks") or []:
            task_lines += self.task(t) + [""]
            tasks[t["name"]] = t
        output_lines = []
        for name, expr in (doc.get("outputs") or {}).items():
            output_lines += self.output(name, expr, tasks)
        inputs = []
        if self.used_inputs:
            inputs = ["# inputs"] + [f"{k} = {self.inputs[k]!r}" for k in self.used_inputs] + [""]
        grouped = {}
        for line in self.imports:
            if line.startswith("from "):
                module, name = line[5:].split(" import ", 1)
                grouped.setdefault(module, []).append(name)
        imports = sorted(i for i in self.imports if i.startswith("import ")) + \
            [f"from {m} import {', '.join(sorted(names))}" for m, names in sorted(grouped.items())]
        from . import __version__

        header = [f"# The Qiskit code behind QWL workload '{doc['name']}' (QWL {__version__})"]
        if hardware:
            header.append("# It runs on a real quantum computer: QWL's plan and approval do not apply to it.")
        body = header + imports + [""] + inputs + circuits + observables + target + [""] + compile_lines + \
            task_lines + output_lines
        return "\n".join(body).rstrip() + "\n"


def listing(a, inputs=None) -> str:
    """The short Qiskit listing of the analysed workload ``a``. Raises Unsupported with the reason."""
    return _Listing(a, inputs).build()
