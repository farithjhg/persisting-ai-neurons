"""Small statistics for the brain's own measurements. Standard library only."""

import functools
import math


def _binomial_cdf(k, n, p):
    """P(X <= k) for X ~ Binomial(n, p), summed in log space."""
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 1.0 if k >= n else 0.0
    total = 0.0
    for i in range(k + 1):
        log_term = (math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1)
                    + i * math.log(p) + (n - i) * math.log1p(-p))
        total += math.exp(log_term)
    return min(1.0, total)


@functools.lru_cache(maxsize=4096)
def clopper_pearson_upper(wrong, n, confidence=0.95):
    """One-sided exact upper bound on a wrong rate: the p at which seeing at most ``wrong`` errors in ``n`` has
    probability 1 - confidence. With no observations nothing is bounded, so it is 1.0."""
    if n <= 0 or wrong >= n:
        return 1.0
    alpha = 1.0 - confidence
    low, high = wrong / n, 1.0
    for _ in range(200):
        middle = (low + high) / 2
        if _binomial_cdf(wrong, n, middle) > alpha:
            low = middle
        else:
            high = middle
    return high
