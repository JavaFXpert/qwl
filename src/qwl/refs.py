"""References (``${...}``) and gate-parameter expressions.

Reference grammar::

    ref   := "${" root ("." ident | "[" int "]" | "['" text "']")* "}"
    root  := inputs | tasks | circuits | observables | target | loop | task | env

References only select values, never call anything. ``.name`` reads a mapping
key when the value is a mapping and an attribute otherwise; ``[i]`` indexes.
They are lowered to Python expressions in the generated script.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

REF_RE = re.compile(r"\$\{([^{}]+)\}")
_SEG_RE = re.compile(r"\.([A-Za-z_][A-Za-z0-9_]*)|\[(-?\d+)\]|\['([^']*)'\]|\[\"([^\"]*)\"\]")
_ROOT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

ROOTS = {"inputs", "tasks", "circuits", "observables", "target", "loop", "env", "task"}

# Outputs each task type publishes under ${tasks.<name>.<output>}.
TASK_OUTPUTS = {
    "sample": {"result", "counts", "samples", "registers", "job_id"},
    "estimate": {"result", "values", "std_errors", "job_id"},
    "execute": {"result", "counts", "job_id"},
    "learn_noise": {"result", "noise_maps", "job_id"},
    "calibrate": {"job_id"},
    "minimize": {"parameters", "value", "evaluations", "history"},
    "compute": {"result"},
    "launch": {"result"},
    "invoke": {"result", "job_id"},
    "repeat": {"iterations", "state", "converged"},
}


# Facts the code generator knows statically; lets ${target.backend_name} lower to a literal.
STATIC = {"backend_name": None}


class RefError(ValueError):
    pass


@dataclass(frozen=True)
class Ref:
    root: str
    path: tuple  # of ("attr", name) | ("idx", int) | ("key", str)
    text: str

    @property
    def head(self):
        """First path element name, e.g. the task name for ${tasks.x...}."""
        return self.path[0][1] if self.path else None


def parse_ref(body: str) -> Ref:
    body = body.strip()
    m = _ROOT_RE.match(body)
    if not m:
        raise RefError(f"malformed reference '${{{body}}}'")
    root = m.group(0)
    if root not in ROOTS:
        raise RefError(f"unknown reference root '{root}' in '${{{body}}}' (expected one of {sorted(ROOTS)})")
    pos, path = m.end(), []
    while pos < len(body):
        s = _SEG_RE.match(body, pos)
        if not s:
            raise RefError(
                f"malformed reference '${{{body}}}' near '{body[pos:]}': only .name and [index] access are allowed"
            )
        if s.group(1) is not None:
            path.append(("attr", s.group(1)))
        elif s.group(2) is not None:
            path.append(("idx", int(s.group(2))))
        else:
            path.append(("key", s.group(3) if s.group(3) is not None else s.group(4)))
        pos = s.end()
    return Ref(root, tuple(path), "${" + body + "}")


def find_refs(value) -> list[Ref]:
    """All references anywhere inside a YAML value."""
    out = []
    if isinstance(value, str):
        out.extend(parse_ref(m.group(1)) for m in REF_RE.finditer(value))
    elif isinstance(value, dict):
        for k, v in value.items():
            out.extend(find_refs(k))
            out.extend(find_refs(v))
    elif isinstance(value, (list, tuple)):
        for v in value:
            out.extend(find_refs(v))
    return out


def whole_ref(value) -> Ref | None:
    """The reference if ``value`` is exactly one ``${...}``, else None."""
    if isinstance(value, str):
        m = REF_RE.fullmatch(value.strip())
        if m:
            return parse_ref(m.group(1))
    return None


def _walk(expr: str, path) -> str:
    """Apply a selection path. ``.name`` reads a mapping key or else an attribute."""
    for kind, v in path:
        expr = f"_get({expr}, {v!r})" if kind == "attr" else f"{expr}[{v!r}]"
    return expr


def ref_to_python(ref: Ref) -> str:
    """Lower a reference to a Python expression valid inside generated task code."""
    p = ref.path
    if ref.root == "inputs":
        _need(ref, 1)
        return _walk(f"INPUTS[{p[0][1]!r}]", p[1:])
    if ref.root == "env":
        _need(ref, 1)
        return f"os.environ[{p[0][1]!r}]"
    if ref.root == "tasks":
        _need(ref, 2)
        return _walk(f"S[{p[0][1]!r}][{p[1][1]!r}]", p[2:])
    if ref.root == "circuits":
        _need(ref, 1)
        form = p[1][1] if len(p) > 1 else "logical"
        fn = {"logical": "_circuit", "isa": "_isa", "boxed": "_boxed"}.get(form)
        if fn is None or len(p) > 2:
            raise RefError(f"{ref.text}: use ${{circuits.<name>}}, .isa or .boxed")
        return f"{fn}({p[0][1]!r})"
    if ref.root == "observables":
        _need(ref, 1)
        return _walk(f"_observable({p[0][1]!r})", p[1:])
    if ref.root == "target":
        _need(ref, 1)
        if p[0][1] == "backend":
            return _walk("_backend()", p[1:])
        if p[0][1] == "backend_name":
            return repr(STATIC["backend_name"]) if STATIC.get("backend_name") else "_backend().name"
        raise RefError(f"{ref.text}: use ${{target.backend}} or ${{target.backend_name}}")
    if ref.root == "task":
        if len(p) != 1 or p[0][1] != "dir":
            raise RefError(f"{ref.text}: use ${{task.dir}}")
        return "_dir"
    if ref.root == "loop":
        _need(ref, 1)
        if p[0][1] == "index":
            return "_loop['index']"
        if p[0][1] == "state":
            _need(ref, 2)
            return _walk(f"_loop['state'][{p[1][1]!r}]", p[2:])
        raise RefError(f"{ref.text}: use ${{loop.index}} or ${{loop.state.<name>}}")
    raise RefError(f"cannot lower {ref.text}")


def _need(ref: Ref, n: int):
    if len(ref.path) < n:
        raise RefError(f"incomplete reference {ref.text}")


def emit(value, indent: int = 0) -> str:
    """Lower any YAML value (possibly containing references) to Python source."""
    r = whole_ref(value)
    if r is not None:
        return ref_to_python(r)
    if isinstance(value, str):
        parts, pos = [], 0
        for m in REF_RE.finditer(value):
            if m.start() > pos:
                parts.append(repr(value[pos:m.start()]))
            parts.append(f"str({ref_to_python(parse_ref(m.group(1)))})")
            pos = m.end()
        if not parts:
            return repr(value)
        if pos < len(value):
            parts.append(repr(value[pos:]))
        return " + ".join(parts)
    if isinstance(value, dict):
        if not value:
            return "{}"
        return "{" + ", ".join(f"{emit(k)}: {emit(v)}" for k, v in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(emit(v) for v in value) + "]"
    return repr(value)


# ---------------------------------------------------------------------------
# Gate parameter expressions:  rz(2*theta + pi/4)
# ---------------------------------------------------------------------------

_GATE_KEY_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:\((.*)\))?\s*$", re.S)
_ALLOWED_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Load,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.USub, ast.UAdd, ast.Subscript,
)


def split_gate_key(key: str):
    """'rz(theta, 0.1)' -> ('rz', ['theta', '0.1']);  'h' -> ('h', [])."""
    m = _GATE_KEY_RE.match(str(key))
    if not m:
        raise RefError(f"malformed op '{key}'")
    name, body = m.group(1), m.group(2)
    if body is None or not body.strip():
        return name, []
    args, depth, cur = [], 0, ""
    for ch in body:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            args.append(cur.strip())
            cur = ""
        else:
            cur += ch
    args.append(cur.strip())
    return name, args


def compile_param_expr(text: str, scalars: set, vectors: dict) -> str:
    """Validate an angle expression and lower it to Python.

    Allowed: numbers, ``pi``, declared parameters, ``vec[i]``, + - * / ** and
    parentheses, and ``${inputs.x}`` references. Returns Python source in which
    circuit parameters appear as entries of the local dict ``P``.
    """
    subs = {}

    def _sub(m):
        key = f"__ref{len(subs)}__"
        ref = parse_ref(m.group(1))
        if ref.root != "inputs":
            raise RefError(f"only ${{inputs.*}} may appear inside an expression, got {ref.text}")
        subs[key] = ref_to_python(ref)
        return key

    src = REF_RE.sub(_sub, str(text))
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as e:
        raise RefError(f"cannot parse expression '{text}': {e.msg}") from None
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise RefError(f"'{text}': {type(node).__name__} is not allowed in an expression")
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
            raise RefError(f"'{text}': only numeric constants are allowed")

    class T(ast.NodeTransformer):
        def visit_Subscript(self, node):
            if not (isinstance(node.value, ast.Name) and node.value.id in vectors):
                raise RefError(f"'{text}': indexing is only allowed on declared parameter vectors")
            if not (isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int)):
                raise RefError(f"'{text}': vector index must be an integer literal")
            name, i = node.value.id, node.slice.value
            if not 0 <= i < vectors[name]:
                raise RefError(f"'{text}': index {i} out of range for vector '{name}' of length {vectors[name]}")
            return ast.copy_location(
                ast.Subscript(
                    value=ast.Subscript(value=ast.Name(id="P", ctx=ast.Load()), slice=ast.Constant(name), ctx=ast.Load()),
                    slice=ast.Constant(i), ctx=ast.Load()), node)

        def visit_Name(self, node):
            if node.id == "pi":
                return ast.copy_location(ast.Attribute(value=ast.Name(id="np", ctx=ast.Load()), attr="pi", ctx=ast.Load()), node)
            if node.id in subs:
                return node
            if node.id in scalars:
                return ast.copy_location(
                    ast.Subscript(value=ast.Name(id="P", ctx=ast.Load()), slice=ast.Constant(node.id), ctx=ast.Load()), node)
            if node.id in vectors:
                raise RefError(f"'{text}': '{node.id}' is a parameter vector; index it, e.g. {node.id}[0]")
            raise RefError(f"'{text}': unknown name '{node.id}' (declare it under the circuit's 'parameters')")

    out = ast.unparse(ast.fix_missing_locations(T().visit(tree)))
    for key, py in subs.items():
        out = out.replace(key, py)
    return out


def emit_number(value) -> str:
    """Lower a numeric value to Python: a number, an expression such as ``pi/2``, a reference, or lists of these."""
    if isinstance(value, bool) or value is None:
        raise RefError(f"expected a number, got {value!r}")
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(emit_number(v) for v in value) + "]"
    if isinstance(value, str):
        if whole_ref(value) is not None:
            return emit(value)
        return compile_param_expr(value, set(), {})
    raise RefError(f"expected a number, got {value!r}")


def number_expr(text):
    """The number that a constant expression such as ``pi/3`` or ``2**10`` stands for, or None.

    Allowed: numbers, ``pi``, + - * / ** and parentheses; nothing else (no names, calls or
    references), so a value that only looks like arithmetic is left alone. Used for input
    values, which must end up as numbers. The generated script carries a copy of this
    function (its source is copied in), so keep it self-contained.
    """
    import ast
    import math
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        tree = ast.parse(text.strip(), mode="eval")
    except SyntaxError:
        return None
    ops = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
           ast.Div: lambda a, b: a / b, ast.Pow: lambda a, b: a ** b}

    def ev(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name) and node.id == "pi":
            return math.pi
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            v = ev(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 64:
                raise ValueError("exponent too large")
            return ops[type(node.op)](left, right)
        raise ValueError("not a constant expression")

    try:
        value = ev(tree.body)
    except (ValueError, ZeroDivisionError, OverflowError):
        return None
    return value if isinstance(value, int) or math.isfinite(value) else None
