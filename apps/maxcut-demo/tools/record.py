"""Record real MaxCut runs on the ideal simulator for the demo's presets: each optimizer step, the outputs and
the task timings. Runs locally and contacts nothing.

    python apps/maxcut-demo/tools/record.py apps/maxcut-demo/web/data/recorded.json

A noisy model of ibm_kingston (FakeKingston) ran out of memory in Aer here, so only the ideal runs are kept."""
import datetime, json, pathlib, subprocess, sys

EXAMPLES = pathlib.Path(__file__).resolve().parents[3] / "examples"
PRESETS = [
    ("triangle", "Triangle", 3, [[0, 1], [1, 2], [2, 0]]),
    ("square", "Square", 4, [[0, 1], [1, 2], [2, 3], [3, 0]]),
    ("pentagon", "Pentagon with a chord", 5, [[0, 1], [1, 2], [2, 3], [3, 4], [4, 0], [0, 2]]),
    ("triangles", "Two joined triangles", 6, [[0, 1], [1, 2], [2, 0], [3, 4], [4, 5], [5, 3], [0, 3]]),
    ("weighted", "Weighted hexagon", 6, [[0, 1, 3], [1, 2, 1], [2, 3, 2], [3, 4, 1], [4, 5, 3], [5, 0, 1], [0, 3, 2], [1, 4, 1]]),
    ("wheel", "Wheel", 7, [[0, i] for i in range(1, 7)] + [[i, i % 6 + 1] for i in range(1, 7)]),
    ("cube", "Cube", 8, [[0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 7], [7, 4], [0, 4], [1, 5], [2, 6], [3, 7]]),
]
SIMS = {"ideal": "ideal"}


def latest():
    runs = EXAMPLES / ".qwl" / "maxcut-vqe" / "runs"
    return max(runs.iterdir(), key=lambda p: p.stat().st_mtime)


def record(nodes, graph, sim):
    cmd = ["qwl", "run", "15-maxcut-vqe.qwl.yaml", "--set", f"nodes={nodes}", "--set", f"graph={json.dumps(graph)}",
           "--simulator", sim, "--json", "-q"]
    done = subprocess.run(cmd, cwd=EXAMPLES, capture_output=True, text=True)
    if done.returncode != 0:
        sys.exit(done.stderr[-2000:])
    run = latest()
    steps = [json.loads(l) for l in (run / "search.evals.jsonl").read_text().splitlines() if l.strip()]
    events = [json.loads(l) for l in (run / "events.jsonl").read_text().splitlines() if l.strip()]
    t0 = datetime.datetime.fromisoformat(events[0]["time"])
    tasks = {}
    for e in events:
        at = round((datetime.datetime.fromisoformat(e["time"]) - t0).total_seconds(), 3)
        if e["event"] == "task_started":
            tasks.setdefault(e["task"], {})["start"] = at
        if e["event"] == "task_completed":
            tasks[e["task"]]["end"] = at
    return {"steps": [{"x": [round(v, 5) for v in s["x"]], "value": round(s["value"], 5)} for s in steps],
            "outputs": json.loads((run / "outputs.json").read_text()),
            "expectations": json.loads((run / "expect.json").read_text()),
            "tasks": tasks, "seconds": round((datetime.datetime.fromisoformat(events[-1]["time"]) - t0).total_seconds(), 3)}



def main(path):
    out = []
    for key, name, nodes, graph in PRESETS:
        entry = {"key": key, "name": name, "nodes": nodes, "graph": graph}
        for label, sim in SIMS.items():
            entry[label] = record(nodes, graph, sim)
            print(key, label, entry[label]["outputs"]["cut"], entry[label]["outputs"]["largest_cut"], entry[label]["seconds"], flush=True)
        out.append(entry)
    pathlib.Path(path).write_text(json.dumps(out, separators=(",", ":")))
    print("written", path)


if __name__ == "__main__":
    main(sys.argv[1])
