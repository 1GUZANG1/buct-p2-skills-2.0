#!/usr/bin/env python3
"""Stdlib-only statistical core for the 统计分析与结果解读 / 多步骤数据分析 skills.

Implements descriptive statistics, Welch/Student t tests, one-way ANOVA,
Kruskal-Wallis, Mann-Whitney U, Pearson/Spearman correlation, OLS slope with
confidence interval, normality screening and multiple-comparison correction.

No scipy/numpy required; if scipy is present the caller may prefer it, but this
module keeps the numbers reproducible in a bare Python image.
"""
import math

# ---------------------------------------------------------------- special funcs
def _betacf(a, b, x):
    MAXIT, EPS, FPMIN = 200, 3.0e-12, 1.0e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < EPS:
            break
    return h


def betai(a, b, x):
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                  + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def norm_cdf(z):
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def norm_ppf(p):
    """Inverse normal CDF (Acklam approximation)."""
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00]
    plow, phigh = 0.02425, 1 - 0.02425
    if p < plow:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > phigh:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
           (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def t_cdf(t, df):
    x = df / (df + t * t) if t != 0 else 1.0
    p = betai(df / 2.0, 0.5, x) if df > 0 else 1.0
    return 1.0 - p / 2.0 if t > 0 else p / 2.0


def t_ppf(p, df):
    lo, hi = -1e3, 1e3
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def f_tail_p(f, d1, d2):
    """Upper-tail probability P(F >= f) for the F distribution (i.e. the p value)."""
    if f <= 0:
        return 1.0
    return betai(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f))


def chi2_cdf(x, df):
    if x <= 0:
        return 0.0
    a = df / 2.0
    z = x / 2.0
    if z < a + 1.0:
        term = 1.0 / a
        total = term
        n = 0
        while n < 500:
            n += 1
            term *= z / (a + n)
            total += term
            if abs(term) < abs(total) * 1e-14:
                break
        return total * math.exp(-z + a * math.log(z) - math.lgamma(a))
    # continued fraction for upper incomplete gamma
    FPMIN, EPS = 1e-300, 1e-12
    b = z + 1.0 - a
    c = 1.0 / FPMIN
    d = 1.0 / b
    h = d
    for i in range(1, 500):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < FPMIN:
            d = FPMIN
        c = b + an / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < EPS:
            break
    q = math.exp(-z + a * math.log(z) - math.lgamma(a)) * h
    return 1.0 - q


# ------------------------------------------------------------------ descriptives
def mean(xs):
    return sum(xs) / len(xs) if xs else None


def sd(xs):
    n = len(xs)
    if n < 2:
        return None
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))


def quantile(xs, p):
    if not xs:
        return None
    s = sorted(xs)
    if len(s) == 1:
        return s[0]
    pos = (len(s) - 1) * p
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(s) - 1)
    frac = pos - lo
    return s[lo] * (1 - frac) + s[hi] * frac


def skewness(xs):
    n = len(xs)
    if n < 3:
        return None
    m, s = mean(xs), sd(xs)
    if not s:
        return 0.0
    return (n / ((n - 1) * (n - 2))) * sum(((x - m) / s) ** 3 for x in xs)


def kurtosis_excess(xs):
    n = len(xs)
    if n < 4:
        return None
    m, s = mean(xs), sd(xs)
    if not s:
        return 0.0
    s4 = sum(((x - m) / s) ** 4 for x in xs)
    return (n * (n + 1) / ((n - 1) * (n - 2) * (n - 3))) * s4 - 3 * (n - 1) ** 2 / ((n - 2) * (n - 3))


def describe(xs, label=""):
    xs = [x for x in xs if x is not None]
    n = len(xs)
    d = {"label": label, "n": n}
    if n == 0:
        return d
    m, s = mean(xs), sd(xs)
    d.update({
        "mean": m, "sd": s, "se": (s / math.sqrt(n)) if s is not None else None,
        "median": quantile(xs, 0.5), "q1": quantile(xs, 0.25), "q3": quantile(xs, 0.75),
        "min": min(xs), "max": max(xs),
        "ci95_mean": t_ci_mean(xs),
        "skewness": skewness(xs), "kurtosis_excess": kurtosis_excess(xs),
    })
    if n >= 4:
        iqr = d["q3"] - d["q1"]
        lo, hi = d["q1"] - 1.5 * iqr, d["q3"] + 1.5 * iqr
        d["iqr_outliers"] = [x for x in xs if x < lo or x > hi]
        d["n_iqr_outliers"] = len(d["iqr_outliers"])
    return d


def t_ci_mean(xs):
    n = len(xs)
    if n < 2:
        return None
    m, s = mean(xs), sd(xs)
    if s is None or s == 0:
        return [m, m]
    tcrit = t_ppf(0.975, n - 1)
    half = tcrit * s / math.sqrt(n)
    return [m - half, m + half]


# --------------------------------------------------------------------- inference
def welch_t(x1, x2):
    n1, n2 = len(x1), len(x2)
    m1, m2 = mean(x1), mean(x2)
    v1, v2 = (sd(x1) ** 2 if sd(x1) is not None else 0.0), (sd(x2) ** 2 if sd(x2) is not None else 0.0)
    se = math.sqrt(v1 / n1 + v2 / n2) if n1 and n2 else None
    if not se:
        return None
    t = (m1 - m2) / se
    df_num = (v1 / n1 + v2 / n2) ** 2
    df_den = (v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1) if n1 > 1 and n2 > 1 else 0
    df = df_num / df_den if df_den > 0 else (n1 + n2 - 2)
    p = 2 * (1 - t_cdf(abs(t), df))
    # Hedges-corrected Cohen's d with pooled SD
    sp2 = ((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2) if (n1 + n2 - 2) > 0 else None
    d = (m1 - m2) / math.sqrt(sp2) if sp2 and sp2 > 0 else None
    if d is not None:
        J = 1 - 3 / (4 * (n1 + n2) - 9) if (n1 + n2) > 3 else 1.0
        d = d * J
    tcrit = t_ppf(0.975, df)
    ci = [m1 - m2 - tcrit * se, m1 - m2 + tcrit * se]
    return {"test": "welch_t", "statistic": t, "df": df, "p_value": p,
            "mean_diff": m1 - m2, "ci95_diff": ci, "cohens_d_hedges": d,
            "n1": n1, "n2": n2}


def anova_oneway(groups):
    groups = [g for g in groups if len(g) > 0]
    k = len(groups)
    if k < 2:
        return None
    allv = [x for g in groups for x in g]
    N = len(allv)
    gm = mean(allv)
    ssb = sum(len(g) * (mean(g) - gm) ** 2 for g in groups)
    ssw = sum(sum((x - mean(g)) ** 2 for x in g) for g in groups)
    dfb, dfw = k - 1, N - k
    if dfw <= 0 or ssw == 0:
        return None
    F = (ssb / dfb) / (ssw / dfw)
    p = f_tail_p(F, dfb, dfw)
    eta2 = ssb / (ssb + ssw)
    return {"test": "one_way_anova", "F": F, "df1": dfb, "df2": dfw, "p_value": p,
            "eta_squared": eta2, "omega_squared": (ssb - dfb * (ssw / dfw)) / (ssb + ssw + ssw / dfw) if (ssb + ssw + ssw / dfw) else None,
            "k_groups": k, "N": N}


def kruskal_wallis(groups):
    groups = [g for g in groups if len(g) > 0]
    k = len(groups)
    if k < 2:
        return None
    allv = [x for g in groups for x in g]
    ranks = _rank(allv)
    idx = 0
    rank_sums = []
    for g in groups:
        rank_sums.append(sum(ranks[idx:idx + len(g)]))
        idx += len(g)
    N = len(allv)
    H = 12.0 / (N * (N + 1)) * sum(rs ** 2 / len(g) for rs, g in zip(rank_sums, groups)) - 3 * (N + 1)
    # tie correction
    ties = _tie_sizes(allv)
    if ties:
        corr = 1 - sum(t ** 3 - t for t in ties) / (N ** 3 - N) if N > 1 else 1
        if corr > 0:
            H /= corr
    p = 1 - chi2_cdf(H, k - 1)
    eps2 = (H - k + 1) / (N - k) if N > k else None
    return {"test": "kruskal_wallis", "H": H, "df": k - 1, "p_value": p,
            "epsilon_squared": eps2, "k_groups": k, "N": N}


def mann_whitney_u(x1, x2):
    n1, n2 = len(x1), len(x2)
    if n1 < 1 or n2 < 1:
        return None
    allv = list(x1) + list(x2)
    ranks = _rank(allv)
    r1 = sum(ranks[:n1])
    U1 = r1 - n1 * (n1 + 1) / 2.0
    U = min(U1, n1 * n2 - U1)
    mu = n1 * n2 / 2.0
    ties = _tie_sizes(allv)
    tie_corr = sum(t ** 3 - t for t in ties) / ((n1 + n2) * (n1 + n2 - 1)) if ties else 0
    sigma2 = n1 * n2 / 12.0 * ((n1 + n2 + 1) - tie_corr)
    if sigma2 <= 0:
        return None
    z = (U1 - mu) / math.sqrt(sigma2)
    p = 2 * (1 - norm_cdf(abs(z)))
    rb = 1 - 2 * U / (n1 * n2)  # rank-biserial
    return {"test": "mann_whitney_u", "U": U, "z": z, "p_value": p,
            "rank_biserial": rb, "n1": n1, "n2": n2}


def _rank(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def _tie_sizes(xs):
    from collections import Counter
    return [c for c in Counter(xs).values() if c > 1]


def pearson(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    n = len(pairs)
    if n < 3:
        return None
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    mx, my = mean(xs), mean(ys)
    sxx = sum((a - mx) ** 2 for a in xs)
    syy = sum((b - my) ** 2 for b in ys)
    sxy = sum((a - mx) * (b - my) for a, b in pairs)
    if sxx == 0 or syy == 0:
        return None
    r = sxy / math.sqrt(sxx * syy)
    t = r * math.sqrt((n - 2) / (1 - r * r)) if abs(r) < 1 else float("inf")
    p = 2 * (1 - t_cdf(abs(t), n - 2)) if abs(r) < 1 else 0.0
    z = math.atanh(max(min(r, 0.999999), -0.999999))
    se = 1 / math.sqrt(n - 3) if n > 3 else None
    ci = [math.tanh(z - 1.96 * se), math.tanh(z + 1.96 * se)] if se else None
    return {"test": "pearson_r", "r": r, "n": n, "t": t, "p_value": p, "ci95_r_fisher_z": ci}


def spearman(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    if len(pairs) < 3:
        return None
    rx = _rank([p[0] for p in pairs])
    ry = _rank([p[1] for p in pairs])
    res = pearson(rx, ry)
    if res:
        res["test"] = "spearman_rho"
        res["rho"] = res.pop("r")
    return res


def ols(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    n = len(pairs)
    if n < 3:
        return None
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    mx, my = mean(xs), mean(ys)
    sxx = sum((a - mx) ** 2 for a in xs)
    if sxx == 0:
        return None
    sxy = sum((a - mx) * (b - my) for a, b in pairs)
    b1 = sxy / sxx
    b0 = my - b1 * mx
    resid = [b - (b0 + b1 * a) for a, b in pairs]
    sse = sum(r * r for r in resid)
    sst = sum((b - my) ** 2 for b in ys)
    r2 = 1 - sse / sst if sst else None
    df = n - 2
    mse = sse / df if df > 0 else None
    se_b1 = math.sqrt(mse / sxx) if mse is not None else None
    tcrit = t_ppf(0.975, df) if df > 0 else None
    ci = [b1 - tcrit * se_b1, b1 + tcrit * se_b1] if se_b1 and tcrit else None
    t = b1 / se_b1 if se_b1 else None
    p = 2 * (1 - t_cdf(abs(t), df)) if t is not None and df > 0 else None
    return {"test": "ols_slope", "slope": b1, "intercept": b0, "r_squared": r2,
            "slope_ci95": ci, "t": t, "df": df, "p_value": p, "n": n}


def holm(pvals):
    """Holm-Bonferroni adjusted p values, preserving order."""
    idx = sorted(range(len(pvals)), key=lambda i: pvals[i])
    m = len(pvals)
    adj = [None] * m
    running = 0.0
    for rank, i in enumerate(idx):
        val = min(1.0, (m - rank) * pvals[i])
        running = max(running, val)
        adj[i] = running
    return adj


def normality_screen(xs):
    """Cheap normality screen that works without scipy."""
    xs = [x for x in xs if x is not None]
    n = len(xs)
    out = {"n": n, "method": "skewness/kurtosis screen (no scipy)"}
    if n < 3:
        out["verdict"] = "insufficient_n"
        return out
    sk, ku = skewness(xs), kurtosis_excess(xs)
    out["skewness"] = sk
    out["kurtosis_excess"] = ku
    out["verdict"] = "approximately_normal" if (abs(sk) < 1.0 and abs(ku) < 2.0 and n >= 20) else "non_normal_or_small_sample"
    return out
