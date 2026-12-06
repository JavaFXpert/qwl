"""A stand-in for IBM's managed-workflow service, on one machine.

``qwl managed-standin DIR`` writes, into ``DIR/lib``, a ``qiskit_ibm_catalog`` that keeps workflows in folders
under ``DIR`` and runs their jobs here. With ``DIR/lib`` first on ``PYTHONPATH``, the ``deploy.py`` that
``qwl compile`` writes for a managed workflow runs unchanged: it uploads, starts a job, follows it, fetches its
result, as it does at IBM. Nothing in a workload or a generated file says which service it meets.

What a job meets here, as at IBM: the workflow's files in its working folder, with those earlier uploads under
the same title left; its wheel area; the variables IBM's environment sets; ``qiskit_serverless`` for its
arguments, its stages and its result; IBM's versions of the packages it uses from IBM's image, in a Python
environment made once and kept (``--python current``: this Python instead). It has no IBM credentials and
reaches nothing beyond this machine, unless the stand-in is set up with ``--qpu``; then it reaches IBM's job
service and uses QPU time on the named backends, and deploy.py still runs it only with the approval code of a
plan a person saw. What it used (CPU time, memory) is set beside its compute profile, and not enforced.

The files here are templates, copied into ``DIR``; they use the standard library only. What a job that ends
here has not shown is in ``NOT_TESTED``, and every job's log says so.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import sys

NAME = "QWL managed-workflow stand-in"
# What a job that completes here has not shown. Said in every job's log and usage report.
NOT_TESTED = ("IBM's full image: only the packages the workflow uses from it are installed, in IBM's versions",
              "signing in to IBM, and IBM's queue and timings",
              "the compute profile's limits and GPUs (what the job used is reported, not enforced)",
              "IBM's network rules inside a job (here a job reaches this machine only, or IBM's job service with --qpu)",
              "the Qiskit Functions catalog")
HERE = pathlib.Path(__file__).resolve().parent
LAYOUT = {"lib/qiskit_ibm_catalog/__init__.py": "catalog.py",
          "lib/qwl_managed_standin/__init__.py": "store.py",
          "lib/qwl_managed_standin/runner.py": "runner.py",
          "job-lib/qiskit_serverless/__init__.py": "serverless.py",
          "job-lib/sitecustomize.py": "guard.py"}


def _image_python():
    """The Python IBM's image has (its major.minor), if this machine has one; -> (path, note)."""
    image = json.loads((HERE.parent / "data" / "managed-image.json").read_text())
    wanted = ".".join(str(image.get("python", "3.12")).split(".")[:2])
    found = shutil.which(f"python{wanted}")
    if found:
        return found, None
    return sys.executable, (f"IBM's image has Python {wanted}, which this machine does not have on PATH: jobs run "
                            f"with {sys.executable} (Python {sys.version_info[0]}.{sys.version_info[1]}). Set the "
                            "stand-in up again once it is there.")


def install(directory, qpus=(), python="image") -> dict:
    """Write the stand-in into ``directory``; -> what was written. Workflows and jobs already there are kept."""
    from .. import hosts

    if python not in ("image", "current"):
        raise ValueError("python is 'image' or 'current'")
    root = pathlib.Path(directory).resolve()
    for target, source in LAYOUT.items():
        path = root / target
        path.parent.mkdir(parents=True, exist_ok=True)
        text = (HERE / source).read_text()
        if source == "guard.py":
            text = text.replace("@JOB_SERVICE@", repr(tuple(hosts.JOB_SERVICE)))
        path.write_text(f"# Written by 'qwl managed-standin': part of the {NAME}, not IBM's software.\n" + text)
    for folder in ("workflows", "jobs", "envs"):
        (root / folder).mkdir(exist_ok=True)
    settings = {"name": NAME, "qpu": list(qpus), "python": python, "not_tested": list(NOT_TESTED)}
    note = None
    if python == "image":
        settings["image_python"], note = _image_python()
    (root / "standin.json").write_text(json.dumps(settings, indent=2) + "\n")
    return {"directory": str(root), "lib": str(root / "lib"), "qpus": list(qpus), "python": python,
            "image_python": settings.get("image_python"), "note": note}
