"""Inline circuits: check ``ops`` and lower them to QuantumCircuit calls.

One traversal does both jobs, so what validates is exactly what is generated.
"""

from __future__ import annotations

import keyword
import re
from dataclasses import dataclass, field

from .gates import BARE_OPS, GATES, STRUCTURAL
from .refs import RefError, compile_param_expr, emit, split_gate_key, whole_ref

_BIT_RE = re.compile(r"^([a-z][a-z0-9_]*)(?:\[(\d+)\])?$")
_COND_RE = re.compile(r"^\s*([a-z][a-z0-9_]*(?:\[\d+\])?|\d+)\s*==\s*(\d+)\s*$")
_ANNOTATIONS = {
    "twirl": ("Twirl", {"group", "dressing", "decomposition"}),
    "inject_noise": ("InjectNoise", {"ref", "modifier_ref", "site"}),
    "change_basis": ("ChangeBasis", {"decomposition", "mode", "ref", "dressing"}),
}


@dataclass
class CircuitInfo:
    name: str
    source: str
    qregs: dict | None = None      # register name -> size, None if not statically known
    cregs: dict | None = None
    scalars: set = field(default_factory=set)
    vectors: dict = field(default_factory=dict)
    params_known: bool = False     # True when the full parameter list is declared (ops source)
    has_measure: bool | None = None  # None = unknown (external source)
    has_boxes: bool = False
    has_boxing: bool = False
    dynamic: bool = False
    uses_loops: bool = False
    needs_samplomatic: bool = False
    imports: set = field(default_factory=set)
    own_code: bool = False         # code of the workload's own builds it: a function, or a custom instruction
    calls: list = field(default_factory=list)  # the callables it names: {"where", "what", "ref", "args"}
    body: list = field(default_factory=list)   # python lines, building ``qc``
    problems: list = field(default_factory=list)

    @property
    def n_qubits(self):
        return None if self.qregs is None else sum(self.qregs.values())

    @property
    def boxed(self):
        return self.has_boxes or self.has_boxing

    def param_names(self):
        return set(self.scalars) | set(self.vectors)


def _registers(value, default_name):
    """-> (static mapping or None, python expression list)."""
    if value is None:
        return {}, []
    if isinstance(value, int):
        return {default_name: value}, [(default_name, repr(value))]
    if isinstance(value, dict):
        return dict(value), [(k, repr(v)) for k, v in value.items()]
    return None, [(default_name, emit(value))]  # a reference


def delay_duration_problem(value, unit):
    """Why Qiskit would refuse this duration of a delay, or None. A delay lasts a number of at least 0, and a whole
    number when it is counted in dt."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf")):
        return "a delay lasts a number, such as 16, or a reference to an input"
    if value < 0:
        return "a delay cannot last less than 0"
    if unit == "dt" and not float(value).is_integer():
        return "a delay counted in dt lasts a whole number; give a whole number, or a unit such as ns"
    return None


def _width(ref, regs):
    """How many bits a reference names: 1 for a single bit, the size of a whole register, None when not known."""
    if isinstance(ref, bool) or not isinstance(ref, (int, str)):
        return None
    if isinstance(ref, int):
        return 1
    m = _BIT_RE.match(ref)
    if not m:
        return None
    if m.group(2) is not None:
        return 1
    size = regs.get(m.group(1)) if isinstance(regs, dict) else None
    return size if isinstance(size, int) and not isinstance(size, bool) else None


def measure_size_problem(qubit, clbit, qregs, cregs):
    """Why Qiskit would refuse to measure ``qubit`` into ``clbit``, or None. A whole register of qubits is read into
    a register of the same size. (One qubit may be read into a whole register: each of its bits gets the result.)"""
    nq, nc = _width(qubit, qregs), _width(clbit, cregs)
    if nq is None or nc is None or nq == nc or nq == 1:
        return None
    into = (f"register '{clbit}' has {nc} bit{'' if nc == 1 else 's'}" if isinstance(clbit, str) and "[" not in clbit
            else f"{clbit!r} is a single classical bit")
    return (f"register '{qubit}' has {nq} qubits and {into}; measure a register into a register of the same size, "
            f"or one qubit at a time, such as {{'{qubit}[0]': 0}}")


class _Lower:
    def __init__(self, info: CircuitInfo):
        self.i = info
        self.path = f"circuits.{info.name}"
        self.used = set()      # (parameter, "") and (vector, "index"), as the gates use them

    def err(self, where, msg):
        self.i.problems.append(f"{self.path}.{where}: {msg}")

    # -- bits ---------------------------------------------------------------
    def bit(self, ref, kind, where, allow_register=True):
        regs = self.i.qregs if kind == "q" else self.i.cregs
        var = "qr" if kind == "q" else "cr"
        noun = "qubit" if kind == "q" else "clbit"
        if isinstance(ref, bool) or not isinstance(ref, (int, str)):
            self.err(where, f"expected a {noun} index or 'register[i]', got {ref!r}")
            return "0"
        if isinstance(ref, int):
            if regs is not None:
                total = sum(regs.values())
                if not 0 <= ref < total:
                    self.err(where, f"{noun} {ref} is out of range; the circuit has {total} {noun}s")
            return repr(ref)
        m = _BIT_RE.match(ref)
        if not m:
            self.err(where, f"cannot read {noun} reference '{ref}'")
            return "0"
        reg, idx = m.group(1), m.group(2)
        if regs is not None and reg not in regs:
            self.err(where, f"no {'quantum' if kind == 'q' else 'classical'} register '{reg}' (have {sorted(regs) or 'none'})")
            return "0"
        if idx is None:
            if not allow_register:
                self.err(where, f"'{ref}' names a whole register; a single {noun} is needed here")
            return f"{var}[{reg!r}]"
        if regs is not None and int(idx) >= regs[reg]:
            self.err(where, f"'{ref}' is out of range; register '{reg}' has {regs[reg]} bits")
        return f"{var}[{reg!r}][{idx}]"

    def bits(self, value, kind, where):
        if isinstance(value, list):
            return [self.bit(v, kind, where) for v in value]
        return [self.bit(value, kind, where)]

    def cond(self, text, where):
        m = _COND_RE.match(str(text))
        if not m:
            self.err(where, f"condition '{text}' must look like 'c[0] == 1' or 'creg == 3'")
            return "(0, 0)"
        lhs = int(m.group(1)) if m.group(1).isdigit() else m.group(1)
        return f"({self.bit(lhs, 'c', where)}, {int(m.group(2))})"

    # -- ops ----------------------------------------------------------------
    def ops(self, ops, where, depth):
        pad = "    " * depth
        out = []
        if not isinstance(ops, list) or not ops:
            self.err(where, "expected a non-empty list of ops")
            return [pad + "pass"]
        for n, op in enumerate(ops):
            out.extend(self.op(op, f"{where}[{n}]", depth))
        return out

    def op(self, op, where, depth):
        pad = "    " * depth
        i = self.i
        if isinstance(op, str):
            if op == "measure_all":
                i.has_measure = True
                return [pad + "qc.measure_all()"]
            if op == "barrier":
                return [pad + "qc.barrier()"]
            self.err(where, f"unknown op '{op}'; bare ops are {sorted(BARE_OPS)}, gates are written 'name: qubits'")
            return []
        if not isinstance(op, dict):
            self.err(where, "an op is a string or a single-key mapping")
            return []
        keys = set(map(str, op))
        if "if" in op:
            return self._if(op, where, depth, keys)
        if "for" in op or "while" in op:
            return self._loop(op, where, depth, keys)
        if "box" in op:
            return self._box(op, where, depth, keys)
        if len(op) != 1:
            self.err(where, f"an op has exactly one key, got {sorted(keys)}")
            return []
        (key, val), = op.items()
        try:
            name, args = split_gate_key(key)
        except RefError as e:
            self.err(where, str(e))
            return []
        if name == "measure":
            return self._measure(val, where, pad)
        if name == "reset":
            return [pad + f"qc.reset({q})" for q in self.bits(val, "q", where)]
        if name == "barrier":
            return [pad + f"qc.barrier({', '.join(self.bits(val, 'q', where))})"]
        if name == "delay":
            return self._delay(val, where, pad)
        if name == "instruction":
            return self._instruction(val, where, pad)
        if name not in GATES:
            hint = ""
            import difflib
            alias = {"cnot": "cx", "toffoli": "ccx", "ccnot": "ccx", "i": "id", "phase": "p", "fredkin": "cswap",
                     "u3": "u", "v": "sx"}
            close = [alias[name]] if name in alias else \
                difflib.get_close_matches(name, list(GATES) + sorted(STRUCTURAL), n=1)
            if close:
                hint = f" Did you mean '{close[0]}'?"
            self.err(where, f"unknown gate '{name}'.{hint}")
            return []
        n_params, n_qubits = GATES[name]
        if len(args) != n_params:
            self.err(where, f"gate '{name}' takes {n_params} parameter(s), got {len(args)}")
            return []
        py_args = []
        for a in args:
            try:
                py_args.append(compile_param_expr(a, i.scalars, i.vectors))
                self.used.update(re.findall(r"P\['([a-z][a-z0-9_]*)'\](?:\[(\d+)\])?", py_args[-1]))
            except RefError as e:
                self.err(where, str(e))
                py_args.append("0")
        if n_qubits == 1:
            qs = self.bits(val, "q", where)
            target = qs[0] if len(qs) == 1 else "[" + ", ".join(qs) + "]"
            py_args.append(target)
        else:
            if not isinstance(val, list) or len(val) != n_qubits:
                self.err(where, f"gate '{name}' acts on {n_qubits} qubits; give a list of {n_qubits}")
                return []
            qs = [self.bit(v, "q", where, allow_register=False) for v in val]
            if len(set(qs)) != len(qs):
                self.err(where, f"gate '{name}' is applied to the same qubit twice")
            py_args.extend(qs)
        return [pad + f"qc.{name}({', '.join(py_args)})"]

    def _measure(self, val, where, pad):
        i = self.i
        i.has_measure = True
        if not isinstance(val, dict) or not val:
            self.err(where, "measure takes a mapping of qubit to clbit, e.g. {0: 0} or {q: c}")
            return []
        if i.cregs is not None and not i.cregs:
            self.err(where, "measure needs classical bits; declare 'clbits' on the circuit")
            return []
        for q, c in val.items():
            problem = measure_size_problem(q, c, i.qregs, i.cregs)
            if problem:
                self.err(where, f"measure: {problem}")
        return [pad + f"qc.measure({self.bit(q, 'q', where)}, {self.bit(c, 'c', where)})" for q, c in val.items()]

    def _only(self, val, takes, says, where):
        """A key the operation does not take is refused, and not dropped: a misspelled `unit` would otherwise mean dt."""
        extra = sorted(str(k) for k in val if k not in takes)
        if extra:
            self.err(where, f"{says}; unknown key(s) {extra}")

    def _delay(self, val, where, pad):
        if not isinstance(val, dict) or "duration" not in val or "qubits" not in val:
            self.err(where, "delay takes {duration, qubits, unit?}")
            return []
        self._only(val, ("duration", "qubits", "unit"), "delay takes {duration, qubits, unit?}", where)
        unit = val.get("unit", "dt")
        if unit not in ("dt", "s", "ms", "us", "ns", "ps"):
            self.err(where, f"unknown delay unit '{unit}'")
        problem = delay_duration_problem(val["duration"], unit)
        if problem and not (isinstance(val["duration"], str) and whole_ref(val["duration"]) is not None):
            self.err(where, f"delay duration {val['duration']!r}: {problem}")
        return [pad + f"qc.delay({emit(val['duration'])}, {q}, unit={unit!r})" for q in self.bits(val["qubits"], "q", where)]

    def _instruction(self, val, where, pad):
        if not isinstance(val, dict) or "python" not in val or "qubits" not in val:
            self.err(where, "instruction takes {python: 'module:Class', qubits, clbits?, args?}")
            return []
        self._only(val, ("python", "qubits", "clbits", "args"), "instruction takes {python: 'module:Class', qubits, clbits?, args?}", where)
        cls = str(val["python"])
        if ":" not in cls:
            self.err(where, "instruction.python must be 'module:Class'")
            return []
        self.i.own_code = True
        self.i.calls.append({"where": f"{self.path}.{where}", "what": "instruction", "ref": cls,
                             "args": sorted(val.get("args") or {})})
        qs = ", ".join(self.bits(val["qubits"], "q", where))
        cs = ", ".join(self.bits(val.get("clbits", []), "c", where)) if val.get("clbits") is not None else ""
        if val.get("clbits"):
            self.i.has_measure = True
        kwargs = ", ".join(f"{k}={emit(v)}" for k, v in (val.get("args") or {}).items())
        return [pad + f"qc.append(_function({cls!r})({kwargs}), [{qs}], [{cs}])"]

    def _if(self, op, where, depth, keys):
        pad = "    " * depth
        if not keys <= {"if", "then", "else"} or "then" not in op:
            self.err(where, "an 'if' op has keys: if, then, else (optional)")
            return []
        self.i.dynamic = True
        cond = self.cond(op["if"], where)
        if "else" in op:
            return ([pad + f"with qc.if_test({cond}) as _else{depth}:"] + self.ops(op["then"], where + ".then", depth + 1)
                    + [pad + f"with _else{depth}:"] + self.ops(op["else"], where + ".else", depth + 1))
        return [pad + f"with qc.if_test({cond}):"] + self.ops(op["then"], where + ".then", depth + 1)

    def _loop(self, op, where, depth, keys):
        pad = "    " * depth
        kind = "for" if "for" in op else "while"
        if keys != {kind, "do"}:
            self.err(where, f"a '{kind}' op has exactly the keys: {kind}, do")
            return []
        self.i.dynamic = True
        self.i.uses_loops = True
        if kind == "while":
            head = f"with qc.while_loop({self.cond(op['while'], where)}):"
        else:
            count = op["for"]
            if isinstance(count, int) and not isinstance(count, bool) or whole_ref(count):
                head = f"with qc.for_loop(range({emit(count)})):"
            else:
                self.err(where, "'for' takes the number of times to run the body, e.g. 'for: 5' "
                                "or 'for: ${inputs.rounds}'")
                return []
        return [pad + head] + self.ops(op["do"], where + ".do", depth + 1)

    def _box(self, op, where, depth, keys):
        pad = "    " * depth
        if not keys <= {"box", "annotations"}:
            self.err(where, "a 'box' op has keys: box, annotations (optional)")
            return []
        self.i.has_boxes = True
        anns = []
        for n, a in enumerate(op.get("annotations") or []):
            name, args = (a, {}) if isinstance(a, str) else (next(iter(a.items())) if isinstance(a, dict) and len(a) == 1 else (None, None))
            if name not in _ANNOTATIONS or not isinstance(args, dict):
                self.err(f"{where}.annotations[{n}]", f"expected one of {sorted(_ANNOTATIONS)} (optionally with arguments)")
                continue
            cls, allowed = _ANNOTATIONS[name]
            bad = set(args) - allowed
            if bad:
                self.err(f"{where}.annotations[{n}]", f"{name} does not accept {sorted(bad)}; allowed: {sorted(allowed)}")
            if name == "inject_noise" and "ref" not in args:
                self.err(f"{where}.annotations[{n}]", "inject_noise needs 'ref'")
            self.i.needs_samplomatic = True
            anns.append(f"samplomatic.{cls}({', '.join(f'{k}={emit(v)}' for k, v in args.items())})")
        head = f"with qc.box(annotations=[{', '.join(anns)}]):" if anns else "with qc.box():"
        return [pad + head] + self.ops(op["box"], where + ".box", depth + 1)


def analyze_circuit(name: str, spec: dict) -> CircuitInfo:
    """Check one circuit definition and produce the Python that builds it."""
    source = next((k for k in ("ops", "qasm3", "qasm_file", "qpy_file", "library", "python") if k in spec), "ops")
    info = CircuitInfo(name=name, source=source)
    info.has_boxing = bool(spec.get("boxing"))
    if info.has_boxing:
        info.needs_samplomatic = True
    path = f"circuits.{name}"

    if source != "ops":
        for k in ("qubits", "clbits", "parameters"):
            if k in spec:
                info.problems.append(f"{path}.{k}: only meaningful with an 'ops' source")
        info.qregs = info.cregs = None
        b = info.body
        if source == "qasm3":
            info.imports.add("import qiskit.qasm3")
            b.append(f"qc = qiskit.qasm3.loads({spec['qasm3']!r})")
            info.dynamic = any(tok in spec["qasm3"] for tok in ("if ", "if(", "while", "for "))
            info.has_measure = "measure" in spec["qasm3"]
            info.has_boxes = bool(re.search(r"\bbox\b", spec["qasm3"]))
        elif source == "qasm_file":
            b.append(f"qc = _load_qasm(_path({spec['qasm_file']!r}))")
        elif source == "qpy_file":
            info.imports.add("import qiskit.qpy")
            b.append(f"with open(_path({spec['qpy_file']!r}), 'rb') as fh:")
            b.append(f"    qc = qiskit.qpy.load(fh)[{int(spec.get('index', 0))}]")
        elif source == "library":
            info.imports.add("import qiskit.circuit.library")
            kwargs = ", ".join(f"{k}={emit(v)}" for k, v in (spec["library"].get("args") or {}).items())
            b.append(f"qc = qiskit.circuit.library.{spec['library']['name']}({kwargs})")
            if not re.match(r"^[A-Za-z_]\w*$", spec["library"]["name"]):
                info.problems.append(f"{path}.library.name: not a valid identifier")
        elif source == "python":
            info.own_code = True
            info.calls.append({"where": path, "what": "python", "ref": spec["python"],
                               "args": sorted(spec.get("args") or {})})
            kwargs = ", ".join(f"{k}={emit(v)}" for k, v in (spec.get("args") or {}).items())
            b.append(f"qc = _function({spec['python']!r})({kwargs})")
        if spec.get("measure_all"):
            b.append("qc = qc.copy()")
            b.append("qc.measure_all()")
            info.has_measure = True
        return info

    for k in ("args", "index"):
        if k in spec:
            info.problems.append(f"{path}.{k}: not meaningful with an 'ops' source")
    if "qubits" not in spec:
        info.problems.append(f"{path}: an 'ops' circuit must declare 'qubits'")
    info.qregs, qexpr = _registers(spec.get("qubits"), "q")
    info.cregs, cexpr = _registers(spec.get("clbits"), "c")
    info.params_known = True
    for p in spec.get("parameters") or []:
        pname = p if isinstance(p, str) else p["vector"]
        if pname in info.scalars or pname in info.vectors or pname == "pi":
            info.problems.append(f"{path}.parameters: '{pname}' is declared twice or reserved")
        elif keyword.iskeyword(pname):     # an angle is read as a Python expression, where such a word is not a name
            info.problems.append(f"{path}.parameters: '{pname}' is a word of Python, so an angle cannot use it; "
                                 f"choose another name, such as '{pname}_'")
        if isinstance(p, str):
            info.scalars.add(p)
        else:
            info.vectors[p["vector"]] = p["length"]
    info.has_measure = False
    lower = _Lower(info)
    ops_lines = lower.ops(spec.get("ops"), "ops", 0)
    # A run gives a value to each parameter of the circuit it built, and Qiskit only keeps the ones a gate uses.
    for s in sorted(info.scalars):
        if (s, "") not in lower.used:
            info.problems.append(f"{path}.parameters: no gate uses '{s}'; remove it, since a run cannot give it a value")
    for v, n in sorted(info.vectors.items()):
        idle = [f"{v}[{k}]" for k in range(n if isinstance(n, int) else 0) if (v, str(k)) not in lower.used]
        if idle:
            info.problems.append(f"{path}.parameters: no gate uses {', '.join(idle)}; a run gives a value to each "
                                 f"element of '{v}', so every one has to be used")
    if spec.get("measure_all"):
        ops_lines.append("qc.measure_all()")
        info.has_measure = True

    b = info.body
    regs = [f"qiskit.QuantumRegister({e}, {n!r})" for n, e in qexpr] + [f"qiskit.ClassicalRegister({e}, {n!r})" for n, e in cexpr]
    b.append(f"qc = qiskit.QuantumCircuit({', '.join(regs)}, name={name!r})")
    text = "\n".join(ops_lines)
    if "qr[" in text:
        b.append("qr = {r.name: r for r in qc.qregs}")
    if "cr[" in text:
        b.append("cr = {r.name: r for r in qc.cregs}")
    if info.scalars or info.vectors:
        items = [f"{s!r}: qiskit.circuit.Parameter({s!r})" for s in sorted(info.scalars)]
        items += [f"{v!r}: qiskit.circuit.ParameterVector({v!r}, {n})" for v, n in sorted(info.vectors.items())]
        b.append("P = {" + ", ".join(items) + "}")
    b.extend(ops_lines)
    if info.needs_samplomatic:
        info.imports.add("import samplomatic")
    return info
