"""Classical post-processing for the bell-demo workload."""


def correlation(counts):
    """Summarise a two-qubit histogram.

    Returns the share of shots where both qubits agreed (00 or 11),
    and the ZZ correlation <ZZ> = P(agree) - P(disagree).
    """
    total = sum(counts.values())
    agree = sum(n for bits, n in counts.items() if bits in ("00", "11"))
    p_agree = agree / total
    return {
        "shots": total,
        "agree_fraction": round(p_agree, 4),
        "zz_correlation": round(2 * p_agree - 1, 4),
        "entangled": p_agree > 0.9,
    }
