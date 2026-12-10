"""Checks of a workload's classical side, made before any quantum task runs.

A workload can be valid and still unable to run: a package it needs is not installed, a
``compute`` function is misspelled, or the arguments it is given do not fit. Found after the
quantum task, that costs a queue wait and QPU time. These checks find it first.

They run in three places, and it is the same code each time: in ``qwl validate`` and
``qwl plan`` (inside the process that builds the circuits, see ``qwl.build``), at the start of
every run (the functions listed in ``EMBEDDED`` are copied into the generated script, as
``refs.number_expr`` is), and, for Slurm, in a job of their own that every task's job waits for,
so that they are made in the environment the jobs run in. Keep the functions self-contained:
the standard library only.
"""

from __future__ import annotations


def version_fits(found, spec):
    """Whether an installed version satisfies a pip specifier such as ``>=1.2,<2``; None when it cannot be told."""
    import re

    try:
        from packaging.specifiers import SpecifierSet

        return bool(SpecifierSet(spec).contains(found, prereleases=True))
    except ImportError:
        pass                        # no 'packaging' here: compare the numbers ourselves
    except Exception:
        return None

    def numbers(text):
        return tuple(int(n) for n in re.findall(r"\d+", text.split("+")[0])[:4])

    fits = True
    for part in spec.split(","):
        m = re.fullmatch(r"\s*(>=|<=|==|!=|~=|>|<)\s*([\w.*+!-]+)\s*", part)
        if not m:
            return None
        op, want = m.groups()
        have, need = numbers(found), numbers(want.replace(".*", ""))
        if not need:
            return None
        if op == "==" and want.endswith(".*"):
            fits = fits and have[:len(need)] == need
        elif op == "~=":
            fits = fits and have >= need and have[:len(need) - 1] == need[:-1]
        else:
            fits = fits and {">=": have >= need, "<=": have <= need, "==": have == need, "!=": have != need,
                             ">": have > need, "<": have < need}[op]
    return fits


def preflight_problems(requires, calls, commands=None, base=".", launcher=None):
    """What would stop the classical side from running here; -> a list of ``"where: what is wrong"``.

    ``requires``: pip package -> version specifier ('' for any), as under ``requires.python``.
    ``calls``: the Python callables the workload names, each ``{"where", "what", "ref", "args"}`` with ``ref``
    as ``module:attribute`` and ``args`` the names of the keyword arguments it is given.
    ``commands``: launch task -> ``{"program", "launcher"}``, checked on PATH and beside the workload (``base``).
    """
    import difflib
    import importlib
    import inspect
    import os
    import shutil
    from importlib import metadata

    problems = []
    for package, spec in (requires or {}).items():
        name = package.split("[")[0].strip()
        try:
            found = metadata.version(name)
        except metadata.PackageNotFoundError:
            problems.append(f"requires.python.{package}: {name} is not installed here")
            continue
        if spec and version_fits(found, spec) is False:
            problems.append(f"requires.python.{package}: {name} {found} is installed, and the workload asks for {spec}")
    modules = {}
    for call in calls or ():
        module, _, path = call["ref"].partition(":")
        what = f"{call['where']}: {call['what']} '{call['ref']}'"
        if module not in modules:
            try:
                modules[module] = importlib.import_module(module)
            except BaseException as exc:      # whatever the module does when it is imported
                modules[module] = f"{type(exc).__name__}: {exc}"
        found = modules[module]
        if isinstance(found, str):
            problems.append(f"{what}: module '{module}' cannot be imported ({found})")
            continue
        try:
            for name in path.split("."):
                holder = found
                found = getattr(holder, name)
        except AttributeError:
            close = difflib.get_close_matches(name, [n for n in dir(holder) if not n.startswith("_")], n=1)
            problems.append(f"{what}: module '{module}' has no '{path}'"
                            + (f"; did you mean '{close[0]}'?" if close else ""))
            continue
        if not callable(found):
            problems.append(f"{what}: '{path}' is not something that can be called")
            continue
        try:
            signature = inspect.signature(found)
        except (TypeError, ValueError):
            continue                          # some built-in functions do not say what they take
        try:
            signature.bind(**{name: None for name in call.get("args") or ()})
        except TypeError as exc:
            given = ", ".join(call.get("args") or ()) or "no arguments"
            problems.append(f"{what}: the arguments do not fit ({exc}). It is given {given}, and it is "
                            f"{path.split('.')[-1]}{signature}")
    for name, command in (commands or {}).items():
        program = command.get("program")
        if program and not shutil.which(program) and not os.path.exists(os.path.join(base, program)):
            problems.append(f"tasks.{name}: program '{program}' was not found")
        if command.get("launcher"):
            first = (launcher or command["launcher"]).split()[0]
            if not shutil.which(first):
                problems.append(f"tasks.{name}: MPI launcher '{first}' was not found (set QWL_MPI_LAUNCHER)")
    return problems


def preflight_hint(problems):
    """The line that says how to install what is missing, when something is."""
    if any("is not installed" in p or "cannot be imported (ModuleNotFoundError" in p for p in problems):
        return ("\n  hint: install what this workload needs with  pip install -r requirements.txt"
                "  (written next to the generated script)")
    return ""


EMBEDDED = (version_fits, preflight_problems, preflight_hint)
