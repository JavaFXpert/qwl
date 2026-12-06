"""Classical pieces of 15-maxcut-vqe: the ansatz, the cost of a graph, and the cut read from samples.

A graph is a list of edges, each ``[i, j]`` or ``[i, j, weight]``, on the nodes ``0 .. nodes - 1``. The ansatz
does not depend on the graph: only its width does. So a workflow approved for six qubits can be given any graph
on six nodes when it is run, and its circuit stays the one the plan approved.
"""

import itertools

from qiskit import QuantumCircuit
from qiskit.circuit import ParameterVector
from qiskit.quantum_info import SparsePauliOp


def edges_of(graph, nodes):
    """The graph as ``(i, j, weight)`` triples, checked against the number of nodes."""
    edges = []
    for edge in graph:
        if len(edge) not in (2, 3):
            raise ValueError(f"an edge is [i, j] or [i, j, weight], not {edge!r}")
        i, j, weight = int(edge[0]), int(edge[1]), float(edge[2]) if len(edge) == 3 else 1.0
        if not (0 <= i < nodes and 0 <= j < nodes) or i == j:
            raise ValueError(f"edge {edge!r}: nodes are 0 to {nodes - 1}, and an edge joins two different ones")
        edges.append((i, j, weight))
    if not edges:
        raise ValueError("the graph has no edges")
    return edges


def ansatz(nodes, layers=1):
    """Rotations about Y on every qubit, with a line of CZ gates between rounds of them.

    The line suits a heavy-hex device: it needs no swaps. Any cut is a basis state, which the rotations alone can
    reach; the CZ gates let the state hold more than one good cut while the optimiser looks.
    """
    theta = ParameterVector("t", (layers + 1) * nodes)
    qc = QuantumCircuit(nodes, name="ansatz")
    k = 0
    for layer in range(layers + 1):
        for q in range(nodes):
            qc.ry(theta[k], q)
            k += 1
        if layer < layers:
            for q in range(nodes - 1):
                qc.cz(q, q + 1)
    return qc


def cost(nodes, graph):
    """The sum over the edges of weight/2 * Z_i Z_j. Its lowest value belongs to the largest cut:
    cut = (total weight) / 2 - cost."""
    terms = [("ZZ", [i, j], weight / 2) for i, j, weight in edges_of(graph, nodes)]
    return SparsePauliOp.from_sparse_list(terms, num_qubits=nodes).simplify()


def _cut(sides, edges):
    return sum(weight for i, j, weight in edges if sides[i] != sides[j])


def best_cut(samples, nodes, graph):
    """The best cut among the sampled states, the cut of the average shot, and the largest cut there is.

    ``samples`` is the BitArray of the sampled ansatz. Qiskit writes qubit 0 last in a bitstring, so node ``i`` is
    on side ``bitstring[-1 - i]``. The largest cut is found by trying every assignment, for graphs of up to 20
    nodes; above that it is ``None``.
    """
    edges = edges_of(graph, nodes)
    counts = samples.get_counts()
    shots = sum(counts.values())
    cuts = {bits: _cut([bits[-1 - i] for i in range(nodes)], edges) for bits in counts}
    bits = max(cuts, key=lambda b: (cuts[b], counts[b]))
    mean = sum(cuts[b] * counts[b] for b in counts) / shots
    largest = None
    if nodes <= 20:
        largest = max(_cut((0,) + sides, edges) for sides in itertools.product((0, 1), repeat=nodes - 1))
    return {
        "cut": cuts[bits],
        "bitstring": bits,
        "partition": [[i for i in range(nodes) if bits[-1 - i] == side] for side in "01"],
        "mean_cut": mean,
        "largest_cut": largest,
        "ratio": cuts[bits] / largest if largest else None,
        "mean_ratio": mean / largest if largest else None,
        "share_on_largest": sum(counts[b] for b in counts if cuts[b] == largest) / shots if largest else None,
    }
