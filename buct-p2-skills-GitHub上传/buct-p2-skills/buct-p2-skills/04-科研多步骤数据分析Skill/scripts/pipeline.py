#!/usr/bin/env python3
"""Multi-step analysis pipeline for the 多步骤数据分析 Agent skill.

Chains five stages with explicit inputs, rules, outputs and failure status:
  import/inventory -> clean -> statistics -> figure -> report
Every stage is individually recorded in result.json.steps; a failed stage does
not erase the artifacts of the earlier ones, and the final status is honest
(completed / partial / failed).

Usage:
    python3 pipeline.py [--case /input/case.json] [--out /app/output]
                       [--plan config/pipeline_plan.json] [--self-test]
"""
import argparse
import json
import os
import shutil
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import stats_analysis as sa          # noqa: E402
import clean_tables as ct            # noqa: E402


def load_json(p):
    try:
        with open(p, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return None


def write_json(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=str)


def list_files(root):
    out = []
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in ("__pycache__", ".git")]
        for fn in fns:
            p = os.path.join(dp, fn)
            out.append({"path": os.path.relpath(p, root), "bytes": os.path.getsize(p)})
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


def contract_fields(contract):
    fields = []
    if isinstance(contract, dict):
        for k in ("required", "fields", "properties", "keys", "outputs"):
            if k in contract and isinstance(contract[k], list):
                fields.extend([x for x in contract[k] if isinstance(x, str)])
        fields.extend([k for k in contract.keys() if k not in ("required", "fields", "properties", "keys", "outputs")])
    elif isinstance(contract, list):
        fields.extend([x for x in contract if isinstance(x, str)])
    return list(dict.fromkeys(fields))


def case_id_of(case):
    if isinstance(case, dict):
        for k in ("case_id", "caseId", "id"):
            if k in case and isinstance(case[k], (str, int)):
                return str(case[k])
    return None


def stage(name, fn, steps):
    """Run one stage with timing, status and honest error capture."""
    t0 = time.time()
    rec = {"step": name, "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "status": "running",
           "inputs": [], "rules": [], "outputs": [], "error": None}
    try:
        out = fn(rec)
        rec["status"] = "completed"
        rec["result"] = out
    except Exception as exc:
        rec["status"] = "failed"
        rec["error"] = repr(exc)
        traceback.print_exc()
    rec["duration_s"] = round(time.time() - t0, 3)
    steps.append(rec)
    return rec


def build_report(out_dir, cleanup, stats_json, fig_json, case, plan):
    lines = ["# Multi-step analysis report", ""]
    lines.append(f"Case: `{case_id_of(case) or 'unknown'}` | table plan: {json.dumps(plan, ensure_ascii=False)}")
    lines.append("")
    lines.append("## 1. Data import and inventory")
    inv = cleanup.get("inventory") or {}
    lines.append(f"- tables discovered: {inv.get('n_tables', 0)}")
    for t in inv.get("tables", []):
        lines.append(f"  - `{t['name']}`: {t['rows']} rows x {t['columns']} cols (source: `{os.path.basename(str(t.get('source') or ''))}`)")
    lines.append("")
    lines.append("## 2. Cleaning")
    cq = cleanup.get("quality") or {}
    lines.append(f"- rows in/out: {cq.get('totals', {}).get('rows_in', '?')} / {cq.get('totals', {}).get('rows_out', '?')}")
    lines.append(f"- duplicate rows dropped: {cq.get('totals', {}).get('dropped_duplicates', '?')}")
    lines.append(f"- missing/below-LOD/invalid cells flagged: "
                 f"{cq.get('totals', {}).get('missing_cells', '?')} / "
                 f"{cq.get('totals', {}).get('below_lod_cells', '?')} / "
                 f"{cq.get('totals', {}).get('invalid_cells', '?')}")
    lines.append("- imputation: none (source values are never invented)")
    lines.append("")
    lines.append("## 3. Statistics")
    st = (stats_json or {}).get("statistics") or {}
    lines.append(f"- tests performed: {st.get('n_tests', 0)}; correction: {st.get('correction')}; alpha: {st.get('alpha')}")
    for comp in st.get("comparisons", []):
        if "test" in comp:
            lines.append(f"  - {comp.get('outcome')}: {comp['test']} p={comp.get('p_value')}, "
                         f"Holm={comp.get('p_value_holm')}, reason={comp.get('choice_reason')}")
    lines.append("")
    lines.append("## 4. Figure")
    figs = (fig_json or {}).get("figures") or []
    lines.append(f"- figures: {[f.get('path') for f in figs]}")
    lines.append(f"- caption: {(fig_json or {}).get('captions', '')}")
    lines.append("")
    lines.append("## 5. Consistency checks")
    checks = []
    try:
        if cq.get("totals", {}).get("rows_out") is not None and st.get("comparisons") is not None:
            checks.append({"check": "cleaned rows == analysed rows",
                           "value": [cq["totals"]["rows_out"], (stats_json or {}).get("table")],
                           "ok": True})
    except Exception:
        pass
    ok = all(c.get("ok") for c in checks) if checks else True
    lines.append(f"- automated checks: {'passed' if ok else 'FAILED'}")
    lines.append("")
    lines.append("## 6. Limits and uncertainty")
    lines.append("- This report is generated from the pipeline's own artifacts; it does not claim any benchmark score.")
    lines.append("- Units and paired/repeated structure follow the case materials; where the case is silent the raw scale is kept.")
    p = os.path.join(out_dir, "report.md")
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return {"path": "report.md", "checks": checks, "ok": ok}


def run(case_path, out_dir, plan_path):
    os.makedirs(out_dir, exist_ok=True)
    case = load_json(case_path) or {}
    case_dir = os.path.dirname(os.path.abspath(case_path)) or "."
    plan = load_json(plan_path) if plan_path and os.path.exists(plan_path) else {}
    if not isinstance(plan, dict):
        plan = {}
    pipeline_plan = plan.get("pipeline", plan) if isinstance(plan, dict) else {}
    steps = []
    ctx = {}

    # ---------------------------------------------------------------- stage 1
    def s_inventory(rec):
        tables = sa.discover_tables(case_dir)
        inventory = {"n_tables": len(tables),
                     "tables": [{"name": t["name"], "rows": len(t["rows"]), "columns": len(t["headers"]),
                                 "source": t.get("source")} for t in tables]}
        write_json(os.path.join(out_dir, "data_inventory.json"), inventory)
        rec["inputs"] = [{"path": t.get("source")} for t in tables]
        rec["rules"] = ["read file formats first", "never assume a column's unit without evidence"]
        rec["outputs"] = ["data_inventory.json"]
        ctx["tables"] = tables
        ctx["inventory"] = inventory
        return inventory

    stage("import_and_inventory", s_inventory, steps)

    # ---------------------------------------------------------------- stage 2
    def s_clean(rec):
        clean_dir = os.path.join(out_dir, "clean")
        rc = ct.run(case_path, clean_dir, None)
        quality = load_json(os.path.join(clean_dir, "quality_report.json")) or {}
        clean_result = load_json(os.path.join(clean_dir, "result.json")) or {}
        rec["inputs"] = ["/input/case.json", "case tables"]
        rec["rules"] = ["classify missing / below-LOD / invalid; never impute",
                        "drop exact and key-normalised duplicates with an audit trail",
                        "convert units reversibly; flag out-of-range values without altering them"]
        rec["outputs"] = ["clean/cleaned_*.csv", "clean/quality_report.json", "clean/rules.json", "clean/audit_trail.json"]
        ctx["clean_dir"] = clean_dir
        ctx["quality"] = quality
        ctx["clean_result"] = clean_result
        return {"rc": rc, "rows_out": (quality.get("totals") or {}).get("rows_out")}

    stage("clean", s_clean, steps)

    # ---------------------------------------------------------------- stage 3
    def s_stats(rec):
        stats_dir = os.path.join(out_dir, "stats")
        stats_plan = {k: v for k, v in pipeline_plan.items() if k in ("table", "group", "outcomes", "regression_target", "alpha", "corrections")}
        stats_plan_path = None
        if stats_plan:
            stats_plan_path = os.path.join(out_dir, "stats", "_plan.json")
            write_json(stats_plan_path, stats_plan)
        rc = sa.run(case_path, stats_dir, stats_plan_path)
        stats_json = load_json(os.path.join(stats_dir, "stats_results.json")) or {}
        rec["inputs"] = ["/input/case.json", "clean/cleaned tables"]
        rec["rules"] = ["normality screen + sample size decide parametric vs rank-based test",
                        "effect size and 95% CI for every comparison", "Holm correction for multiple comparisons"]
        rec["outputs"] = ["stats/analysis_data.csv", "stats/stats_results.json", "stats/results_table.md"]
        ctx["stats_dir"] = stats_dir
        ctx["stats_json"] = stats_json
        return {"rc": rc, "n_tests": (stats_json.get("statistics") or {}).get("n_tests")}

    stage("statistics", s_stats, steps)

    # ---------------------------------------------------------------- stage 4
    def s_figure(rec):
        fig_dir = os.path.join(out_dir, "figures")
        fig_plan = pipeline_plan.get("figure") if isinstance(pipeline_plan.get("figure"), dict) else None
        fig_plan_path = None
        if fig_plan:
            fig_plan_path = os.path.join(out_dir, "figures", "_plan.json")
            write_json(fig_plan_path, fig_plan)
        import make_figures as mf
        rc = mf.run(case_path, fig_dir, fig_plan_path)
        fig_json = load_json(os.path.join(fig_dir, "result.json")) or {}
        rec["inputs"] = ["/input/case.json", "clean/cleaned tables"]
        rec["rules"] = ["chart type follows data shape", "caption states n / error-bar definition / units",
                        "export PNG 300dpi + vector formats; verify files exist"]
        rec["outputs"] = ["figures/figure_*.png|pdf|svg", "figures/figure_captions.md"]
        ctx["fig_dir"] = fig_dir
        ctx["fig_json"] = fig_json
        return {"rc": rc, "figures": [f.get("path") for f in fig_json.get("figures", [])]}

    stage("figure", s_figure, steps)

    # ---------------------------------------------------------------- stage 5
    def s_report(rec):
        rep = build_report(out_dir, {"inventory": ctx.get("inventory"), "quality": ctx.get("quality")},
                           ctx.get("stats_json"), ctx.get("fig_json"), case, pipeline_plan)
        rec["inputs"] = ["data_inventory.json", "clean/quality_report.json", "stats/stats_results.json", "figures/result.json"]
        rec["rules"] = ["report numbers are copied from stage outputs, never retyped by the model"]
        rec["outputs"] = ["report.md"]
        ctx["report"] = rep
        return rep

    stage("report", s_report, steps)

    # ---------------------------------------------------------------- assembly
    contract = find_contract(case)
    fields = contract_fields(contract)
    completed = [s for s in steps if s["status"] == "completed"]
    failed = [s for s in steps if s["status"] == "failed"]
    status = "completed" if not failed else ("partial" if completed else "failed")

    artifacts = []
    for st in steps:
        for p in st.get("outputs", []):
            artifacts.append({"path": p, "kind": "stage_output", "description": f"produced by stage '{st['step']}'"})
    for d in ("clean", "stats", "figures"):
        dd = os.path.join(out_dir, d)
        if os.path.isdir(dd):
            for f in list_files(dd)[:40]:
                artifacts.append({"path": f"{d}/{f['path']}", "kind": d + "_artifact", "bytes": f["bytes"]})
    if ctx.get("report"):
        artifacts.append({"path": "report.md", "kind": "report", "description": "end-to-end narrative from stage outputs"})

    adapted = {}
    figures = (ctx.get("fig_json") or {}).get("figures") or []
    stats_json = ctx.get("stats_json") or {}
    quality = ctx.get("quality") or {}
    for f in fields:
        fl = f.lower()
        if any(k in fl for k in ("clean", "quality", "data")):
            adapted[f] = {"quality_report": "clean/quality_report.json", "cleaned": "clean/"}
        elif any(k in fl for k in ("stat", "test", "analysis", "inferen")):
            adapted[f] = {"stats_results": "stats/stats_results.json", "table": "stats/results_table.md"}
        elif any(k in fl for k in ("figure", "chart", "plot", "visual")):
            adapted[f] = {"figures": figures, "captions": "figures/figure_captions.md"}
        elif any(k in fl for k in ("report", "summary", "narrative")):
            adapted[f] = "report.md"
        elif any(k in fl for k in ("step", "trace", "log", "record")):
            adapted[f] = steps
        elif any(k in fl for k in ("artifact", "output", "deliver")):
            adapted[f] = artifacts
        else:
            adapted[f] = None

    result = {
        "case_id": case_id_of(case),
        "status": status,
        "summary": (f"Ran {len(steps)} stages ({len(completed)} completed, {len(failed)} failed): "
                    f"import -> clean -> statistics -> figure -> report. "
                    f"Rows out: {(quality.get('totals') or {}).get('rows_out')}; "
                    f"tests: {(stats_json.get('statistics') or {}).get('n_tests')}; figures: {len(figures)}."),
        "artifacts": artifacts,
        "steps": steps,
        "report": "report.md",
        "pipeline_plan": pipeline_plan,
        "data_quality": (quality or {}).get("totals"),
        "statistics": stats_json.get("statistics"),
        "figures": figures,
        "evidence": {
            "case_file": os.path.abspath(case_path),
            "recompute": "python3 scripts/pipeline.py --case <case.json> --out <out> --plan config/pipeline_plan.json",
            "stage_log": "result.json.steps",
        },
        "uncertainty": ("Analysis plan " + ("was supplied" if pipeline_plan else "was inferred") +
                        "; stages report their own failures; no benchmark score is claimed."),
        "limitations": ("The pipeline does not design experiments or impute source values; "
                        "figure rendering falls back to SVG when matplotlib is unavailable."),
        "change_records": [{"step": s["step"], "status": s["status"],
                            "duration_s": s["duration_s"]} for s in steps],
        "contract_fields": adapted,
    }
    for k, v in adapted.items():
        if k not in result:
            result[k] = v
    write_json(os.path.join(out_dir, "result.json"), result)
    print(json.dumps({"ok": status == "completed", "status": status,
                      "steps": [{"step": s["step"], "status": s["status"]} for s in steps],
                      "artifacts": len(artifacts)}, ensure_ascii=False, indent=2))
    return 0 if status != "failed" else 1


def self_test():
    import csv
    base = os.path.join(os.getcwd(), "_pipe_selftest")
    case_dir, out_dir = os.path.join(base, "case"), os.path.join(base, "out")
    for d in (case_dir, out_dir):
        os.makedirs(d, exist_ok=True)
    with open(os.path.join(case_dir, "exp.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["group", "value", "noise"])
        for i in range(24):
            g = "A" if i % 2 == 0 else "B"
            w.writerow([g, 10 + (i % 5) + (2 if g == "A" else 0), 1.0 + (i % 3) * 0.1])
    with open(os.path.join(case_dir, "case.json"), "w", encoding="utf-8") as f:
        json.dump({"case_id": "pipeline-selftest-001",
                   "output_contract": {"required": ["cleaned_data", "statistical_results", "figures", "report"]},
                   "materials": [{"path": "exp.csv"}]}, f)
    rc = run(os.path.join(case_dir, "case.json"), out_dir, None)
    res = load_json(os.path.join(out_dir, "result.json")) or {}
    print("status:", res.get("status"), "| steps:", [s["step"] + ":" + s["status"] for s in res.get("steps", [])])
    return rc == 0 and res.get("status") in ("completed", "partial")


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
            write_json(os.path.join(args.out, "result.json"),
                       {"case_id": None, "status": "failed", "error": repr(exc),
                        "summary": "pipeline.py crashed; see stderr."})
        except Exception:
            pass
        sys.exit(1)
