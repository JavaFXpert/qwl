"""Static table of gates usable in inline ``ops``.

name -> (number of parameters, number of qubits). Each name is both a Qiskit
standard gate and a ``QuantumCircuit`` method, so ``- rz(theta): 0`` lowers to
``qc.rz(theta, 0)``. Generated from ``get_standard_gate_name_mapping()`` in
Qiskit 2.6; kept static so validation works without Qiskit installed.
"""

GATES = {
    "ccx": (0, 3), "ccz": (0, 3), "ch": (0, 2), "cp": (1, 2), "crx": (1, 2),
    "cry": (1, 2), "crz": (1, 2), "cs": (0, 2), "csdg": (0, 2), "cswap": (0, 3),
    "csx": (0, 2), "cu": (4, 2), "cx": (0, 2), "cy": (0, 2), "cz": (0, 2),
    "dcx": (0, 2), "ecr": (0, 2), "h": (0, 1), "id": (0, 1), "iswap": (0, 2),
    "p": (1, 1), "r": (2, 1), "rcccx": (0, 4), "rccx": (0, 3), "rx": (1, 1),
    "rxx": (1, 2), "ry": (1, 1), "ryy": (1, 2), "rz": (1, 1), "rzx": (1, 2),
    "rzz": (1, 2), "s": (0, 1), "sdg": (0, 1), "swap": (0, 2), "sx": (0, 1),
    "sxdg": (0, 1), "t": (0, 1), "tdg": (0, 1), "u": (3, 1), "x": (0, 1),
    "y": (0, 1), "z": (0, 1),
}

# Structural keys an op mapping may use instead of a gate name.
STRUCTURAL = {"measure", "reset", "barrier", "delay", "if", "for", "while", "box", "instruction"}
BARE_OPS = {"measure_all", "barrier"}
