"""The interval ab reports with repeats: expanded percentile bootstrap over tasks."""

from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from groundhog import stats  # noqa: E402


@pytest.mark.parametrize("df,value", [(1, 12.7062), (2, 4.3027), (5, 2.5706), (9, 2.2622),
                                      (19, 2.0930), (35, 2.0301), (1000, 1.9623)])
def test_t_quantile_matches_tables(df, value):
    assert stats.t_quantile(0.975, df) == pytest.approx(value, abs=1e-4)
    assert stats.t_quantile(0.025, df) == pytest.approx(-value, abs=1e-4)


def plain_percentile(diffs, seed=0, resamples=10000):
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(sum(rng.choices(diffs, k=n)) / n for _ in range(resamples))
    return means[int(0.025 * resamples)], means[int(0.975 * resamples) - 1]


def test_wider_than_the_plain_percentile_on_few_tasks():
    diffs = [0.0] * 12 + [-0.4, -0.2, 0.2, -0.6, -1.0, 0.4, -0.2, 0.0]
    lo, hi = stats.task_bootstrap(diffs)
    plo, phi = plain_percentile(diffs)
    assert lo < plo and hi > phi
    assert (hi - lo) / (phi - plo) < 1.25


def test_converges_to_the_percentile_on_many_tasks():
    rng = random.Random(1)
    diffs = [rng.choice((-1, -0.5, 0, 0, 0, 0.5)) for _ in range(400)]
    lo, hi = stats.task_bootstrap(diffs)
    plo, phi = plain_percentile(diffs)
    assert (hi - lo) == pytest.approx(phi - plo, rel=0.03)


def test_deterministic_and_degenerate():
    diffs = [0.2, -0.4, 0.0, 0.6, -0.2]
    assert stats.task_bootstrap(diffs, seed=3) == stats.task_bootstrap(diffs, seed=3)
    assert stats.task_bootstrap([0.0] * 10) == (0.0, 0.0)
    assert stats.task_bootstrap([0.5]) == (0.5, 0.5)
    assert stats.task_bootstrap([]) == (-1.0, 1.0)
