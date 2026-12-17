from __future__ import annotations

import math


def unbiased_pass_at_k(n: int, c: int, k: int) -> float:
    """Unbiased estimator for pass@k (Chen et al., Codex): 1 - C(n-c, k) / C(n, k)."""
    if n <= 0 or k <= 0:
        return 0.0
    k_eff = min(k, n)
    if c <= 0:
        return 0.0
    if n - c < k_eff:
        return 1.0
    return round(1.0 - (math.comb(n - c, k_eff) / math.comb(n, k_eff)), 4)


def pass_pow_k(n: int, c: int, k: int) -> float:
    """Probability of succeeding k consecutive independent trials: (c / n)^k (Tau-bench pass^k)."""
    if n <= 0 or k <= 0:
        return 0.0
    p = max(0.0, min(1.0, c / n))
    return round(p**k, 4)


def wilson_ci_95(passed: int, total: int, z: float = 1.959964) -> tuple[float, float]:
    """95% Wilson score confidence interval for a binomial proportion (returned in 0..100%)."""
    if total <= 0:
        return 0.0, 0.0
    p = max(0.0, min(1.0, passed / total))
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)) / denom
    lo = max(0.0, center - half) * 100.0
    hi = min(1.0, center + half) * 100.0
    return round(lo, 1), round(hi, 1)


def exact_binomial_two_sided_p(k_success: int, n_trials: int) -> float:
    """Exact two-sided binomial sign test p-value under H0: p = 0.5."""
    if n_trials <= 0:
        return 1.0
    k_tail = min(k_success, n_trials - k_success)
    if k_tail * 2 == n_trials:
        return 1.0
    # Compute cumulative tail probability using log-space comb for large n
    total = 0.0
    log_half_n = -n_trials * math.log(2.0)
    for i in range(k_tail + 1):
        log_c = math.lgamma(n_trials + 1) - math.lgamma(i + 1) - math.lgamma(n_trials - i + 1)
        total += math.exp(log_c + log_half_n)
    return round(min(1.0, 2.0 * total), 4)


def mcnemar_p_value(fixed: int, regressed: int) -> float:
    """Exact two-sided McNemar test on discordant pairs (fixed vs regressed)."""
    discordant = max(0, fixed) + max(0, regressed)
    if discordant == 0:
        return 1.0
    return exact_binomial_two_sided_p(min(fixed, regressed), discordant)


def cohens_kappa(tp: int, tn: int, fp: int, fn: int) -> float | None:
    """Cohen's kappa between automated grader (predicted) and human reviewer (ground truth).

    tp: auto=pass, human=pass
    tn: auto=fail, human=fail
    fp: auto=pass, human=fail (false positive / missed failure)
    fn: auto=fail, human=pass (false negative / false alarm)
    """
    n = tp + tn + fp + fn
    if n == 0:
        return None
    po = (tp + tn) / n
    p_auto_pos = (tp + fp) / n
    p_human_pos = (tp + fn) / n
    p_auto_neg = (tn + fn) / n
    p_human_neg = (tn + fp) / n
    pe = p_auto_pos * p_human_pos + p_auto_neg * p_human_neg
    if abs(1.0 - pe) < 1e-9:
        return 1.0 if abs(po - 1.0) < 1e-9 else 0.0
    return round((po - pe) / (1.0 - pe), 3)


def classification_metrics(tp: int, tn: int, fp: int, fn: int) -> dict[str, float | None]:
    """Compute precision, recall, F1, and Cohen's kappa for auto-vs-human alignment."""
    precision = round(tp / (tp + fp) * 100.0, 1) if (tp + fp) > 0 else None
    recall = round(tp / (tp + fn) * 100.0, 1) if (tp + fn) > 0 else None
    if precision is not None and recall is not None and (precision + recall) > 0:
        f1 = round(2.0 * precision * recall / (precision + recall), 1)
    else:
        f1 = None
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "cohens_kappa": cohens_kappa(tp, tn, fp, fn),
    }
