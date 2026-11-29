"""The classical step of 06-feedback-search: one bisection update."""

import math


def bisect(low, high, angle, observed, target):
    """Narrow the bracket [low, high] around the angle where <Z> = target.

    On [0, pi], <Z> = cos(angle) falls as the angle grows, so a reading above the
    target means the angle is still too small.
    """
    if observed > target:
        low = angle
    else:
        high = angle
    return {"low": low, "high": high, "next_angle": (low + high) / 2, "angle": angle,
            "error": abs(observed - target), "exact": math.acos(target)}
