"""Regenerate src/qwl/data/managed-image.json: what IBM's environment for managed workflows holds.

QWL uploads, as wheels, the packages a managed workflow needs that the environment lacks, and uses the others as
they are. What the environment holds is this snapshot. IBM's own list (``dependencies_versions()``) leaves out
most of it, Qiskit included, so it is measured: a small workflow is uploaded and run, and it reports Python, the
platform and every installed distribution. It has no quantum tasks and uses no QPU time.

    python tools/snapshot_managed_image.py              measure at IBM (needs QISKIT_IBM_TOKEN; uploads and runs
                                                        the workflow 'qwl-image-snapshot')
    python tools/snapshot_managed_image.py --from FILE  use a report the workflow wrote earlier (its result, as JSON)

Run it when IBM updates the environment: a workflow then stops at its start, before any QPU time, saying which
package is not what QWL expected.
"""
import argparse
import datetime
import json
import pathlib
import re
import tempfile

PATH = pathlib.Path(__file__).resolve().parents[1] / "src" / "qwl" / "data" / "managed-image.json"
TITLE = "qwl-image-snapshot"
ENTRYPOINT = '''
import platform
from importlib import metadata

from qiskit_serverless import save_result

save_result({"python": platform.python_version(), "platform": platform.platform(),
             "libc": list(platform.libc_ver()),
             "installed": sorted(f"{d.metadata['Name']}=={d.version}" for d in metadata.distributions()
                                 if d.metadata["Name"])})
'''


def measure():
    from qiskit_ibm_catalog import ManagedWorkflow, ManagedWorkflowClient

    folder = pathlib.Path(tempfile.mkdtemp(prefix="qwl-image-"))
    (folder / "entrypoint.py").write_text(ENTRYPOINT)
    client = ManagedWorkflowClient()
    runnable = client.upload(ManagedWorkflow(title=TITLE, entrypoint="entrypoint.py", working_dir=str(folder)))
    job = runnable.run()
    print("job:", job.job_id, "- waiting for it to end")
    job.wait_for_final_state()
    return job.result()


def snapshot(report):
    packages = {}
    for entry in report["installed"]:
        name, _, version = entry.partition("==")
        packages[re.sub(r"[-_.]+", "-", name).lower()] = version
    libc = report.get("libc") or []
    glibc = libc[1] if len(libc) == 2 and libc[0] == "glibc" else re.search(r"glibc(\d+\.\d+)", report["platform"]).group(1)
    return {"measured": datetime.date.today().isoformat(),
            "how": "a managed workflow at IBM that lists every installed distribution (tools/snapshot_managed_image.py)",
            "python": report["python"], "platform": "linux_x86_64", "glibc": glibc,
            "packages": dict(sorted(packages.items()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--from", dest="source", metavar="FILE", help="a report written earlier, instead of measuring")
    args = parser.parse_args()
    report = json.loads(pathlib.Path(args.source).read_text()) if args.source else measure()
    snap = snapshot(report)
    PATH.write_text(json.dumps(snap, indent=1) + "\n")
    print(f"wrote {PATH} ({len(snap['packages'])} packages, Python {snap['python']}, glibc {snap['glibc']})")


if __name__ == "__main__":
    main()
