"""Set the expectations of examples/18-quantum-features.qwl.yaml from noisy simulations, against a device that answers
at random.

    python tools/calibrate_quantum_features.py [--simulators FakeKingston,FakeFez] [--precisions 0.05,0.1]

Two expectations are set: how far the measured features are from the exact ones on average (feature_error), and the
quantum features' test log loss (quantum_log_loss), which a constant probability puts at about 0.693. Each dataset is
measured on fake IBM machines (their noise models, on this computer) at each precision, and put through the workload's
own comparison (lib/quantum_features.fit). For comparison, a device that answers 0 or 1 at random gives features that
are shot noise around 0: its feature error and log loss are computed many times over, with as many shots.

The noisy features are measured here by sampling, as an estimator does underneath (without its readout mitigation):
each observation's compiled circuit, in the Z basis and the X basis, 1 / precision² shots each. That takes seconds;
QWL's own device simulation of the workload on these 156-qubit fake machines takes about five minutes a run (its
estimator runs with matrix product states there), so the workload itself is run here on the ideal simulator only. On
FakeKingston at precision 0.1 the two agree: feature error 0.062 and log loss 0.439 from the workload, 0.068 and 0.418
from this tool.
Contacts nothing: run it with the IBM variables unset (env -u QISKIT_IBM_TOKEN -u QISKIT_IBM_INSTANCE).
"""

import argparse
import json
import os
import pathlib
import subprocess
import sys
import tempfile

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKLOAD = ROOT / "examples" / "18-quantum-features.qwl.yaml"
sys.path.insert(0, str(ROOT / "examples"))
from lib import quantum_features as qf  # noqa: E402

METRICS = ("feature_error", "quantum_log_loss")


def run(dataset, precision, simulator, home):
    sets = ["--set", f"dataset={dataset}", "--set", f"precision={precision}"]
    done = subprocess.run(["qwl", "run", str(WORKLOAD), "--simulator", simulator, "--json", "-q", *sets],
                          capture_output=True, text=True, cwd=home, env={**os.environ, "QWL_HOME": str(home)})
    if done.returncode != 0:
        sys.exit(done.stderr[-3000:])
    return json.loads(done.stdout)


def noisy(dataset, precision, simulator, seed):
    """The workload's comparison with features measured on a fake machine: Z-basis and X-basis counts of each
    observation's compiled circuit, 1 / precision² shots each."""
    from qiskit import transpile
    from qiskit_aer import AerSimulator
    from qiskit_ibm_runtime import fake_provider

    backend = getattr(fake_provider, simulator)()
    sim = AerSimulator.from_backend(backend)
    shots = int(round(1 / precision ** 2))
    prepared = qf.prepare(dataset)
    base = qf.feature_circuit()
    zc, xc = base.copy(), base.copy()
    xc.h([0, 1])
    zc.measure_all()
    xc.measure_all()
    tz, tx = transpile([zc, xc], backend, optimization_level=3, seed_transpiler=1)
    order = lambda qc: sorted(qc.parameters, key=lambda p: p.index)          # noqa: E731
    circuits = []
    for row in prepared["angles"]:
        circuits += [tz.assign_parameters(dict(zip(order(tz), row))), tx.assign_parameters(dict(zip(order(tx), row)))]
    result = sim.run(circuits, shots=shots, seed_simulator=seed).result()
    sign = lambda bits, q: 1 - 2 * int(bits[-1 - q])                          # noqa: E731
    values = {name: [] for name in qf.OBSERVABLES}
    for i in range(len(prepared["angles"])):
        z, x = result.get_counts(2 * i), result.get_counts(2 * i + 1)
        mean = lambda counts, f: sum(n * f(b) for b, n in counts.items()) / shots          # noqa: E731
        values["iz"].append(mean(z, lambda b: sign(b, 0)))
        values["zi"].append(mean(z, lambda b: sign(b, 1)))
        values["zz"].append(mean(z, lambda b: sign(b, 0) * sign(b, 1)))
        values["ix"].append(mean(x, lambda b: sign(b, 0)))
        values["xi"].append(mean(x, lambda b: sign(b, 1)))
    return qf.fit(values, prepared)


def at_random(dataset, precision, trials, rng):
    """The metrics of a device that reads 0 or 1 at random: each value the average of 1 / precision² random signs."""
    prepared = qf.prepare(dataset)
    shots = int(round(1 / precision ** 2))
    found = {m: [] for m in METRICS}
    for _ in range(trials):
        values = {name: (2 * rng.binomial(shots, 0.5, size=prepared["observations"]) - shots) / shots
                  for name in qf.OBSERVABLES}
        out = qf.fit(values, prepared)
        for m in METRICS:
            found[m].append(out[m])
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--simulators", default="FakeKingston,FakeFez")
    parser.add_argument("--precisions", default="0.05,0.1")
    parser.add_argument("--trials", type=int, default=50, help="trials of the random device per case")
    args = parser.parse_args()
    rng = np.random.default_rng(1505)
    precisions = [float(p) for p in args.precisions.split(",")]
    table = []
    with tempfile.TemporaryDirectory() as home:
        for dataset in qf.DATASETS:
            ideal = run(dataset, 0.05, "ideal", pathlib.Path(home))
            print(f"{dataset:8s} ideal: feature error {ideal['feature_error']:.4f}, quantum log loss "
                  f"{ideal['quantum_log_loss']:.3f} (original {ideal['results'][0]['test_log_loss']:.3f}, constant "
                  f"{ideal['constant_log_loss']:.3f})", flush=True)
            for precision in precisions:
                chance = at_random(dataset, precision, args.trials, rng)
                for sim in args.simulators.split(","):
                    out = noisy(dataset, precision, sim, seed=len(table) + 1)
                    row = {"dataset": dataset, "precision": precision, "simulator": sim, **{m: out[m] for m in METRICS},
                           "random": {m: (min(chance[m]), max(chance[m])) for m in METRICS}}
                    table.append(row)
                    print(f"{dataset:8s} {precision:<5} {sim:13s} feature error {out['feature_error']:.4f}, quantum log "
                          f"loss {out['quantum_log_loss']:.3f}   random device: feature error "
                          f"{row['random']['feature_error'][0]:.3f} or more, log loss "
                          f"{row['random']['quantum_log_loss'][0]:.3f} or more", flush=True)
    print("\nOver all cases:")
    for m in METRICS:
        print(f"  {m}: noisy at most {max(r[m] for r in table):.4f}; the random device at least "
              f"{min(r['random'][m][0] for r in table):.4f}")


if __name__ == "__main__":
    main()
