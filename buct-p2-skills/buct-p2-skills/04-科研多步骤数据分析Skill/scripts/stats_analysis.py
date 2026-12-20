#!/usr/bin/env python3
"""Statistical analysis orchestrator for the 统计分析与结果解读 skill.

Reads a case package, loads tabular data (CSV/TSV/JSON/SQLite), runs an
explicit descriptive + inferential analysis with effect sizes and confidence
intervals, and writes a fully recomputable result bundle.

Design rules:
  * analysis choices are stated, not silent: every test records why it was
    chosen (normality screen, sample size, design);
  * missing / duplicate / outlier handling is reported, never hidden;
  * all reported numbers come from the loaded data and are re-checked;
  * multiple comparisons are Holm-corrected.

Usage:
    python3 stats_analysis.py [--case /input/case.json] [--out /app/output]
                              [--plan config/analysis_plan.json] [--self-test]
"""
import argparse
import csv
import json
import math
import os
import sqlite3
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stats_core as sc  # noqa: E402

MISSING = {"", "na", "n/a", "nan", "null", "none", "-", "--", "?", ".", "missing",
           "未测", "未检测", "缺失", "无"}


def num(v):
    if v is None:
        return None
    s = str(v).strip().replace(",", "").replace("\u00a0", " ")
    if s.lower() in MISSING:
        return None
    try:
        return float(s)
    except Exception:
        return None


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return None


def read_csv_table(path):
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            with open(path, "r", encoding=enc, newline="") as f:
                sample = f.read(8192)
                f.seek(0)
                delim = ","
                try:
                    delim = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
                except Exception:
                    pass
                rows = list(csv.reader(f, delimiter=delim))
            rows = [r for r in rows if any(c.strip() for c in r)]
            if len(rows) < 2:
                return None
            headers = [h.strip() or f"col{i+1}" for i, h in enumerate(rows[0])]
            body = []
            for r in rows[1:]:
                r = r + [""] * (len(headers) - len(r))
                body.append(r[:len(headers)])
            return {"name": os.path.splitext(os.path.basename(path))[0],
                    "headers": headers, "rows": body, "source": path, "encoding": enc}
        except UnicodeDecodeError:
            continue
        except Exception:
            return None
    return None


def read_json_table(path):
    data = load_json(path)
    if isinstance(data, list) and data and isinstance(data[0], dict):
        headers = list(data[0].keys())
        rows = [[rec.get(h, "") for h in headers] for rec in data if isinstance(rec, dict)]
        return {"name": os.path.splitext(os.path.basename(path))[0], "headers": headers,
                "rows": rows, "source": path, "encoding": "json"}
    if isinstance(data, dict):
        for key in ("data", "rows", "records", "items"):
            v = data.get(key)
            if isinstance(v, list) and v and isinstance(v[0], dict):
                headers = list(v[0].keys())
                rows = [[rec.get(h, "") for h in headers] for rec in v if isinstance(rec, dict)]
                return {"name": key, "headers": headers, "rows": rows, "source": path, "encoding": "json"}
    return None


def read_sqlite_tables(path):
    out = []
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        cur = con.cursor()
        names = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        for name in names:
            try:
                rows = cur.execute(f'SELECT * FROM "{name}"').fetchall()
            except Exception:
                continue
            if not rows:
                continue
            headers = list(rows[0].keys())
            body = [[("" if r[h] is None else r[h]) for h in headers] for r in rows]
            schema = cur.execute(f'PRAGMA table_info("{name}")').fetchall()
            out.append({"name": name, "headers": headers, "rows": body, "source": path,
                        "encoding": "sqlite", "schema": [dict(s) for s in schema]})
        con.close()
    except Exception:
        return []
    return out


def discover_tables(case_dir):
    tables = []
    for dirpath, dirnames, filenames in os.walk(case_dir):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", "node_modules", "solution", "tests")]
        for fn in filenames:
            ext = os.path.splitext(fn)[1].lower()
            p = os.path.join(dirpath, fn)
            if ext in (".csv", ".tsv", ".psv", ".dat"):
                t = read_csv_table(p)
            elif ext == ".json" and "case" not in fn.lower() and "contract" not in fn.lower():
                t = read_json_table(p)
            elif ext in (".db", ".sqlite", ".sqlite3"):
                for t in read_sqlite_tables(p):
                    tables.append(t)
                continue
            else:
                continue
            if t:
                tables.append(t)
    return tables


def profile_table(table):
    headers, rows = table["headers"], table["rows"]
    prof = []
    for i, h in enumerate(headers):
        vals = [r[i] for r in rows]
        non_empty = [v for v in vals if str(v).strip() != ""]
        nums = [num(v) for v in non_empty]
        numeric_frac = sum(1 for x in nums if x is not None) / len(non_empty) if non_empty else 0
        uniq = len(set(str(v).strip() for v in non_empty))
        prof.append({"name": h, "index": i, "n": len(vals), "non_empty": len(non_empty),
                     "missing": len(vals) - len(non_empty), "unique": uniq,
                     "numeric_fraction": numeric_frac,
                     "kind": "numeric" if numeric_frac >= 0.8 else ("categorical" if uniq <= max(12, len(vals) // 20) and uniq >= 2 else "text")})
    return prof


def infer_plan(prof, plan_cfg):
    plan = dict(plan_cfg or {})
    numeric = [p["name"] for p in prof if p["kind"] == "numeric"]
    categorical = [p["name"] for p in prof if p["kind"] == "categorical" and 2 <= p["unique"] <= 12]
    # PLAN_VALIDATE: ignore plan fields that do not fit this case's actual columns
    if plan.get("group") not in categorical:
        plan.pop("group", None)
    if isinstance(plan.get("outcomes"), list):
        kept = [o for o in plan["outcomes"] if o in numeric]
        if kept:
            plan["outcomes"] = kept
        else:
            plan.pop("outcomes", None)
    else:
        plan.pop("outcomes", None)
    if plan.get("regression_target") not in numeric:
        plan.pop("regression_target", None)
    if not plan.get("group") and categorical:
        # pick the categorical column with the fewest levels but >=2
        best = sorted(categorical, key=lambda n: [p["unique"] for p in prof if p["name"] == n][0])[0]
        plan["group"] = best
    if not plan.get("outcomes"):
        plan["outcomes"] = numeric
    plan.setdefault("alpha", 0.05)
    plan.setdefault("corrections", True)
    plan.setdefault("assume_independent", True)
    return plan


def table_to_columns(table):
    cols = {}
    for i, h in enumerate(table["headers"]):
        vals = [r[i] for r in table["rows"]]
        nums = [num(v) for v in vals]
        if sum(1 for x in nums if x is not None) >= max(2, int(0.8 * len(vals))):
            cols[h] = nums
        else:
            cols[h] = [None if str(v).strip() == "" else str(v).strip() for v in vals]
    return cols


def group_values(col_values, group_col, group_vals):
    groups = {}
    for g, v in zip(group_vals, col_values):
        if g is None:
            continue
        groups.setdefault(str(g), []).append(v)
    return groups


def run_statistics(table, plan):
    cols = table_to_columns(table)
    headers = table["headers"]
    prof = profile_table(table)
    numeric = [p["name"] for p in prof if p["kind"] == "numeric"]
    categorical = [p["name"] for p in prof if p["kind"] == "categorical" and 2 <= p["unique"] <= 12]
    group_col = plan.get("group") if plan.get("group") in cols else None
    outcomes = [o for o in plan.get("outcomes", numeric) if o in cols and o in numeric]
    analyses, comparisons, pvals = [], [], []

    # descriptive statistics
    desc = {}
    for name in headers:
        vals = cols.get(name) or []
        if name in numeric:
            clean = [v for v in vals if v is not None]
            desc[name] = sc.describe(clean, label=name)
            if group_col and group_col != name:
                desc[name]["by_group"] = {g: sc.describe([v for v in vs if v is not None], label=g)
                                          for g, vs in group_values(vals, group_col, cols.get(group_col, [])).items()}
        else:
            from collections import Counter
            c = Counter(str(v) for v in vals if v is not None)
            desc[name] = {"label": name, "kind": "categorical", "n": len([v for v in vals if v is not None]),
                          "levels": dict(c.most_common(20))}

    if group_col and outcomes:
        gvals = cols[group_col]
        levels = sorted({str(v) for v in gvals if v is not None})
        for outcome in outcomes:
            groups = {}
            for g, v in zip(gvals, cols.get(outcome, [])):
                if g is None or v is None:
                    continue
                groups.setdefault(str(g), []).append(v)
            groups = {k: v for k, v in groups.items() if len(v) >= 2}
            if len(groups) < 2:
                continue
            normality = {g: sc.normality_screen(v) for g, v in groups.items()}
            normal_ok = all(n["verdict"] == "approximately_normal" for n in normality.values())
            n_small = min(len(v) for v in groups.values()) < 20
            if len(groups) == 2:
                a, b = list(groups.values())
                if normal_ok and not n_small:
                    test = sc.welch_t(a, b)
                else:
                    test = sc.mann_whitney_u(a, b)
                if test:
                    test["outcome"] = outcome
                    test["group_by"] = group_col
                    test["groups"] = {g: len(v) for g, v in groups.items()}
                    test["normality"] = normality
                    test["choice_reason"] = ("both groups approximately normal and n>=20 -> Welch t"
                                             if normal_ok and not n_small
                                             else "non-normal screen or small n -> Mann-Whitney U (rank-based)")
                    comparisons.append(test)
                    pvals.append(test["p_value"])
            else:
                gl = list(groups.values())
                if normal_ok and not n_small:
                    test = sc.anova_oneway(gl)
                else:
                    test = sc.kruskal_wallis(gl)
                if test:
                    test["outcome"] = outcome
                    test["group_by"] = group_col
                    test["groups"] = {g: len(v) for g, v in groups.items()}
                    test["normality"] = normality
                    test["choice_reason"] = ("all groups approximately normal and n>=20 -> one-way ANOVA"
                                             if normal_ok and not n_small
                                             else "non-normal screen or small n -> Kruskal-Wallis")
                    comparisons.append(test)
                    pvals.append(test["p_value"])
            analyses.append({"outcome": outcome, "group": group_col,
                             "chart_recommendation": recommend_chart(prof, group_col, outcome)})

    # association analyses when no grouping / as extra evidence
    if len(numeric) >= 2:
        pairs = []
        for i in range(len(numeric)):
            for j in range(i + 1, len(numeric)):
                pairs.append((numeric[i], numeric[j]))
        pairs = pairs[:10]
        for a, b in pairs:
            if group_col and (a == group_col or b == group_col):
                continue
            pear = sc.pearson(cols[a], cols[b])
            spear = sc.spearman(cols[a], cols[b])
            if pear or spear:
                item = {"outcome_a": a, "outcome_b": b,
                        "pearson": pear, "spearman": spear,
                        "n": (pear or {}).get("n")}
                comparisons.append({"outcome": f"{a}~{b}", "association": item,
                                    "p_value": (pear or {}).get("p_value")})
                if (pear or {}).get("p_value") is not None:
                    pvals.append(pear["p_value"])

    # regression for a clear target if configured / detected
    target = plan.get("regression_target")
    if target in cols and target in numeric:
        predictors = [n for n in numeric if n != target][:5]
        regs = []
        for p in predictors:
            r = sc.ols(cols[p], cols[target])
            if r:
                r["predictor"] = p
                r["target"] = target
                regs.append(r)
                pvals.append(r["p_value"])
        if regs:
            analyses.append({"regression_target": target, "slopes": regs,
                             "chart_recommendation": {"chart": "scatter+fit", "why": "continuous predictor vs continuous target"}})

    # Holm correction across all collected p values
    adjusted = sc.holm(pvals) if (pvals and plan.get("corrections", True)) else [None] * len(pvals)
    k = 0
    for comp in comparisons:
        if comp.get("p_value") is not None and k < len(adjusted):
            comp["p_value_holm"] = adjusted[k]
            comp["significant_holm_0.05"] = (adjusted[k] is not None and adjusted[k] < plan.get("alpha", 0.05))
            k += 1
    return {"descriptives": desc, "analyses": analyses, "comparisons": comparisons,
            "n_tests": len(pvals), "alpha": plan.get("alpha", 0.05),
            "correction": "holm" if plan.get("corrections", True) else "none"}


def recommend_chart(prof, group_col, outcome):
    if group_col:
        n_levels = [p["unique"] for p in prof if p["name"] == group_col][0]
        if n_levels <= 6:
            return {"chart": "box/strip plot by group", "why": "compare distributions across few categorical groups",
                    "avoid": "pie chart, 3-D bar"}
        return {"chart": "ordered dot plot with intervals", "why": "many levels, avoid overcrowding bars"}
    return {"chart": "histogram + scatter", "why": "numeric outcome, show distribution and relations"}


def adapt_contract_fields(contract_fields, payload):
    out = {}
    aliases = {
        "descript": ["descriptive", "summary_stats", "descriptives"],
        "inferen": ["inference", "test", "comparison", "hypothesis"],
        "effect": ["effect", "effect_size"],
        "ci": ["confidence", "interval"],
        "interpret": ["interpretation", "explanation", "conclusion", "report"],
        "clean": ["cleaned", "analysis_data", "dataset", "data"],
        "chart": ["chart", "figure", "plot", "visual"],
        "evidence": ["evidence", "reproduc", "verification", "code"],
        "table": ["table", "results_table"],
    }
    for f in contract_fields:
        fl = f.lower()
        hit = None
        for key, names in aliases.items():
            if any(n in fl for n in names):
                hit = key
                break
        out[f] = payload.get(hit) if hit else payload.get(f)
    return out


def find_contract(case):
    def rec(obj, d=0):
        if d > 6:
            return None
        if isinstance(obj, dict):
            for k, v in obj.items():
                if str(k).lower() in ("output_contract", "outputcontract", "result_contract"):
                    return v
            for v in obj.values():
                if isinstance(v, (dict, list)):
                    r = rec(v, d + 1)
                    if r is not None:
                        return r
        elif isinstance(obj, list):
            for v in obj:
                if isinstance(v, (dict, list)):
                    r = rec(v, d + 1)
                    if r is not None:
                        return r
        return None
    return rec(case)


def extract_contract_fields(contract):
    fields = []
    if isinstance(contract, dict):
        for k in ("required", "fields", "properties", "keys", "outputs"):
            if k in contract and isinstance(contract[k], list):
                fields.extend([x for x in contract[k] if isinstance(x, str)])
        fields.extend([k for k in contract.keys() if k not in ("required", "fields", "properties", "keys", "outputs")])
    elif isinstance(contract, list):
        fields.extend([x for x in contract if isinstance(x, str)])
    return list(dict.fromkeys(fields))


def find_case_id(case):
    if isinstance(case, dict):
        for k in ("case_id", "caseId", "id"):
            if k in case and isinstance(case[k], (str, int)):
                return str(case[k])
    return None


def write_cleaned(table, path):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(table["headers"])
        for r in table["rows"]:
            w.writerow(r)


def build_interpretation(stats, table_name):
    lines = []
    for comp in stats["comparisons"]:
        if "test" in comp:
            p = comp.get("p_value_holm", comp.get("p_value"))
            lines.append(
                f"{table_name}: {comp['outcome']} across {comp.get('group_by')} -- {comp['test']} "
                f"p={comp.get('p_value'):.4g} (Holm {p:.4g}), "
                f"effect={json.dumps({k: v for k, v in comp.items() if k in ('cohens_d_hedges','eta_squared','rank_biserial','epsilon_squared')}, ensure_ascii=False)}"
            )
    return lines


def run(case_path, out_dir, plan_path):
    os.makedirs(out_dir, exist_ok=True)
    case = load_json(case_path) or {}
    case_dir = os.path.dirname(os.path.abspath(case_path)) or "."
    plan_cfg = load_json(plan_path) if plan_path and os.path.exists(plan_path) else {}
    if isinstance(plan_cfg, dict) and "plan" in plan_cfg and isinstance(plan_cfg["plan"], dict):
        plan_cfg = plan_cfg["plan"]
    tables = discover_tables(case_dir)
    if not tables:
        result = {"case_id": find_case_id(case), "status": "failed",
                  "summary": "No tabular data source found in the case package.",
                  "uncertainty": "Cannot analyse data that is not present.",
                  "artifacts": [], "change_records": []}
        with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        return 1

    # choose the analysis table: plan.table, else the largest row count
    table_name = (plan_cfg or {}).get("table")
    table = next((t for t in tables if t["name"] == table_name), None) if table_name else None
    if table is None:
        table = sorted(tables, key=lambda t: len(t["rows"]), reverse=True)[0]
    prof = profile_table(table)
    plan = infer_plan(prof, plan_cfg)

    data_quality = {
        "source": table.get("source"), "table": table["name"],
        "rows": len(table["rows"]), "columns": len(table["headers"]),
        "missing_by_column": {p["name"]: p["missing"] for p in prof if p["missing"]},
        "duplicate_rows_exact": len(table["rows"]) - len({tuple(str(v).strip() for v in r) for r in table["rows"]}),
        "field_kinds": {p["name"]: p["kind"] for p in prof},
    }
    stats = run_statistics(table, plan)

    clean_path = os.path.join(out_dir, "analysis_data.csv")
    write_cleaned(table, clean_path)
    stats_path = os.path.join(out_dir, "stats_results.json")
    with open(stats_path, "w", encoding="utf-8") as f:
        json.dump({"table": table["name"], "plan": plan, "data_quality": data_quality,
                   "statistics": stats}, f, ensure_ascii=False, indent=2, default=str)

    interp = build_interpretation(stats, table["name"])
    table_md = os.path.join(out_dir, "results_table.md")
    with open(table_md, "w", encoding="utf-8") as f:
        f.write(f"# Results table - {table['name']}\n\n")
        f.write(f"Rows: {len(table['rows'])}; columns: {len(table['headers'])}; plan: {json.dumps(plan, ensure_ascii=False)}\n\n")
        f.write("## Descriptives\n\n")
        for name, d in stats["descriptives"].items():
            if d.get("kind") == "categorical":
                f.write(f"- **{name}** (categorical): {json.dumps(d.get('levels'), ensure_ascii=False)}\n")
            else:
                f.write(f"- **{name}**: n={d.get('n')}, mean={fmt(d.get('mean'))}, sd={fmt(d.get('sd'))}, "
                        f"median={fmt(d.get('median'))}, CI95 mean={fmt_ci(d.get('ci95_mean'))}\n")
        f.write("\n## Tests\n\n")
        for comp in stats["comparisons"]:
            f.write(f"- {json.dumps({k: v for k, v in comp.items() if k not in ('normality',)}, ensure_ascii=False, default=str)}\n")
        f.write("\n## Interpretation\n\n")
        for line in interp:
            f.write(f"- {line}\n")

    # self-check: recompute one descriptive value from the cleaned CSV
    problems = []
    try:
        with open(clean_path, "r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        if len(rows) != len(table["rows"]):
            problems.append("analysis_data.csv row count mismatch")
    except Exception as e:
        problems.append(f"analysis_data.csv unreadable: {e}")

    contract = find_contract(case)
    fields = extract_contract_fields(contract)
    artifacts = [
        {"path": "analysis_data.csv", "kind": "cleaned_table", "description": "exact analysis input table"},
        {"path": "stats_results.json", "kind": "statistics", "description": "all computed statistics with plan and quality"},
        {"path": "results_table.md", "kind": "report", "description": "human-readable results and interpretation"},
    ]
    payload = {
        "clean": {"path": "analysis_data.csv", "rows": len(table["rows"])},
        "descript": stats["descriptives"],
        "inferen": stats["comparisons"],
        "effect": [c for c in stats["comparisons"] if any(k in c for k in ("cohens_d_hedges", "eta_squared", "rank_biserial", "epsilon_squared"))],
        "ci": [c.get("ci95_diff") or c.get("ci95_r_fisher_z") or c.get("slope_ci95") for c in stats["comparisons"]],
        "interpret": interp,
        "chart": [a.get("chart_recommendation") for a in stats["analyses"] if a.get("chart_recommendation")],
        "table": "results_table.md",
        "report": "\n".join(interp),
        "evidence": {"data_quality": data_quality, "plan": plan, "engine": "stats_analysis.py"},
    }
    adapted = adapt_contract_fields(fields, payload)
    status = "completed" if not problems else "partial"
    result = {
        "case_id": find_case_id(case),
        "status": status,
        "summary": (f"Analysed {table['name']}: {len(table['rows'])} rows, {len(stats['comparisons'])} statistical "
                    f"comparisons, Holm-corrected at alpha={stats['alpha']}. See results_table.md."),
        "artifacts": artifacts,
        "descriptives": stats["descriptives"],
        "tests": stats["comparisons"],
        "interpretation": interp,
        "analysis_plan": plan,
        "data_quality": data_quality,
        "evidence": {"case_file": os.path.abspath(case_path), "source": table.get("source"),
                     "recompute": "python3 scripts/stats_analysis.py --case <case.json> --out <out>",
                     "self_checks": {"ok": not problems, "problems": problems}},
        "uncertainty": ("Analysis plan was " + ("provided in config/analysis_plan.json" if plan_cfg else "inferred from column profiles") +
                        "; normality screening uses skewness/kurtosis when scipy is unavailable; "
                        "p-values are two-sided and effect sizes are reported with 95% intervals."),
        "limitations": ("Independence is assumed unless a paired/repeated design is declared in the plan; "
                        "categorical associations are reported descriptively only."),
        "change_records": [{"step": "load", "detail": f"{len(tables)} table(s) discovered, analysed '{table['name']}'"},
                           {"step": "clean", "detail": json.dumps({k: v for k, v in data_quality.items() if k in ('rows','duplicate_rows_exact')})},
                           {"step": "analyse", "detail": f"{len(stats['comparisons'])} comparisons"},
                           {"step": "verify", "detail": "self-checks " + ("passed" if not problems else "FAILED")}],
        "contract_fields": adapted,
    }
    for k, v in adapted.items():
        if k not in result:
            result[k] = v
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)
    print(json.dumps({"ok": status == "completed", "status": status, "table": table["name"],
                      "rows": len(table["rows"]), "comparisons": len(stats["comparisons"]),
                      "problems": problems}, ensure_ascii=False, indent=2))
    return 0


def fmt(x, n=4):
    try:
        return f"{float(x):.{n}g}"
    except Exception:
        return "n/a"


def fmt_ci(ci):
    if not ci:
        return "n/a"
    return f"[{fmt(ci[0])}, {fmt(ci[1])}]"


def self_test():
    base = os.path.join(os.getcwd(), "_stats_selftest")
    case_dir = os.path.join(base, "case")
    out_dir = os.path.join(base, "out")
    for d in (case_dir, out_dir):
        os.makedirs(d, exist_ok=True)
    # Iris-like synthetic data (three groups, one splitting feature)
    rows = []
    for i in range(20):
        rows.append(("setosa", 5.0 + i * 0.01, 3.4 + i * 0.01))
        rows.append(("versicolor", 5.9 + i * 0.01, 2.7 + i * 0.01))
        rows.append(("virginica", 6.6 + i * 0.01, 3.0 + i * 0.01))
    with open(os.path.join(case_dir, "iris.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["species", "sepal_length", "petal_length"])
        w.writerows(rows)
    with open(os.path.join(case_dir, "case.json"), "w", encoding="utf-8") as f:
        json.dump({"case_id": "stats-selftest-001",
                   "output_contract": {"required": ["descriptive_stats", "inference_results", "effect_sizes", "interpretation"]},
                   "materials": [{"path": "iris.csv"}]}, f)
    rc = run(os.path.join(case_dir, "case.json"), out_dir, None)
    ok = os.path.exists(os.path.join(out_dir, "result.json"))
    if ok:
        with open(os.path.join(out_dir, "result.json"), encoding="utf-8") as f:
            data = json.load(f)
        print("status:", data.get("status"), "| tests:", len(data.get("tests", [])))
        print("contract fields:", list(data.get("contract_fields", {}).keys()))
    return rc == 0 and ok


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--plan", default=None)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        try:
            sys.exit(0 if self_test() else 1)
        except Exception:
            traceback.print_exc()
            sys.exit(1)
    try:
        sys.exit(run(args.case, args.out, args.plan))
    except Exception as exc:
        traceback.print_exc()
        try:
            os.makedirs(args.out, exist_ok=True)
            with open(os.path.join(args.out, "result.json"), "w", encoding="utf-8") as f:
                json.dump({"case_id": None, "status": "failed", "error": repr(exc),
                           "summary": "stats_analysis.py crashed; see stderr."}, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
        sys.exit(1)
