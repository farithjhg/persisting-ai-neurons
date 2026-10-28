"""Proof metrics, the Clopper-Pearson bound and the verdict for a pilot replay.

The verdict is a screen, not the design's K3 or K4 test: PASS says the paired, expert-labelled pilot is worth
paying for; FAIL says the data already shows harm or a loss; INCONCLUSIVE lists every condition not yet met."""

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


def verdict(metrics, thresholds):
    """PASS only when every condition holds; FAIL on evidence of harm or loss; INCONCLUSIVE otherwise. ``reasons``
    lists every failed or unmet condition."""
    failed, unmet = [], []
    served, promotions, economics = metrics["would_serve"], metrics["promotions"], metrics["economics"]
    minimum, limit = thresholds["min_labelled"], thresholds["max_wrong_upper"]
    if served.get("high_risk_unverified"):
        failed.append(f"{served['high_risk_unverified']} trusted answer(s) on high-risk keys without a source read "
                      "or review (E2 or E5)")
    bound = served["wrong_upper_95"]
    if served["labelled"] >= minimum:
        if bound > limit:
            failed.append(f"wrong-rate upper bound {bound:.4f} exceeds {limit} over {served['labelled']} labelled "
                          "answers")
    else:
        unmet.append(f"only {served['labelled']} labelled would-serve answers; at least {minimum} are needed")
        if bound > limit:
            unmet.append(f"wrong-rate upper bound {bound:.4f} is above {limit} (too few labels to decide)")
    share = promotions.get("automatic_share")
    if not promotions.get("total"):
        unmet.append("no promotions: nothing became trusted")
    elif share < thresholds["min_automatic_share"]:
        unmet.append(f"automatic share of promotions {share:.2f} is below {thresholds['min_automatic_share']}")
    if economics is None:
        unmet.append("economics inputs are missing, so the learned share's value cannot be weighed against its cost")
    elif economics["net"] <= 0:
        failed.append(f"the learned share's monthly value {economics['monthly_value']:.2f} does not exceed hosting "
                      f"plus review cost {economics['monthly_cost']:.2f}")
    result = "FAIL" if failed else "INCONCLUSIVE" if unmet else "PASS"
    return {"result": result, "reasons": failed + unmet}


def _rate(value):
    return "n/a" if value is None else f"{value:.2%}"


def markdown(result):
    """The report for people: keys, counts and rates only, no transcript content."""
    hit, served, promotions = result["trusted_hit_rate"], result["would_serve"], result["promotions"]
    avoided, k2, economics = result["avoided"], result["k2"], result["economics"]
    cost = "n/a" if avoided["cost"] is None else f"{avoided['cost']:.2f}"
    lines = [
        "# Pilot replay report", "",
        f"**Verdict: {result['verdict']['result']}**", "",
    ]
    lines += [f"- {reason}" for reason in result["verdict"]["reasons"]] or ["- every condition is met"]
    lines += [
        "", "This replay is a screen in report-back shadow mode, not the paired expert-labelled test (K3, K4). See "
        "`examples/pilot/README.md`, \"What this does not prove\".", "",
        "## Inputs", "",
        "| Records | Keys | Labelled | Outcomes | Days | Captures refused | Answer errors |",
        "|---|---|---|---|---|---|---|",
        f"| {result['inputs']['records']} | {result['inputs']['keys']} | {result['inputs']['labelled']} | "
        f"{result['inputs']['outcomes']} | {result['inputs']['days']:.1f} | {result['captures_refused']} | "
        f"{result['decisions'].get('error', 0)} |", "",
        "## Trusted hit rate (questions the Brain would have answered without the model)", "",
        "| Overall | Last 14 days | Seed claims | Learned claims | Learned, last 14 days |", "|---|---|---|---|---|",
        f"| {_rate(hit['overall'])} | {_rate(hit['last_14_days'])} | {_rate(hit['seed'])} | {_rate(hit['learned'])} | "
        f"{_rate(hit['learned_last_14_days'])} |", "",
        "## Would-serve answers", "",
        "| Answers | Differ from the model | Labelled | Wrong | Wrong-rate upper bound (95%) | Model wrong on the same |",
        "|---|---|---|---|---|---|",
        f"| {served['answers']} | {served['differ_from_model']} | {served['labelled']} | {served['wrong']} | "
        f"{_rate(served['wrong_upper_95'])} | {served['model_wrong_on_same']} |", "",
        "## Promotions", "",
        "| Total | Automatic | Automatic share | With customer outcomes | Bases |", "|---|---|---|---|---|",
        f"| {promotions['total']} | {promotions['automatic']} | {_rate(promotions['automatic_share'])} | "
        f"{promotions['from_use']} | {', '.join(f'{b} {n}' for b, n in promotions['by_basis'].items()) or 'none'} |",
        "",
        "## Avoided model work (tenant-reported)", "",
        "| Model calls | Input tokens | Output tokens | Cost |", "|---|---|---|---|",
        f"| {avoided['model_calls']} | {avoided['input_tokens']} | {avoided['output_tokens']} | "
        f"{cost} |", "",
        "## Economics (monthly, from the learned share of the last 14 days)", "",
    ]
    if economics is None:
        lines.append("Not evaluated: the catalogue has no economics inputs.")
    else:
        lines += ["| Value | Cost | Net |", "|---|---|---|",
                  f"| {economics['monthly_value']:.2f} | {economics['monthly_cost']:.2f} | {economics['net']:.2f} |"]
    lines += ["", f"## Learnable share (K2 inputs): {_rate(k2['learnable_share'])}", "",
              "| Key | Answers | Accept rate | Mean weight | Askers per day | Days to 3 accepts | Learnable | Why not |",
              "|---|---|---|---|---|---|---|---|"]
    for key, row in k2["keys"].items():
        days = "n/a" if row["days_to_three_accepts"] is None else f"{row['days_to_three_accepts']:.1f}"
        weight = "n/a" if row["mean_weight"] is None else f"{row['mean_weight']:.2f}"
        lines.append(f"| {key} | {row['answers']} | {_rate(row['accept_rate'])} | {weight} | "
                     f"{row['askers_per_day']:.2f} | {days} | {'yes' if row['learnable'] else 'no'} | "
                     f"{', '.join(row['why_not']) or '-'} |")
    lines += ["", f"Thresholds: {', '.join(f'{k}={v}' for k, v in result['thresholds'].items())}. "
              f"Policy {result['policy']}. Product readiness is not established.", ""]
    return "\n".join(lines)
