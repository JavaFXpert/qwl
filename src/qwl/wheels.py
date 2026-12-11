"""Packages for IBM managed workflows, as wheels uploaded with the workflow.

IBM's managed environment installs nothing a workflow asks for: the client accepts ``dependencies=`` and ignores
it, and a job has no network to fetch anything. A package the environment lacks has to travel as a wheel: it is
uploaded into the workflow's file area (``add_wheels``) and installed by the entrypoint before it imports it.

What the environment holds is in ``data/managed-image.json``, measured at IBM by
``tools/snapshot_managed_image.py``. The rule: what the image has is used as it is; everything else the entrypoint
needs is uploaded, with what it needs in turn, in versions that fit the image. Each is the version installed
where QWL runs if that fits, otherwise the newest that fits, and the plan says so.

The approval code covers the wheels: their file names and SHA-256. ``deploy.py`` uploads only those, after
removing every other wheel from the workflow's file area, and the entrypoint checks, before it installs anything,
that the area holds exactly those files. The two functions in ``EMBEDDED`` are copied into the entrypoint: keep
them self-contained, the standard library only.
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

from .loader import QwlError

IMAGE_FILE = pathlib.Path(__file__).parent / "data" / "managed-image.json"
# What the workflow machinery itself runs on: never replaced by an uploaded wheel, whatever is asked.
PROTECTED = ("numpy", "qiskit", "qiskit-ibm-runtime", "qiskit-serverless")
_MEMO: dict = {}


class WheelError(QwlError):
    """A package a managed workflow needs cannot be had as a wheel that fits IBM's environment."""


class PipMissing(WheelError):
    """The Python QWL runs with has no pip, so no wheel can be fetched at all."""


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def image() -> dict:
    """IBM's managed environment as measured: python, platform, glibc, packages {name: version}."""
    if "image" not in _MEMO:
        _MEMO["image"] = json.loads(IMAGE_FILE.read_text())
    return _MEMO["image"]


def _packaging():
    try:
        from packaging import requirements, specifiers, utils, version
    except ImportError:                    # pip carries its own copy
        from pip._vendor.packaging import requirements, specifiers, utils, version
    return requirements, specifiers, utils, version


def _home() -> pathlib.Path:
    """Where downloaded wheels and worked-out lists are kept: QWL_WHEEL_CACHE, or wheels/ in QWL's home."""
    if os.environ.get("QWL_WHEEL_CACHE"):
        return pathlib.Path(os.environ["QWL_WHEEL_CACHE"]).expanduser()
    return pathlib.Path(os.environ.get("QWL_HOME", "~/.qwl/agent")).expanduser() / "wheels"


def _installed(name):
    from importlib import metadata

    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def _markers():
    py = image()["python"]
    return {"python_version": ".".join(py.split(".")[:2]), "python_full_version": py, "implementation_version": py,
            "sys_platform": "linux", "platform_system": "Linux", "platform_machine": "x86_64", "os_name": "posix",
            "implementation_name": "cpython", "platform_python_implementation": "CPython", "platform_release": "",
            "platform_version": ""}


def _platform_args():
    img = image()
    major, minor = (int(x) for x in img["python"].split(".")[:2])
    glibc_minor = int(img["glibc"].split(".")[1])
    args = ["--python-version", f"{major}.{minor}", "--implementation", "cp",
            "--abi", f"cp{major}{minor}", "--abi", "abi3", "--abi", "none"]
    for m in range(glibc_minor, 16, -1):
        args += ["--platform", f"manylinux_2_{m}_x86_64"]
    return args + ["--platform", "manylinux2014_x86_64", "--platform", "manylinux2010_x86_64",
                   "--platform", "manylinux1_x86_64"]


def _metadata(path):
    """-> (name, version, [Requires-Dist]) read from a wheel."""
    import zipfile

    with zipfile.ZipFile(path) as zf:
        meta = next(n for n in zf.namelist() if n.endswith(".dist-info/METADATA") and n.count("/") == 1)
        text = zf.read(meta).decode("utf-8", "replace")
    head = text.split("\n\n", 1)[0]
    fields = [line.split(":", 1) for line in head.splitlines() if ":" in line and not line.startswith(" ")]
    name = next(v.strip() for k, v in fields if k == "Name")
    version = next(v.strip() for k, v in fields if k == "Version")
    return name, version, [v.strip() for k, v in fields if k == "Requires-Dist"]


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _fetch(requirement, wheelhouse):
    """One wheel for IBM's environment, into the cache; -> its path. Raises WheelError with pip's reason."""
    import importlib.util

    if importlib.util.find_spec("pip") is None:     # a 'uv tool install' gives a Python without pip, for one
        raise PipMissing(f"the Python QWL runs with ({sys.executable}) has no pip, which QWL uses to fetch the wheels "
                         "a managed workflow uploads, so none could be looked for. Install pip into it (uv pip "
                         f"install --python {sys.executable} pip, or {sys.executable} -m ensurepip) and plan again; "
                         "an install of qwl[ibm] or qwl[hpc] brings pip with it")
    tmp = tempfile.mkdtemp(prefix="qwl-wheel-")
    try:
        cmd = [sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:", "--disable-pip-version-check",
               "--quiet", "--dest", tmp, *_platform_args()]
        cmd += ["--no-index", "--find-links", wheelhouse] if wheelhouse else []
        proc = subprocess.run(cmd + [requirement], capture_output=True, text=True, env=dict(os.environ, PIP_NO_INPUT="1"))
        found = sorted(pathlib.Path(tmp).glob("*.whl"))
        if proc.returncode != 0 or len(found) != 1:
            said = [line for line in (proc.stderr or proc.stdout).strip().splitlines() if line.strip()]
            raise WheelError(f"{requirement}: no wheel for IBM's managed environment (Python {image()['python']}, Linux "
                             f"x86_64) {'in ' + wheelhouse if wheelhouse else 'on PyPI'}"
                             + (f" ({said[-1].strip()[:300]})" if said else "")
                             + ". Build one and list it under runtime.wheels, or name a folder of wheels with --wheelhouse")
        cache = _home()
        cache.mkdir(parents=True, exist_ok=True)
        kept = cache / found[0].name
        shutil.copyfile(found[0], kept)
        return kept
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def wanted(a) -> list:
    """The packages the entrypoint needs: (requirement, origin). As in its requirements.txt, except that only
    deploy.py uses qiskit-ibm-catalog, unless the workload asks for it itself."""
    given = (a.doc.get("requires") or {}).get("python") or {}
    out = []
    for name, spec in sorted(a.packages.items()):
        if normalize(name.split("[")[0]) == "qiskit-ibm-catalog" and name not in given:
            continue
        out.append((f"{name}{spec}", "requires.python" if name in given else "QWL"))
    return out


def own_wheels(a) -> list:
    """The workload's runtime.wheels, as files."""
    base = os.path.dirname(os.path.abspath(a.doc.get("x-source", ".")))
    paths = []
    for pattern in (a.doc.get("runtime") or {}).get("wheels") or []:
        matches = sorted(glob.glob(os.path.join(base, pattern)))
        if not matches:
            raise WheelError(f"runtime.wheels: '{pattern}' matches no file")
        paths += [pathlib.Path(p) for p in matches]
    return paths


def resolve(a) -> dict:
    """What a managed workflow uploads, and what it uses from IBM's image; -> {"wheels": [...], "image": {...},
    "notes": [...]}. Each wheel: file, name, version, sha256, size, source, path. Raises WheelError."""
    requirements, specifiers, utils, version = _packaging()
    wheelhouse = os.environ.get("QWL_WHEELHOUSE") or None
    ignore = os.environ.get("QWL_IGNORE_CONFLICTS") == "1"
    img = {normalize(k): v for k, v in image()["packages"].items()}
    mine = own_wheels(a)
    key_data = {"wanted": wanted(a), "own": [(p.name, _sha256(p)) for p in mine], "wheelhouse": wheelhouse,
                "ignore": ignore, "image": hashlib.sha256(IMAGE_FILE.read_bytes()).hexdigest()}
    key = hashlib.sha256(json.dumps(key_data, sort_keys=True).encode()).hexdigest()[:20]
    if key in _MEMO:
        return _MEMO[key]
    record = _home() / "resolved" / f"{key}.json"
    try:
        kept = json.loads(record.read_text())
        if all(pathlib.Path(w["path"]).is_file() and _sha256(w["path"]) == w["sha256"] for w in kept["wheels"]):
            _MEMO[key] = kept
            return kept
    except (OSError, ValueError, KeyError):
        pass

    env = _markers()
    chosen, used, notes, problems, shadow = {}, {}, [], [], set()
    queue = []

    def fits(spec_set, ver):
        return spec_set.contains(ver, prereleases=True)

    for path in mine:                                        # the workload's own wheels come as they are
        name, ver, needs = _metadata(path)
        n = normalize(name)
        if n in img and img[n] != ver:
            if n in PROTECTED or not ignore:
                problems.append(f"runtime.wheels: {path.name} would replace {n} {img[n]} in IBM's managed environment"
                                + ("; QWL never replaces it" if n in PROTECTED else "; pass --ignore-conflicts to upload it"))
                continue
            shadow.add(n)
        chosen[n] = {"file": path.name, "name": name, "version": ver, "sha256": _sha256(path),
                     "size": path.stat().st_size, "source": "runtime.wheels", "path": str(path), "needs": needs}
        for need in needs:
            r = requirements.Requirement(need)
            if r.marker is None or r.marker.evaluate({**env, "extra": ""}):
                queue.append((str(r).split(";")[0].strip(), f"{name} {ver}", None))

    for req_text, origin in wanted(a):
        queue.append((req_text, origin, None))

    while queue:
        req_text, origin, _ = queue.pop(0)
        try:
            req = requirements.Requirement(req_text)
        except Exception as exc:
            problems.append(f"{origin}: '{req_text}' is not a requirement pip can read ({exc})")
            continue
        n = normalize(req.name)
        spec = req.specifier
        if n in chosen:
            if not fits(spec, chosen[n]["version"]):
                problems.append(f"{origin} needs {n}{spec}, and {chosen[n]['version']} is what is uploaded")
            continue
        if n in img and n not in shadow:
            if fits(spec, img[n]):
                used[n] = img[n]
                continue
            if origin == "requires.python" and ignore and n not in PROTECTED:
                shadow.add(n)
                notes.append(f"{n}: IBM's managed environment has {img[n]}; the workload's {n}{spec} is uploaded "
                             "and is used in its place (--ignore-conflicts)")
            else:
                problems.append(f"{origin} needs {n}{spec}, and IBM's managed environment has {n} {img[n]}"
                                + ("; QWL never replaces it" if n in PROTECTED else
                                   "; give a specifier that version fits, or pass --ignore-conflicts to upload "
                                   "another" if origin == "requires.python" else ""))
                continue
        local = _installed(req.name)
        tries = [f"{req.name}=={local}"] if local and fits(spec, local) else []
        excluded, got, said = [], None, None
        for attempt in range(12):
            text = tries.pop(0) if tries else req.name + ",".join([str(spec)] * bool(str(spec)) + excluded)
            try:
                path = _fetch(text, wheelhouse)
            except PipMissing:
                raise                                   # one cause for every package: say it once, as it is
            except WheelError as exc:
                if text.startswith(f"{req.name}==") and local and not excluded:
                    said = f"{local} here has no wheel for IBM's environment"
                    excluded.append(f"!={local}")
                    continue
                problems.append(str(exc) if origin in ("QWL", "requires.python") else f"{origin}: {exc}")
                break
            name, ver, needs = _metadata(path)
            clash = []
            for need in needs:
                r = requirements.Requirement(need)
                extras = sorted(req.extras) or [""]
                if r.marker is not None and not any(r.marker.evaluate({**env, "extra": e}) for e in extras):
                    continue
                m = normalize(r.name)
                if m in img and m not in shadow and not fits(r.specifier, img[m]):
                    clash.append(f"needs {r.name}{r.specifier}; IBM has {img[m]}")
            if clash:
                said = f"{ver} {'here ' if ver == local else ''}{'; '.join(clash)}"
                if str(spec).startswith("==") and "," not in str(spec):
                    problems.append(f"{origin}: {req.name} {said}")
                    break
                excluded.append(f"!={ver}")
                continue
            got = {"file": path.name, "name": name, "version": ver, "sha256": _sha256(path), "size": path.stat().st_size,
                   "source": "wheelhouse" if wheelhouse else "PyPI", "path": str(path), "needs": needs}
            if said:
                notes.append(f"{req.name} {ver} is uploaded ({said})")
            break
        else:
            problems.append(f"{origin}: no version of {req.name}{spec} fits IBM's managed environment")
        if got is None:
            continue
        chosen[n] = got
        for need in got["needs"]:
            r = requirements.Requirement(need)
            extras = sorted(req.extras) or [""]
            if r.marker is None or any(r.marker.evaluate({**env, "extra": e}) for e in extras):
                queue.append((str(r).split(";")[0].strip(), f"{got['name']} {got['version']}", None))
    if problems:
        raise WheelError(sorted(set(problems)))
    out = {"wheels": sorted(({k: v for k, v in w.items() if k != "needs"} for w in chosen.values()),
                            key=lambda w: w["file"]),
           "image": dict(sorted(used.items())), "notes": notes}
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(out, indent=1))
    _MEMO[key] = out
    return out


def planned(a) -> dict:
    """{wheel file: SHA-256} of what a managed workflow uploads; what the approval code covers."""
    return {w["file"]: w["sha256"] for w in resolve(a)["wheels"]}


def copy_to(a, outdir) -> list:
    """Put the planned wheels in ``outdir/wheels``; -> their file names."""
    folder = pathlib.Path(outdir) / "wheels"
    if folder.exists():
        shutil.rmtree(folder)
    found = resolve(a)["wheels"]
    if found:
        folder.mkdir(parents=True)
    for w in found:
        shutil.copyfile(w["path"], folder / w["file"])
    return [w["file"] for w in found]


# --------------------------------------------------------------- copied into the entrypoint (standard library only)
def wheel_problems(planned, area):
    """What differs between the wheels in ``area`` (the workflow's file area at IBM) and ``planned`` ({file name:
    SHA-256}); -> a list of problems, empty when the area holds exactly the planned files."""
    import hashlib
    import os

    if not os.path.isdir(area):
        return [f"no uploaded wheels were found ({area} is not there)"]
    present = sorted(n for n in os.listdir(area) if n.endswith(".whl"))
    problems = [f"{n} is missing" for n in sorted(set(planned) - set(present))]
    problems += [f"{n} is there and was not planned" for n in present if n not in planned]
    for name in present:
        if name in planned:
            digest = hashlib.sha256()
            with open(os.path.join(area, name), "rb") as fh:
                for block in iter(lambda: fh.read(1 << 20), b""):
                    digest.update(block)
            if digest.hexdigest() != planned[name]:
                problems.append(f"{name} is not the planned file (its SHA-256 differs)")
    return problems


def install_wheels(planned, area, target):
    """Install exactly the planned wheels from ``area`` into ``target``, offline, and put it first on the path."""
    import importlib
    import os
    import shutil
    import subprocess
    import sys

    shutil.rmtree(target, ignore_errors=True)
    os.makedirs(target)
    subprocess.run([sys.executable, "-m", "pip", "install", "--no-index", "--no-deps", "--disable-pip-version-check",
                    "--quiet", "--target", target, *[os.path.join(area, name) for name in sorted(planned)]], check=True)
    sys.path.insert(0, target)
    importlib.invalidate_caches()


EMBEDDED = (wheel_problems, install_wheels)


def source_problems(planned, base, skip=()):
    """What differs between the files beside a managed workflow's entrypoint (``base``, its working directory at
    IBM) and ``planned`` ({path: SHA-256}, the files uploaded with it); -> a list of problems, empty when each
    planned file is there unchanged and nothing else there could be imported. IBM keeps what earlier uploads
    under the same title left, so a module the plan does not name may be there. ``skip``: folders not to look
    in (the wheels' area, checked on its own)."""
    import hashlib
    import os

    own = {"entrypoint.py", "fleet_custom_job_wrapper.py"}       # the entrypoint, and what IBM puts there itself
    problems = []
    for rel, wanted in sorted(planned.items()):
        path = os.path.join(base, *rel.split("/"))
        if not os.path.isfile(path):
            problems.append(f"{rel} is missing")
            continue
        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                digest.update(block)
        if digest.hexdigest() != wanted:
            problems.append(f"{rel} is not the planned file (its SHA-256 differs)")
    skipped = {os.path.realpath(p) for p in skip}
    for folder, folders, names in os.walk(base):
        folders[:] = sorted(f for f in folders if f != "__pycache__" and not f.startswith(".")
                            and os.path.realpath(os.path.join(folder, f)) not in skipped)
        for name in sorted(names):
            rel = os.path.relpath(os.path.join(folder, name), base).replace(os.sep, "/")
            if name.endswith((".py", ".pyc", ".so", ".pyd")) and rel not in planned and rel not in own:
                problems.append(f"{rel} is there and was not planned")
    return problems
