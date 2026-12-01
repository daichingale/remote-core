"""Delivery timing statistics.

These metrics measure sender-side frame delivery durations, not end-to-end display latency.
"""

import statistics
from typing import Sequence


def summarize_delivery(samples: Sequence[float]) -> tuple[float, float] | None:
    """Compute p50 and p95 delivery latencies from samples.

    Args:
        samples: Frame delivery durations in milliseconds. Must be finite and nonnegative.

    Returns:
        Tuple of (p50, p95) latencies, or None if input is empty.

    Raises:
        ValueError: If any sample is negative, infinite, or NaN.
    """
    # Return None for empty input
    if not samples:
        return None

    # Validate samples and create sorted copy
    sorted_samples = sorted(samples)

    for value in samples:
        if value < 0 or value != value or abs(value) == float('inf'):
            raise ValueError(f"Invalid sample value: {value!r}")

    # Compute p50 using statistics.median
    p50 = statistics.median(sorted_samples)

    # Compute p95 using nearest-rank method
    n = len(sorted_samples)
    p95_index = n - n // 20 - 1
    p95 = sorted_samples[p95_index]

    return (p50, p95)
