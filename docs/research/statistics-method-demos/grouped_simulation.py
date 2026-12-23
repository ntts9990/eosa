"""Explore grouped percentile coverage under a synthetic beta-binomial design."""

from __future__ import annotations

import itertools
import math
from random import Random
from statistics import mean

TRIALS = 900
RESAMPLES = 1200
SEED = 721603
ALPHA = 0.05
TARGET = 0.20

MISSINGNESS_DESIGN = (12, True, .4)
DESIGNS = (
    (2, False, .4),
    (6, False, .4),
    (6, True, .4),
    (12, True, .0),
    MISSINGNESS_DESIGN,
    (20, False, .4),
    (20, True, .4),
    (40, True, .4),
)


def percentile(sample: list[float], probability: float) -> float:
    ordered = sorted(sample)
    rank = (len(sample) - 1) * probability
    lower = math.floor(rank)
    return ordered[lower] + (ordered[math.ceil(rank)] - ordered[lower]) * (rank - lower)


def covers(sample: list[float]) -> bool:
    return percentile(sample, ALPHA / 2) <= TARGET <= percentile(sample, 1 - ALPHA / 2)


def coverage(
    count: int, uneven: bool, intracluster_correlation: float, *, missing: bool, seed: int
) -> None:
    generator = Random(seed)
    sizes = [30 if index % 4 == 0 else 3 for index in range(count)] if uneven else [8] * count
    planned = sum(sizes)
    draws = [generator.choices(range(count), k=count) for _ in range(RESAMPLES)]
    denominators = [sum(sizes[index] for index in row) for row in draws]
    cluster_covered = case_covered = incomplete = 0
    observed_rates: list[float] = []
    for _ in range(TRIALS):
        concentration = (1 / intracluster_correlation - 1) if intracluster_correlation else None
        probabilities = (
            [generator.betavariate(TARGET * concentration, (1 - TARGET) * concentration)
             for _ in sizes]
            if concentration is not None else [TARGET] * count
        )
        successes = [
            generator.binomialvariate(size, probability)
            for size, probability in zip(sizes, probabilities, strict=True)
        ]
        clusters = [
            sum(successes[index] for index in row) / denominator
            for row, denominator in zip(draws, denominators, strict=True)
        ]
        cluster_covered += covers(clusters)
        hits = sum(successes)
        cases = [
            generator.binomialvariate(planned, hits / planned) / planned
            for _ in range(RESAMPLES)
        ]
        case_covered += covers(cases)
        if missing:
            retained_hits = generator.binomialvariate(hits, 0.40)
            retained_misses = generator.binomialvariate(planned - hits, 0.95)
            observed = retained_hits + retained_misses
            incomplete += observed != planned
            if observed:
                observed_rates.append(retained_hits / observed)
    print(
        f"K={count:2} uneven={uneven!s:5} ICC={intracluster_correlation:.1f} "
        f"cluster={cluster_covered / TRIALS:.3f} case={case_covered / TRIALS:.3f}"
    )
    if observed_rates:
        print(
            f"    incomplete={incomplete / TRIALS:.3f} "
            f"complete-case estimate={mean(observed_rates):.3f} target={TARGET:.3f}"
        )


def sign_flip(count: int, *, symmetric: bool, seed: int) -> None:
    generator = Random(seed)
    vectors = list(itertools.product((-1, 1), repeat=count))
    rejected = 0
    for _ in range(TRIALS):
        sums = (
            generator.choices((-1, 1), k=count)
            if symmetric
            else generator.choices((-1, 4), weights=(0.8, 0.2), k=count)
        )
        statistic = abs(sum(sums))
        extreme = sum(
            abs(sum(sign * total for sign, total in zip(row, sums, strict=True))) >= statistic
            for row in vectors
        )
        rejected += extreme / len(vectors) <= ALPHA
    print(f"K={count} sign symmetric={symmetric} rejection={rejected / TRIALS:.3f}")


def main() -> None:
    """Show coverage, informative missingness, sign-flip calibration and two rate targets."""
    for index, design in enumerate(DESIGNS):
        coverage(*design, missing=design == MISSINGNESS_DESIGN, seed=SEED + index)
    for index, symmetric in enumerate((True, False)):
        sign_flip(6, symmetric=symmetric, seed=SEED + len(DESIGNS) + index)
    sizes = (50, 1, 1, 1)
    for events in ((0, 0, 0, 0), (40, 0, 0, 0), (0, 1, 1, 1)):
        case_rate = sum(events) / sum(sizes)
        cluster_rate = sum(count > 0 for count in events) / len(sizes)
        print(f"sizes={sizes} violations={events} case={case_rate:.4f} cluster={cluster_rate:.4f}")
    case_upper = 1 - ALPHA ** (1 / sum(sizes))
    cluster_upper = 1 - ALPHA ** (1 / len(sizes))
    print(f"zero upper endpoints case={case_upper:.4f} cluster={cluster_upper:.4f}")


if __name__ == "__main__":
    main()
