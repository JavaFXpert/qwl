"""Write examples/lib/feature_data.json: the datasets of examples/18-quantum-features.qwl.yaml, made with scikit-learn,
which the workload itself does not need.

    python tools/make_feature_data.py

Each dataset is 240 synthetic observations of two features and a label, split once into training (144), validation
(48) and test (48) rows, stratified by label, exactly as the course notebook "Where Quantum Computing Fits in Finance"
splits its own (section 1.5): `moons` is the notebook's ("two moons", noise 0.22, seed 73). `circles` (one ring
inside another) and `xor` (a checkerboard of four clusters) are two more curved boundaries for the demo's page, made
and split the same way. A row is [x1, x2, label, set], set 0 for training, 1 validation, 2 test.
"""

import json
import pathlib

import numpy as np
from sklearn.datasets import make_circles, make_moons
from sklearn.model_selection import train_test_split

SEED = 73
OUT = pathlib.Path(__file__).resolve().parents[1] / "examples" / "lib" / "feature_data.json"


def split(y, seed=SEED):
    """The notebook's learning_data(): 20% test, then 25% of the rest for validation, stratified by label."""
    trainval, test = train_test_split(np.arange(len(y)), test_size=.2, stratify=y, random_state=seed)
    train, valid = train_test_split(trainval, test_size=.25, stratify=y[trainval], random_state=seed + 1)
    sets = np.zeros(len(y), dtype=int)
    sets[valid], sets[test] = 1, 2
    return sets


def rows(X, y):
    sets = split(y)
    return [[float(a), float(b), int(label), int(s)] for (a, b), label, s in zip(X, y, sets)]


def xor(n=240, seed=SEED):
    """Four clusters at the corners of a square: label 1 where the two features have opposite signs."""
    rng = np.random.default_rng(seed)
    corners = np.array([[1, 1], [-1, -1], [1, -1], [-1, 1]], dtype=float)
    which = np.arange(n) % 4
    X = corners[which] + rng.normal(scale=0.45, size=(n, 2))
    return X, (which >= 2).astype(int)


def main():
    data = {"moons": rows(*make_moons(n_samples=240, noise=.22, random_state=SEED)),
            "circles": rows(*make_circles(n_samples=240, noise=.12, factor=.45, random_state=SEED)),
            "xor": rows(*xor())}
    OUT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print("written", OUT, {k: len(v) for k, v in data.items()})


if __name__ == "__main__":
    main()
