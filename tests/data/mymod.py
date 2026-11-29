def with_echo(circuit):
    """Toy transform on an ISA circuit: append a barrier and re-measure nothing else."""
    out = circuit.copy()
    out.barrier()
    return out
