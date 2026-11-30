"""Readable terminal rendering of a workload's outputs (``qwl run`` on a terminal)."""

from __future__ import annotations

import json

BAR = 32


def _is_histogram(v):
    return isinstance(v, dict) and v and all(
        isinstance(k, str) and set(k) <= {"0", "1", " "} and isinstance(n, int) and not isinstance(n, bool)
        for k, n in v.items())


def _number(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return json.dumps(x)
    return f"{x:.6g}"


def _histogram(v, indent):
    total = sum(v.values()) or 1
    top = max(v.values()) or 1
    width = max(len(k) for k in v)
    lines = []
    for key in sorted(v):
        n = v[key]
        bar = "█" * max(1 if n else 0, round(BAR * n / top))
        lines.append(f"{indent}{key:>{width}}  {bar:<{BAR}}  {n}  ({100 * n / total:.1f}%)")
    return lines


def _value(name, v, indent=""):
    if _is_histogram(v):
        return [f"{indent}{name}"] + _histogram(v, indent + "  ")
    if isinstance(v, list) and v and all(_is_histogram(x) for x in v):
        out = [f"{indent}{name}"]
        for i, h in enumerate(v):
            out += [f"{indent}  [{i}]"] + _histogram(h, indent + "    ")
        return out
    if isinstance(v, list) and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
        return [f"{indent}{name}: [" + ", ".join(_number(x) for x in v) + "]"]
    if isinstance(v, (int, float, str, bool)) or v is None:
        return [f"{indent}{name}: {_number(v) if not isinstance(v, str) else v}"]
    if isinstance(v, dict) and all(isinstance(k, str) for k in v) and len(json.dumps(v)) > 60:
        out = [f"{indent}{name}"]
        for k, x in v.items():
            out += _value(k, x, indent + "  ")
        return out
    return [f"{indent}{name}: {json.dumps(v)}"]


def render(outputs) -> str:
    if isinstance(outputs, dict) and outputs.get("dry_run") is True and "estimated" in outputs:
        lines = ["dry run: nothing was executed"]
        for task, u in outputs["estimated"].items():
            if u.get("usage_seconds") is None:
                why = {"pending": "IBM has not finished calculating the usage yet; ask again with the job ID",
                       "unavailable": "a simulator has no usage to report"}.get(u.get("usage_status"), "no usage reported")
                lines.append(f"  {task}  job {u.get('job_id')}  usage unknown: {why}")
            else:
                lines.append(f"  {task}  job {u.get('job_id')}  usage {_number(u.get('usage_seconds'))} s"
                             f"  ({_number(u.get('usage_resource_units'))} resource units)")
        if outputs.get("not_run"):
            lines.append("  not run: " + ", ".join(outputs["not_run"]))
        return "\n".join(lines)
    if isinstance(outputs, dict) and isinstance(outputs.get("waiting"), dict) and "job_id" in outputs["waiting"]:
        w = outputs["waiting"]
        where = f" on {w['backend']}" if w.get("backend") else ""
        return (f"submitted, not waited for: task {w.get('task')}, job {w['job_id']}{where}"
                f" (status {w.get('job_status')})\n"
                "collect it later with the same command plus  --resume --detach")
    if not isinstance(outputs, dict):
        return json.dumps(outputs, indent=2)
    lines = []
    for name, v in outputs.items():
        lines += _value(name, v)
    return "\n".join(lines)
