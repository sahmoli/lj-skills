#!/usr/bin/env python3
"""Closed-World Statistical, Arithmetic & Estimand Forensic Verifier (`lj-read` v5.0, stdlib only).

Enforces the Zero-Mental-Math Law for Statistical Conclusion Validity (Shadish, Cook & Campbell 2002):
LLMs act strictly as semantic compilers extracting anchored numeric tuples from text, tables,
supplements, and figures; this deterministic engine executes closed-form mathematical checks
with explicit rounding-tolerance bounds:

  1. `se_vs_sd_trap`      : Detects SE mislabeled as SD (or vice versa) across two-group comparisons
                            `(mean1, spread1, n1, mean2, spread2, n2)` + `t`/`F`/`p` or single-group
                            `(mean, spread, n, ci95_low, ci95_high)`, computing exact meta-analytic
                            weight inflation (`n`x variance distortion) if left uncorrected.
  2. `statcheck_p`        : Exact closed-form recomputation of two-tailed/one-tailed p-values for
                            `t`, `F`, `chi2`, `z`, and Pearson `r` (pure stdlib Lentz continued-fraction
                            incomplete beta & gamma), accounting for reported decimal rounding bounds
                            and flagging `gross_decision_error` (significance flip across alpha).
  3. `df_sample_audit`    : Compares declared total sample `N` or `n_clusters` against `df`-implied
                            effective sample size (`silent_sample_attrition` vs `pseudoreplicated_df`).
  4. `grim_grimmer_debit` : Integer-granularity impossibility checks for means (`GRIM`), standard
                            deviations (`GRIMMER`), and binary proportions (`DEBIT`).
  5. `partition_and_scale`: Mutually-exclusive subgroup sum/percentage conservation, percentage-change
                            / fold-change / `ln` vs `log10` response-ratio check, `2x2` Odds Ratio check,
                            and 10^k unit-conversion error detection (Black Spatula class).
  6. `transduce_estimand` : Converts verified group summaries into meta-analysis-ready `lnRR` + `V_lnRR`
                            and `Hedges_g` + `V_g` rows with explicit provenance status.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

VERIFIER_VERSION = "lj-verify-numerics/v5.0"


# ---------------------------------------------------------------------------
# Pure-stdlib exact special functions (Regularized Incomplete Beta & Gamma)
# ---------------------------------------------------------------------------

def _betacf(a: float, b: float, x: float) -> float:
    """Lentz's continued fraction for regularized incomplete beta I_x(a, b)."""
    max_it = 200
    eps = 3.0e-14
    fpmin = 1.0e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_it + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delt = d * c
        h *= delt
        if abs(delt - 1.0) < eps:
            return h
    raise RuntimeError(f"betainc continued fraction failed to converge for a={a}, b={b}, x={x}")


def betainc_reg(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta function I_x(a, b) for 0 <= x <= 1, a > 0, b > 0."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    bt = math.exp(lbeta + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def gammaincc_reg(a: float, x: float) -> float:
    """Upper regularized incomplete gamma Q(a, x) = 1 - P(a, x)."""
    if x <= 0.0:
        return 1.0
    if a <= 0.0:
        return 0.0
    eps = 3.0e-14
    fpmin = 1.0e-300
    gln = math.lgamma(a)
    if x < a + 1.0:
        ap = a
        summ = 1.0 / a
        delt = summ
        for _ in range(400):
            ap += 1.0
            delt *= x / ap
            summ += delt
            if abs(delt) < abs(summ) * eps:
                p = summ * math.exp(-x + a * math.log(x) - gln)
                return max(0.0, min(1.0, 1.0 - p))
        raise RuntimeError(f"gammaincc series failed to converge for a={a}, x={x}")
    b = x + 1.0 - a
    c = 1.0 / fpmin
    d = 1.0 / max(b, fpmin)
    h = d
    for i in range(1, 401):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < fpmin:
            d = fpmin
        c = b + an / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delt = d * c
        h *= delt
        if abs(delt - 1.0) < eps:
            q = math.exp(-x + a * math.log(x) - gln) * h
            return max(0.0, min(1.0, q))
    raise RuntimeError(f"gammaincc continued fraction failed to converge for a={a}, x={x}")


def _tail(two_tailed: bool | None, alternative: str | None) -> str:
    if two_tailed is not None and type(two_tailed) is not bool:
        raise ValueError("two_tailed must be boolean")
    if alternative is None:
        if two_tailed is False:
            raise ValueError("a one-sided test requires less or greater")
        return "two-sided"
    if alternative not in ("less", "greater", "two-sided"):
        raise ValueError("unsupported alternative")
    if two_tailed is not None and two_tailed != (alternative == "two-sided"):
        raise ValueError("conflicting tail declarations")
    return alternative


def p_from_z(z: float, two_tailed: bool | None = None, *, alternative: str | None = None) -> float:
    tail = _tail(two_tailed, alternative)
    if not math.isfinite(z):
        raise ValueError("nonfinite statistic")
    if tail == "two-sided":
        return math.erfc(abs(z) / math.sqrt(2.0))
    return 0.5 * math.erfc((z if tail == "greater" else -z) / math.sqrt(2.0))


def p_from_t(t_val: float, df: float, two_tailed: bool | None = None, *, alternative: str | None = None) -> float:
    tail = _tail(two_tailed, alternative)
    if not math.isfinite(df) or not math.isfinite(t_val) or df <= 0:
        raise ValueError("require finite t and positive df")
    x = df / (df + t_val * t_val)
    both = betainc_reg(0.5 * df, 0.5, x)
    if tail == "two-sided":
        return both
    small = 0.5 * both
    return small if (t_val >= 0) == (tail == "greater") else 1.0 - small


def p_from_f(f_val: float, df1: float, df2: float) -> float:
    if df1 <= 0 or df2 <= 0 or f_val < 0:
        raise ValueError("invalid F or degrees of freedom")
    if f_val == 0.0:
        return 1.0
    x = df2 / (df2 + df1 * f_val)
    return betainc_reg(0.5 * df2, 0.5 * df1, x)


def p_from_chi2(chi2_val: float, df: float) -> float:
    if df <= 0 or chi2_val < 0:
        raise ValueError("invalid chi2 or df")
    return gammaincc_reg(0.5 * df, 0.5 * chi2_val)


def t_crit_975(df: float) -> float:
    """Bisection inverse for two-tailed alpha=0.05 critical t value."""
    if df <= 0:
        return 1.959963984540054
    if df > 1e5:
        return 1.959963984540054
    lo, hi = 1.95, 13.0 if df >= 1 else 100.0
    while p_from_t(hi, df, two_tailed=True) > 0.05:
        hi *= 2.0
    for _ in range(70):
        mid = 0.5 * (lo + hi)
        if p_from_t(mid, df, two_tailed=True) > 0.05:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _infer_decimals(val_or_str: Any, default: int = 2) -> int:
    if isinstance(val_or_str, int) and not isinstance(val_or_str, bool):
        return 0
    s = str(val_or_str).strip()
    if "e" in s.lower():
        base, exp_s = s.lower().split("e", 1)
        exp = int(exp_s)
        base_dec = len(base.split(".", 1)[1]) if "." in base else 0
        return max(0, base_dec - exp)
    if "." in s:
        frac = s.split(".", 1)[1].rstrip()
        if isinstance(val_or_str, float) and frac == "0":
            return default
        return len(frac)
    return 0 if isinstance(val_or_str, str) else default


def _half_ulp(val_or_str: Any) -> float:
    d = _infer_decimals(val_or_str, default=2)
    return 0.5 * (10.0 ** (-d))


# ---------------------------------------------------------------------------
# Forensic Checkers
# ---------------------------------------------------------------------------

def check_stat(item: dict[str, Any]) -> dict[str, Any]:
    """Verify test statistic (t, F, chi2, z, r) against reported p-value with rounding bounds."""
    kind = str(item.get("stat_type", "")).lower().strip()
    raw_stat = item["stat_value"]
    stat = float(raw_stat)
    half = _half_ulp(item.get("stat_str", raw_stat))
    if any(isinstance(item.get(k), bool) for k in ("stat_value", "p_reported", "alpha", "df", "df1", "df2")):
        raise ValueError("boolean supplied as a number")
    if kind in ("f", "chi2", "chisq"):
        if item.get("two_tailed") not in (None, False) or item.get("alternative") not in (None, "greater", "omnibus"):
            raise ValueError("omnibus test requires the upper tail")
        tail = "greater"
    elif item.get("two_tailed") is False and item.get("alternative") is None:
        return {"check": "statcheck_p", "id": item.get("id", ""), "locator": item.get("locator", ""),
                "verdict": "abstain_missing_alternative", "gross_significance_flip": None}
    else:
        tail = _tail(item.get("two_tailed"), item.get("alternative"))
    alpha = float(item.get("alpha", 0.05))
    p_rep = float(item["p_reported"])
    p_op = str(item.get("p_operator", "=")).strip()  # "=", "<", ">"
    p_half = _half_ulp(item.get("p_str", item["p_reported"]))

    if (not all(math.isfinite(v) for v in (stat, p_rep, alpha, half, p_half))
            or not 0 <= p_rep <= 1 or not 0 < alpha < 1 or p_op not in ("=", "<", ">")
            or (kind == "r" and abs(stat) > 1)
            or (kind in ("f", "chi2", "chisq") and stat < 0)):
        raise ValueError("invalid statistic, p-value, operator or alpha")
    for k in ("df", "df1", "df2"):
        if k in item and (not math.isfinite(float(item[k])) or float(item[k]) <= 0):
            raise ValueError("invalid degrees of freedom")

    def _eval(s: float) -> float:
        if kind == "t":
            return p_from_t(s, float(item["df"]), alternative=tail)
        if kind == "f":
            return p_from_f(max(0.0, s), float(item["df1"]), float(item["df2"]))
        if kind in ("chi2", "chisq"):
            return p_from_chi2(max(0.0, s), float(item["df"]))
        if kind == "z":
            return p_from_z(s, alternative=tail)
        if kind == "r":
            df = float(item["df"])
            r_clamped = max(-0.9999999, min(0.9999999, s))
            t_eq = r_clamped * math.sqrt(df / max(1e-15, 1.0 - r_clamped * r_clamped))
            return p_from_t(t_eq, df, alternative=tail)
        raise ValueError(f"Unsupported stat_type: {kind!r}")

    p_exact = _eval(stat)
    s_lo = stat - half if kind in ("t", "z", "r") else max(0.0, stat - half)
    s_hi = stat + half
    if kind == "r":
        s_lo, s_hi = max(-0.999999, s_lo), min(0.999999, s_hi)
    candidates = [_eval(s_lo), p_exact, _eval(s_hi)]
    if s_lo <= 0.0 <= s_hi and kind in ("t", "z", "r"):
        candidates.append(_eval(0.0))
    p_min, p_max = min(candidates), max(candidates)

    if p_op == "<":
        consistent = p_min < p_rep
    elif p_op == ">":
        consistent = p_max > p_rep
    else:
        consistent = (p_min - p_half - 1e-12) <= p_rep <= (p_max + p_half + 1e-12)

    rep_claims_sig = (p_op == "<" and p_rep <= alpha + 1e-12) or (p_op == "=" and p_rep < alpha - 1e-12)
    rep_claims_nonsig = (p_op == ">" and p_rep >= alpha - 1e-12) or (p_op == "=" and p_rep >= alpha - 1e-12)
    gross_flip = not consistent and ((rep_claims_sig and p_min >= alpha) or (rep_claims_nonsig and p_max < alpha))

    verdict = "consistent"
    if not consistent:
        verdict = "confirmed_gross_decision_error" if gross_flip else "confirmed_numerical_p_mismatch"

    return {
        "check": "statcheck_p",
        "id": item.get("id", ""),
        "locator": item.get("locator", ""),
        "verdict": verdict,
        "alternative": tail,
        "p_recomputed": p_exact if 0 < p_exact < 0.000001 else round(p_exact, 6),
        "p_rounding_interval": [round(p_min, 6), round(p_max, 6)],
        "p_reported": f"{p_op} {p_rep}",
        "gross_significance_flip": gross_flip,
    }


def check_se_vs_sd(item: dict[str, Any]) -> dict[str, Any]:
    """Detect SE mislabeled as SD (or SD mislabeled as SE) via CI or two-group t/p cross-check."""
    label = str(item.get("reported_spread_label", "SD")).upper().strip()
    loc = item.get("locator", "")
    cid = item.get("id", "")

    # Case A: Single-group Mean + Spread + n + 95% CI
    if "ci95_low" in item and "ci95_high" in item and "mean" in item:
        mean = float(item["mean"])
        spread = float(item["spread"])
        n = int(item["n"])
        ci_low, ci_high = float(item["ci95_low"]), float(item["ci95_high"])
        ci_half = 0.5 * abs(ci_high - ci_low)
        ci_mid = 0.5 * (ci_low + ci_high)
        if ci_half > 0 and abs(ci_mid - mean) / ci_half > 0.25:
            return {
                "check": "se_vs_sd_trap",
                "id": cid,
                "locator": loc,
                "verdict": "abstain_asymmetric_or_transformed_ci",
                "detail": f"95% CI midpoint ({ci_mid:.4g}) is asymmetric around reported mean ({mean:.4g}); likely link/log-scale CI.",
            }
        tc = t_crit_975(max(1, n - 1))
        z975 = 1.959963984540054
        err_if_se = min(abs(ci_half - tc * spread), abs(ci_half - z975 * spread)) / max(ci_half, 1e-9)
        err_if_sd = min(abs(ci_half - tc * (spread / math.sqrt(n))), abs(ci_half - z975 * (spread / math.sqrt(n)))) / max(ci_half, 1e-9)

        if label == "SD" and err_if_se < 0.08 and err_if_sd > 0.30 and n >= 2:
            return {
                "check": "se_vs_sd_trap",
                "id": cid,
                "locator": loc,
                "verdict": "confirmed_se_mislabeled_as_sd",
                "meta_weight_inflation_if_uncorrected": f"{n}x variance underestimate",
                "detail": (
                    f"Reported '{label}'={spread} (n={n}) yields 95% CI half-width {tc * spread / math.sqrt(n):.4g} if SD, "
                    f"but {tc * spread:.4g} if SE vs reported CI half-width {ci_half:.4g}."
                ),
                "corrected_sd": round(spread * math.sqrt(n), 6),
            }
        if label == "SE" and err_if_sd < 0.08 and err_if_se > 0.30 and n >= 2:
            return {
                "check": "se_vs_sd_trap",
                "id": cid,
                "locator": loc,
                "verdict": "confirmed_sd_mislabeled_as_se",
                "detail": f"Reported 'SE'={spread} matches 95% CI half-width {ci_half:.4g} only when divided by sqrt({n}).",
                "corrected_se": round(spread / math.sqrt(n), 6),
            }
        return {"check": "se_vs_sd_trap", "id": cid, "locator": loc, "verdict": "consistent"}

    # Case B: Two-group comparison (mean1, spread1, n1, mean2, spread2, n2) + reported t or p
    m1, s1, n1 = float(item["mean1"]), float(item["spread1"]), int(item["n1"])
    m2, s2, n2 = float(item["mean2"]), float(item["spread2"]), int(item["n2"])
    diff = abs(m1 - m2)
    df_pool = max(1, n1 + n2 - 2)

    def _welch_df(v1: float, v2: float) -> float:
        num = (v1 + v2) ** 2
        den = (v1 * v1) / max(1, n1 - 1) + (v2 * v2) / max(1, n2 - 1)
        return max(1.0, num / max(den, 1e-18))

    # Welch SE (with Welch-Satterthwaite df) and Student pooled SE (with pooled df)
    v1_sd, v2_sd = (s1 * s1) / n1, (s2 * s2) / n2
    se_diff_if_sd = math.sqrt(v1_sd + v2_sd)
    df_welch_sd = _welch_df(v1_sd, v2_sd)
    s2_pooled_sd = (((n1 - 1) * s1 * s1) + ((n2 - 1) * s2 * s2)) / df_pool
    se_pooled_if_sd = math.sqrt(s2_pooled_sd * (1.0 / n1 + 1.0 / n2))

    v1_se, v2_se = s1 * s1, s2 * s2
    se_diff_if_se = math.sqrt(v1_se + v2_se)
    df_welch_se = _welch_df(v1_se, v2_se)
    sd1_from_se, sd2_from_se = s1 * math.sqrt(n1), s2 * math.sqrt(n2)
    s2_pooled_se = (((n1 - 1) * sd1_from_se * sd1_from_se) + ((n2 - 1) * sd2_from_se * sd2_from_se)) / df_pool
    se_pooled_if_se = math.sqrt(s2_pooled_se * (1.0 / n1 + 1.0 / n2))

    t_if_sd = diff / max(se_diff_if_sd, 1e-15)
    t_pooled_sd = diff / max(se_pooled_if_sd, 1e-15)
    t_if_se = diff / max(se_diff_if_se, 1e-15)
    t_pooled_se = diff / max(se_pooled_if_se, 1e-15)

    p_cand_sd = (p_from_t(t_if_sd, df_welch_sd), p_from_t(t_pooled_sd, df_pool))
    p_cand_se = (p_from_t(t_if_se, df_welch_se), p_from_t(t_pooled_se, df_pool))
    p_if_sd = p_cand_sd[0]
    p_if_se = p_cand_se[0]

    verdict = "consistent"
    detail = ""
    if "t_reported" in item and item["t_reported"] is not None:
        t_rep = abs(float(item["t_reported"]))
        rel_sd = min(abs(t_if_sd - t_rep), abs(t_pooled_sd - t_rep)) / max(t_rep, 0.1)
        rel_se = min(abs(t_if_se - t_rep), abs(t_pooled_se - t_rep)) / max(t_rep, 0.1)
        if label == "SD" and rel_se < 0.12 and rel_sd > 0.45:
            verdict = "confirmed_se_mislabeled_as_sd"
            detail = f"Table labels spread as SD, giving |t|={t_if_sd:.3f} (pooled {t_pooled_sd:.3f}), whereas treating spread as SE gives |t|={t_if_se:.3f}, matching reported |t|={t_rep:.3f}."
        elif label == "SE" and rel_sd < 0.12 and rel_se > 0.45:
            verdict = "confirmed_sd_mislabeled_as_se"
            detail = f"Table labels spread as SE, giving |t|={t_if_se:.3f} (pooled {t_pooled_se:.3f}), whereas treating spread as SD gives |t|={t_if_sd:.3f}, matching reported |t|={t_rep:.3f}."
    elif "p_reported" in item and item["p_reported"] is not None:
        p_rep = float(item["p_reported"])
        lp_rep = math.log10(max(p_rep, 1e-12))
        dist_sd = min(abs(math.log10(max(pc, 1e-12)) - lp_rep) for pc in p_cand_sd)
        dist_se = min(abs(math.log10(max(pc, 1e-12)) - lp_rep) for pc in p_cand_se)
        if label == "SD" and dist_se < 0.30 and dist_sd > 1.25:
            verdict = "confirmed_se_mislabeled_as_sd"
            detail = f"Under reported 'SD', Welch/pooled p <= {max(p_cand_sd):.2e}, contradicting p={p_rep}; treating spread as SE gives p={p_if_se:.3g}."
        elif label == "SE" and dist_sd < 0.30 and dist_se > 1.25:
            verdict = "confirmed_sd_mislabeled_as_se"
            detail = f"Under reported 'SE', Welch/pooled p >= {min(p_cand_se):.3g}, contradicting p={p_rep}; treating spread as SD gives p={p_if_sd:.3g}."

    out: dict[str, Any] = {
        "check": "se_vs_sd_trap",
        "id": cid,
        "locator": loc,
        "verdict": verdict,
        "t_if_sd": round(t_if_sd, 4),
        "t_if_se": round(t_if_se, 4),
        "p_if_sd": round(p_if_sd, 6),
        "p_if_se": round(p_if_se, 6),
    }
    if verdict == "confirmed_se_mislabeled_as_sd":
        out["corrected_sd1"] = round(s1 * math.sqrt(n1), 6)
        out["corrected_sd2"] = round(s2 * math.sqrt(n2), 6)
        out["meta_weight_inflation_if_uncorrected"] = f"~{round(0.5 * (n1 + n2), 1)}x variance underestimate"
        out["detail"] = detail
    elif detail:
        out["detail"] = detail
    return out


def check_df_sample(item: dict[str, Any]) -> dict[str, Any]:
    """Check declared sample N / cluster count against degrees-of-freedom-implied sample size."""
    design = str(item.get("design", "two_group_t")).lower()
    df_rep = float(item["df_reported"])
    k_params = int(item.get("n_parameters", 2))
    n_implied = df_rep + k_params
    if design == "paired_t":
        n_implied = df_rep + 1
    elif design == "anova_f":
        df1 = float(item.get("df1", 1))
        n_implied = df1 + df_rep + 1

    n_decl = item.get("n_declared")
    n_clusters = item.get("n_independent_clusters")
    verdict = "consistent"
    notes: list[str] = []

    if n_clusters is not None and n_implied > float(n_clusters) * 1.25:
        verdict = "confirmed_pseudoreplicated_df_inflation"
        notes.append(
            f"df={df_rep:g} implies n_eff={n_implied:g} observations, exceeding {n_clusters} independent clusters/sites."
        )
    elif n_decl is not None and abs(n_implied - float(n_decl)) >= 1.0:
        if n_implied < float(n_decl):
            verdict = "confirmed_silent_sample_attrition"
            dropped = int(round(float(n_decl) - n_implied))
            notes.append(f"df={df_rep:g} implies analytical n={n_implied:g} vs declared N={n_decl} ({dropped} units silently excluded).")
        else:
            verdict = "confirmed_df_exceeds_declared_n"
            notes.append(f"df={df_rep:g} implies analytical n={n_implied:g} > declared N={n_decl}.")

    return {
        "check": "df_sample_audit",
        "id": item.get("id", ""),
        "locator": item.get("locator", ""),
        "verdict": verdict,
        "n_implied_by_df": n_implied,
        "n_declared": n_decl,
        "n_independent_clusters": n_clusters,
        "detail": " ".join(notes),
    }


def check_grim_grimmer(item: dict[str, Any]) -> dict[str, Any]:
    """GRIM & GRIMMER granularity test for integer/count measurements (n <= 10^decimals)."""
    n = int(item["n"])
    items_per_score = int(item.get("items", 1))
    denom = n * max(1, items_per_score)
    mean_str = str(item["mean_str"]).strip()
    mean_val = float(mean_str)
    d_mean = _infer_decimals(mean_str, default=2)
    loc = item.get("locator", "")
    cid = item.get("id", "")

    if denom > (10 ** d_mean):
        return {
            "check": "grim_grimmer",
            "id": cid,
            "locator": loc,
            "verdict": "not_applicable_n_exceeds_granularity",
            "n_effective": denom,
        }

    half_mean = 0.5 * (10.0 ** (-d_mean))
    k_lo = math.floor((mean_val - half_mean) * denom - 1e-9)
    k_hi = math.ceil((mean_val + half_mean) * denom + 1e-9)
    valid_sums = [
        k for k in range(max(0, k_lo), k_hi + 1)
        if abs((k / denom) - mean_val) <= half_mean + 1e-12
    ]
    if not valid_sums:
        return {
            "check": "grim_grimmer",
            "id": cid,
            "locator": loc,
            "verdict": "confirmed_grim_impossible_mean",
            "detail": f"No integer sum divided by {denom} rounds to {mean_str} at {d_mean} decimal places.",
        }

    # Optional GRIMMER SD check for single-item integer counts (items_per_score == 1, n <= 500)
    if "sd_str" in item and item["sd_str"] is not None and items_per_score == 1 and n <= 500 and n > 1:
        sd_str = str(item["sd_str"]).strip()
        sd_val = float(sd_str)
        d_sd = _infer_decimals(sd_str, default=2)
        sd_lo = max(0.0, sd_val - 0.5 * (10.0 ** (-d_sd)))
        sd_hi = sd_val + 0.5 * (10.0 ** (-d_sd))
        grimmer_ok = False
        for sum_x in valid_sums:
            # Sample variance s^2 = (sum_x2 - sum_x^2 / n) / (n - 1) => sum_x2 must be an integer
            # Furthermore sum_x2 and sum_x must have the same parity!
            s2_min = (n - 1) * (sd_lo * sd_lo) + (sum_x * sum_x) / n
            s2_max = (n - 1) * (sd_hi * sd_hi) + (sum_x * sum_x) / n
            for sum_x2 in range(max(0, math.floor(s2_min) - 1), math.ceil(s2_max) + 2):
                if (sum_x2 - sum_x) % 2 != 0:
                    continue
                if sum_x2 < (sum_x * sum_x) / n - 1e-9:
                    continue
                s_cand = math.sqrt(max(0.0, (sum_x2 - (sum_x * sum_x) / n) / (n - 1)))
                if abs(s_cand - sd_val) <= 0.5 * (10.0 ** (-d_sd)) + 1e-12:
                    grimmer_ok = True
                    break
            if grimmer_ok:
                break
        if not grimmer_ok:
            return {
                "check": "grim_grimmer",
                "id": cid,
                "locator": loc,
                "verdict": "confirmed_grimmer_impossible_sd",
                "detail": f"Mean {mean_str} passes GRIM, but no integer sum-of-squares for n={n} rounds to sample SD={sd_str}.",
            }

    return {"check": "grim_grimmer", "id": cid, "locator": loc, "verdict": "consistent"}


def check_partition_or_ratio(item: dict[str, Any]) -> dict[str, Any]:
    """Verify mutually-exclusive subgroup totals, percentage changes, ln vs log10, or 10^k unit slips."""
    mode = str(item.get("subtype", "partition_sum")).lower()
    loc = item.get("locator", "")
    cid = item.get("id", "")

    if mode == "partition_sum":
        if not item.get("mutually_exclusive", False) or not item.get("same_observation_unit", False):
            return {
                "check": "partition_and_scale",
                "id": cid,
                "locator": loc,
                "verdict": "skipped_non_exclusive_or_mixed_units",
                "detail": "Subgroups must be confirmed mutually exclusive and on identical observation units before sum check.",
            }
        raw_parts = item["parts"]
        parts = [float(x) for x in raw_parts]
        raw_total = item["reported_total"]
        total = float(raw_total)
        default_tol = sum(_half_ulp(x) for x in raw_parts) + _half_ulp(raw_total) + 1e-9
        tol = float(item["tolerance"]) if "tolerance" in item else default_tol
        calc = sum(parts)
        verdict = "consistent" if abs(calc - total) <= tol else "confirmed_partition_sum_mismatch"
        return {
            "check": "partition_and_scale",
            "id": cid,
            "locator": loc,
            "verdict": verdict,
            "sum_recomputed": round(calc, 6),
            "reported_total": total,
            "diff": round(calc - total, 6),
        }

    if mode in ("pct_change", "log_response_ratio", "unit_product"):
        a = float(item["baseline_or_a"])
        b = float(item["treatment_or_b"])
        rep = float(item["reported_result"])
        tol = float(item.get("tolerance", max(_half_ulp(item.get("reported_str", rep)) * 1.5, 0.01)))

        if mode == "pct_change":
            exact = ((b - a) / a) * 100.0
            verdict = "consistent" if abs(exact - rep) <= tol else "confirmed_pct_change_mismatch"
            return {
                "check": "partition_and_scale",
                "id": cid,
                "locator": loc,
                "verdict": verdict,
                "recomputed_pct_change": round(exact, 4),
                "reported_result": rep,
            }
        if mode == "log_response_ratio":
            ln_rr = math.log(b / a)
            log10_rr = math.log10(b / a)
            if abs(ln_rr - rep) <= tol:
                verdict, note = "consistent", "Matches natural log ln(B/A)."
            elif abs(log10_rr - rep) <= tol:
                verdict, note = "confirmed_log10_mislabeled_as_lnrr", "Reported value equals log10(B/A), not natural log ln(B/A) (off by factor 2.3026!)."
            elif abs(-ln_rr - rep) <= tol:
                verdict, note = "confirmed_sign_inverted_lnrr", "Reported lnRR has inverted control/treatment sign."
            else:
                verdict, note = "confirmed_lnrr_mismatch", f"Neither ln ({ln_rr:.4f}) nor log10 ({log10_rr:.4f}) matches {rep}."
            return {
                "check": "partition_and_scale",
                "id": cid,
                "locator": loc,
                "verdict": verdict,
                "ln_rr": round(ln_rr, 6),
                "log10_rr": round(log10_rr, 6),
                "reported_result": rep,
                "detail": note,
            }
        if mode == "unit_product":
            exact = a * b
            ratio = exact / rep if rep != 0 else math.inf
            log10_ratio = round(math.log10(abs(ratio)), 3) if ratio > 0 and math.isfinite(ratio) else None
            if abs(exact - rep) <= tol:
                verdict = "consistent"
            elif log10_ratio is not None and abs(log10_ratio - round(log10_ratio)) < 0.01 and round(log10_ratio) != 0:
                verdict = f"confirmed_power_of_10_scaling_error_10e{int(round(log10_ratio))}"
            else:
                verdict = "confirmed_arithmetic_product_mismatch"
            return {
                "check": "partition_and_scale",
                "id": cid,
                "locator": loc,
                "verdict": verdict,
                "recomputed": round(exact, 6),
                "reported_result": rep,
                "ratio_exact_over_reported": round(ratio, 6) if math.isfinite(ratio) else None,
            }

    raise ValueError(f"Unsupported partition_or_ratio subtype: {mode!r}")


def transduce_estimand(item: dict[str, Any]) -> dict[str, Any]:
    """Convert verified two-group summary statistics into meta-analysis-ready lnRR & Hedges' g."""
    spread_type = str(item.get("spread_type", "SD")).upper().strip()
    if spread_type not in ("SD", "SE"):
        raise ValueError(f"spread_type must be 'SD' or 'SE' (got {spread_type!r})")
    nt, nc = item["n_treatment"], item["n_control"]
    if any(type(n) is not int or n < 2 for n in (nt, nc)):
        raise ValueError("group sizes must be integers >= 2")
    mt, mc = float(item["mean_treatment"]), float(item["mean_control"])
    raw_st = float(item.get("sd_treatment", item.get("spread_treatment")))
    raw_sc = float(item.get("sd_control", item.get("spread_control")))
    if not all(math.isfinite(v) for v in (mt, mc, raw_st, raw_sc)) or min(raw_st, raw_sc) < 0:
        raise ValueError("nonfinite means or invalid spread")
    sdt = raw_st * math.sqrt(nt) if spread_type == "SE" else raw_st
    sdc = raw_sc * math.sqrt(nc) if spread_type == "SE" else raw_sc
    df = nt + nc - 2
    sd_pooled = math.sqrt(((nt - 1) * sdt * sdt + (nc - 1) * sdc * sdc) / max(1, df))
    j_corr = 1.0 - (3.0 / max(1.0, 4.0 * df - 1.0))
    cohens_d = ((mt - mc) / sd_pooled) if sd_pooled > 0 else None
    hedges_g = (cohens_d * j_corr) if cohens_d is not None else None
    v_d = ((nt + nc) / (nt * nc) + (cohens_d * cohens_d) / (2.0 * (nt + nc))) if cohens_d is not None else None
    v_g = (j_corr * j_corr * v_d) if v_d is not None else None

    ln_rr = None
    v_ln_rr = None
    if mt > 0 and mc > 0:
        ln_rr = math.log(mt / mc)
        v_ln_rr = (sdt * sdt) / (nt * mt * mt) + (sdc * sdc) / (nc * mc * mc)

    return {
        "check": "transduce_estimand",
        "verdict": "computed" if hedges_g is not None or ln_rr is not None else "abstain_undefined",
        "id": item.get("id", ""),
        "estimand": item.get("estimand", ""),
        "cluster_unit": item.get("cluster_unit", "unverified_unit"),
        "provenance_mode": item.get("provenance_mode", "direct_table_cell"),
        "locator": item.get("locator", ""),
        "n_treatment": nt,
        "n_control": nc,
        "lnRR": round(ln_rr, 6) if ln_rr is not None else None,
        "V_lnRR": round(v_ln_rr, 6) if v_ln_rr is not None else None,
        "SE_lnRR": round(math.sqrt(v_ln_rr), 6) if v_ln_rr is not None else None,
        "Hedges_g": round(hedges_g, 6) if hedges_g is not None else None,
        "V_g": round(v_g, 6) if v_g is not None else None,
        "SE_g": round(math.sqrt(v_g), 6) if v_g is not None else None,
    }


DISPATCH = {
    "statcheck_p": check_stat,
    "se_vs_sd_trap": check_se_vs_sd,
    "df_sample_audit": check_df_sample,
    "grim_grimmer": check_grim_grimmer,
    "partition_and_scale": check_partition_or_ratio,
    "transduce_estimand": transduce_estimand,
}


def run_batch(items: list[dict[str, Any]]) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    discrepancies = 0
    for idx, item in enumerate(items):
        kind = str(item.get("check", "")).strip() if isinstance(item, dict) else ""
        fn = DISPATCH.get(kind)
        if fn is None:
            results.append({"index": idx, "check": kind, "verdict": "error_unknown_check"})
            continue
        try:
            res = fn(item)
            results.append(res)
            if str(res.get("verdict", "")).startswith("confirmed_"):
                discrepancies += 1
        except Exception as exc:
            results.append({"index": idx, "check": kind, "id": item.get("id", ""), "verdict": f"error_invalid_input: {exc}"})
    return {
        "schema_version": VERIFIER_VERSION,
        "total_checks": len(results),
        "unverified": sum(r.get("verdict") not in ("consistent", "computed")
                          and not str(r.get("verdict")).startswith("confirmed_") for r in results),
        "confirmed_discrepancies": discrepancies,
        "results": results,
    }


sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.store import create_once, report_conflicts


@report_conflicts
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Closed-world statistical, granularity & arithmetic forensic verifier (`lj-read` v5.0).")
    ap.add_argument("--input", type=Path, help="JSON file containing a list of numeric check items (or '-' for stdin)")
    ap.add_argument("--inline-json", default="", help="Inline JSON list/dict of check item(s)")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    ap.add_argument("--fail-on-discrepancy", action="store_true", help="Exit 1 when >=1 confirmed discrepancy is proven")
    args = ap.parse_args(argv)

    if args.inline_json:
        payload = json.loads(args.inline_json)
    elif args.input:
        raw = sys.stdin.read() if str(args.input) == "-" else args.input.read_text(encoding="utf-8-sig")
        payload = json.loads(raw)
    else:
        ap.error("Provide --input <checks.json|-> or --inline-json '<json>'.")

    items = payload.get("checks", [payload]) if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        ap.error("expected a list of checks")
    report = run_batch(items)
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        create_once(args.out, rendered)
    print(rendered, end="")
    if args.fail_on_discrepancy and report["confirmed_discrepancies"] > 0:
        return 1
    if args.fail_on_discrepancy and (report["unverified"] or not items):
        return 11
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
