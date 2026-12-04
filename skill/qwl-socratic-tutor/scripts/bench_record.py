"""Print the db_write operations that put a QWL workload on the workload bench.

Usage (with the Python that qwl is installed into, which can import yaml):

    "$(head -1 "$(command -v qwl)" | cut -c3-)" -I bench_record.py WORKLOAD.qwl.yaml [--version N] [--file PATH]

Prints a JSON array of operations for the artifact database tool (db_write):
one "set" of workloads/<name> with every field the bench reads: name, file,
version, yaml, doc, doc_json (keys in file order), validation and updated_at.
It runs `qwl validate --json` and refuses a workload that does not validate.

--version  the version to write (default 1, for a workload new to the bench;
           pass the stored version + 1 when replacing one).
--file     the path to record as `file` (default: the path given).
"""
import argparse
import datetime
import json
import subprocess
import sys

try:
    import yaml
except ImportError:
    sys.exit("This Python cannot import yaml. Run the script with the Python qwl is installed into.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workload")
    ap.add_argument("--version", type=int, default=1)
    ap.add_argument("--file", default=None)
    a = ap.parse_args()

    with open(a.workload, encoding="utf-8") as f:
        text = f.read()
    doc = yaml.safe_load(text)
    if not isinstance(doc, dict) or "name" not in doc:
        sys.exit("Not a QWL workload: no top-level name.")

    out = subprocess.run(["qwl", "validate", a.workload, "--json"], capture_output=True, text=True)
    try:
        validation = json.loads(out.stdout)
    except json.JSONDecodeError:
        sys.exit("qwl validate gave no JSON:\n" + out.stdout + out.stderr)
    if not validation.get("valid"):
        sys.exit("The workload does not validate; fix it before putting it on the bench:\n"
                 + json.dumps(validation.get("errors"), indent=2))

    data = {
        "name": doc["name"],
        "file": a.file or a.workload,
        "version": a.version,
        "yaml": text,
        "doc": doc,
        "doc_json": json.dumps(doc),          # json.dumps keeps the file's key order
        "validation": validation,
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    }
    print(json.dumps([{"op": "set", "path": f"workloads/{doc['name']}", "data": data}]))


if __name__ == "__main__":
    main()
