"""QWL - a declarative workload language for Qiskit on IBM Quantum.

A QWL document says *what* a workload is (circuits, observables, tasks) and,
separately, *where* it runs (target and runtime). The compiler lowers it to
plain Qiskit Python plus, where asked, Slurm job scripts or a managed-workflow
bundle. Generated code has no runtime dependency on this package.
"""

__version__ = "0.3.11"
LANGUAGE_VERSION = "0.3"
