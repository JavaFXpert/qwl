"""An external eigensolver, as a workload sees one: read a file, print JSON.

Reads the bitstring matrix written by the workload, diagonalizes the projected
Hamiltonian, and prints ``{"energy": ..., "dimension": ...}``.

Under an MPI launcher (srun, mpirun) with mpi4py installed, each rank solves an
independent random batch of the samples and rank 0 reports the lowest energy,
which is how sample-based diagonalization is usually distributed. Without MPI
it solves the whole set in one process. A production deployment would put a
distributed eigensolver here; the contract with the workload stays the same.
"""

import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lib.ising import ground_energy, hamiltonian  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--bits", required=True, help=".npy boolean matrix, one sampled basis state per row")
parser.add_argument("--sites", type=int, required=True)
parser.add_argument("--j", type=float, default=1.0)
parser.add_argument("--h", type=float, default=0.7)
parser.add_argument("--samples-per-batch", type=int, default=0, help="rows per batch under MPI (0 = all)")
args = parser.parse_args()

try:
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rank, size = comm.Get_rank(), comm.Get_size()
except ImportError:
    comm, rank, size = None, 0, 1

matrix = np.unique(np.load(args.bits), axis=0)
operator = hamiltonian(args.sites, args.j, args.h)
if size > 1 and 0 < args.samples_per_batch < len(matrix):
    rows = np.random.default_rng(rank).choice(len(matrix), args.samples_per_batch, replace=False)
    batch = matrix[rows]
else:
    batch = matrix
energy = ground_energy(batch, operator)
energies = comm.gather(energy, root=0) if comm is not None else [energy]

if rank == 0:
    print(json.dumps({"energy": float(min(energies)), "dimension": int(len(batch)), "ranks": size}))
