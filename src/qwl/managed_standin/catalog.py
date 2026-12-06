"""qiskit_ibm_catalog, as the QWL managed-workflow stand-in offers it. This is not IBM's client.

Copied into the stand-in's directory as ``lib/qiskit_ibm_catalog/__init__.py``. With ``lib`` first on
``PYTHONPATH``, the ``deploy.py`` that ``qwl compile`` writes uploads to folders here and its job runs on this
machine; nothing in it says which service it meets. Standard library only.
"""

import glob
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

import qwl_managed_standin as store

_TOLD = []


def _say_once():
    if not _TOLD:
        _TOLD.append(True)
        print(f"note: qiskit_ibm_catalog here is the {store.NAME} in {store.root()}, not IBM's service: "
              "jobs run on this machine", file=sys.stderr)


class ManagedWorkflow:
    def __init__(self, title, entrypoint="entrypoint.py", working_dir=".", **kw):
        self.title, self.entrypoint, self.working_dir, self.kw = title, entrypoint, str(working_dir), kw

    def __repr__(self):
        return f"ManagedWorkflow(title={self.title!r})"


class ComputeProfile(dict):
    """What a workflow asks for (CPUs, memory in GB): recorded, and set beside what its jobs used."""

    def __repr__(self):
        return "ComputeProfile(" + ", ".join(f"{k}={v!r}" for k, v in self.items()) + ")"


def _image_pins(working_dir):
    """IBM's versions of what the workflow uses from IBM's image: the lines 'qwl compile' marks so in the
    requirements.txt beside source/. The packages the stand-in itself provides are left out."""
    path = pathlib.Path(working_dir).resolve().parent / "requirements.txt"
    pins = []
    if path.is_file():
        for line in path.read_text().splitlines():
            if line.rstrip().endswith("# in IBM's image"):
                pin = line.split("#", 1)[0].strip()
                if pin.split("==")[0].strip().lower() not in ("qiskit-serverless", "qiskit-ibm-catalog"):
                    pins.append(pin)
    return pins


class Function:
    """An uploaded workflow, as client.upload and client.load give it."""

    def __init__(self, title):
        self.title = title

    def __repr__(self):
        return f"QiskitFunction({self.title})"

    def run(self, **arguments):
        job_id = store.new_job_id()
        folder = store.job_dir(job_id)
        folder.mkdir(parents=True)
        (folder / "arguments.json").write_text(json.dumps(arguments, default=str))
        store.update_job(job_id, id=job_id, title=self.title, status="QUEUED", created=time.time())
        runner = pathlib.Path(store.__file__).resolve().parent / "runner.py"
        with open(folder / "runner.log", "ab") as log:
            subprocess.Popen([sys.executable, str(runner), str(folder)], stdout=log, stderr=log,
                             stdin=subprocess.DEVNULL, start_new_session=True,
                             env={**os.environ, "QWL_MANAGED_STANDIN": str(store.root())})
        return Job(job_id)


class Job:
    """A job of the stand-in, with the methods of IBM's client that QWL uses."""

    def __init__(self, job_id):
        self.job_id = job_id

    def __repr__(self):
        return f"<Job | {self.job_id}>"

    def status(self):
        return store.status(self.job_id)

    def in_terminal_state(self):
        return self.status() in store.FINAL

    def wait_for_final_state(self, timeout=None, poll_interval=None, verbose=False):
        start = time.time()
        while not self.in_terminal_state():
            if timeout is not None and time.time() - start > timeout:
                break
            time.sleep(poll_interval or 0.5)
        return self.status()

    def logs(self):
        path = store.job_dir(self.job_id) / "log.txt"
        return path.read_text(errors="replace") if path.exists() else ""

    def error_message(self):
        if self.status() != "ERROR":
            return ""
        return (store.job(self.job_id) or {}).get("error") or self.logs()[-1500:]

    def result(self, wait=True, cadence=30, verbose=False, maxwait=0):
        if wait:
            self.wait_for_final_state(poll_interval=0.5)
        if self.status() == "ERROR":
            raise RuntimeError(self.error_message())
        path = store.job_dir(self.job_id) / "result.json"
        if not path.exists():
            return None
        try:                    # as IBM's client reads a result: with Qiskit's decoder where it is installed
            from qiskit_ibm_runtime.utils import RuntimeDecoder
        except Exception:
            RuntimeDecoder = None
        return json.loads(path.read_text(), cls=RuntimeDecoder)

    def cancel(self, service=None):
        """Stop the job: its processes are ended and it ends as CANCELED."""
        record = store.job(self.job_id) or {}
        if record.get("status") in store.FINAL:
            return False
        (store.job_dir(self.job_id) / "cancel").write_text("requested\n")
        pid = record.get("pid")
        if pid:
            import signal

            try:
                os.killpg(pid, signal.SIGTERM)
            except (OSError, ProcessLookupError):
                pass
        if record.get("status") == "QUEUED":
            store.update_job(self.job_id, status="CANCELED")
        return True

    stop = cancel


class ManagedWorkflowClient:
    def __init__(self, *args, **kw):
        _say_once()

    def compute_profile(self, *args, **kw):
        return ComputeProfile({"name": args[0]} if args else kw)

    def upload(self, workflow):
        """As IBM does: the working directory is added to what earlier uploads under the title left."""
        folder = store.workflow_dir(workflow.title)
        (folder / "files").mkdir(parents=True, exist_ok=True)
        (folder / "wheels").mkdir(exist_ok=True)
        shutil.copytree(workflow.working_dir, folder / "files", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        sizes = workflow.kw.get("sizes_map") or {}
        profile = sizes.get(workflow.kw.get("default_size")) if sizes else None
        record = {"title": workflow.title, "entrypoint": workflow.entrypoint,
                  "env_vars": workflow.kw.get("env_vars") or {}, "tags": workflow.kw.get("tags") or [],
                  "profile": dict(profile) if isinstance(profile, dict) else None,
                  "image_pins": _image_pins(workflow.working_dir), "uploaded": time.time()}
        store.atomic(folder / "workflow.json", json.dumps(record, indent=2))
        return Function(workflow.title)

    def load(self, title, provider=None):
        return Function(title) if store.workflow(title) else None

    def get(self, title, provider=None):
        return self.load(title, provider)

    def list(self, **kw):
        return [Function(t) for t in store.titles()]

    def files(self, function):
        base = store.workflow_dir(function.title) / "files"
        return sorted(p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()) if base.is_dir() else []

    def file_delete(self, file, function, sub_path=None):
        path = store.workflow_dir(function.title) / "files" / file
        path.unlink()
        return f"{file} deleted"

    def list_wheels(self, function):
        area = store.workflow_dir(function.title) / "wheels"
        return sorted(p.name for p in area.glob("*.whl")) if area.is_dir() else []

    def add_wheels(self, function, patterns):
        area = store.workflow_dir(function.title) / "wheels"
        area.mkdir(parents=True, exist_ok=True)
        names = []
        for pattern in patterns:
            for path in sorted(glob.glob(str(pattern))):
                shutil.copy(path, area / os.path.basename(path))
                names.append(os.path.basename(path))
        return names

    def remove_wheels(self, function, names):
        area = store.workflow_dir(function.title) / "wheels"
        for name in names:
            (area / name).unlink(missing_ok=True)

    def job(self, job_id):
        return Job(job_id) if store.job(job_id) else None

    def jobs(self, **kw):
        folder = store.root() / "jobs"
        return [Job(p.name) for p in sorted(folder.iterdir())] if folder.is_dir() else []


class QiskitFunctionsCatalog:
    def __init__(self, *args, **kw):
        raise RuntimeError(f"the {store.NAME} has no Qiskit Functions catalog: catalog functions run only at IBM. "
                           "Take the stand-in's lib folder off PYTHONPATH to reach IBM's catalog.")
