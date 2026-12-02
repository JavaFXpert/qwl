"""Classical pieces of the sample-based diagonalization examples.

This is ordinary user code. A workload refers to these functions by name
(``lib.ising:hamiltonian``) and QWL wires their inputs and outputs.
"""

import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit import Parameter
from qiskit.quantum_info import SparsePauliOp


def hamiltonian(sites, j=1.0, h=0.7):
    """Open transverse-field Ising chain:  H = -j sum Z_i Z_{i+1} - h sum X_i."""
    terms = [("ZZ", [i, i + 1], -j) for i in range(sites - 1)] + [("X", [i], -h) for i in range(sites)]
    return SparsePauliOp.from_sparse_list(terms, num_qubits=sites)


def exact_energy(sites, j=1.0, h=0.7):
    """Ground energy of the same chain from its free-fermion solution, for checking results at any size.

    The open transverse-field Ising chain maps to free fermions; its ground energy is minus the sum of
    the singular values of the bidiagonal matrix with ``h`` on the diagonal and ``j`` above it.
    """
    matrix = np.diag(np.full(sites, float(h))) + np.diag(np.full(sites - 1, float(j)), 1)
    return -float(np.linalg.svd(matrix, compute_uv=False).sum())


def sampling_circuit(sites, j=1.0, h=0.7, dt=0.3, steps=2):
    """|00...0> evolved under H for time (k + 1) * dt by Trotter steps, then measured.

    ``k`` is a circuit parameter: a workload binds it to a loop index or to a
    sweep. The evolution spreads amplitude from the aligned state onto the basis
    states that matter for the ground state, which is all sampling has to achieve.
    """
    k = Parameter("k")
    time = (k + 1) * dt
    qc = QuantumCircuit(sites, name="evolve")
    for _ in range(steps):
        for start in (0, 1):
            for i in range(start, sites - 1, 2):
                qc.rzz(-2 * j * time / steps, i, i + 1)
        for i in range(sites):
            qc.rx(-2 * h * time / steps, i)
    qc.measure_all()
    return qc


def unique_bitstrings(samples, prior=None):
    """Unique sampled basis states as a boolean matrix (rows = states), merged with ``prior``."""
    matrix = samples.to_bool_array().reshape(-1, samples.num_bits)   # pools the shots of a sweep
    if prior is not None and len(prior):
        matrix = np.vstack([np.asarray(prior, dtype=bool), matrix])
    return np.unique(matrix, axis=0)


def ground_energy(bitstrings, hamiltonian):
    """Lowest eigenvalue of ``hamiltonian`` projected into the span of ``bitstrings``."""
    from qiskit_addon_sqd.qubit import project_operator_to_subspace, sort_and_remove_duplicates

    matrix = sort_and_remove_duplicates(np.asarray(bitstrings, dtype=bool))
    projected = project_operator_to_subspace(matrix, hamiltonian)
    if projected.shape[0] <= 4096:
        return float(np.linalg.eigvalsh(projected.toarray())[0])
    from scipy.sparse.linalg import eigsh

    return float(eigsh(projected, k=1, which="SA", return_eigenvectors=False)[0])


def merge_and_solve(samples, hamiltonian, prior=None):
    """One classical step of the loop: grow the subspace with the new samples and diagonalize in it."""
    bitstrings = unique_bitstrings(samples, prior)
    return {"bitstrings": bitstrings, "energy": ground_energy(bitstrings, hamiltonian),
            "dimension": int(len(bitstrings))}


def report(solver_output, sites):
    """Turn the external solver's JSON into the workload's final record."""
    return {"energy_per_site": solver_output["energy"] / sites, **solver_output}
