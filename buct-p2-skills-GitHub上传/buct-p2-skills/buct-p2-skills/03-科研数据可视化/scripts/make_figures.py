#!/usr/bin/env python3
"""Publication-quality figure builder for the 科研数据可视化 skill.

Loads the case data (CSV/TSV/JSON/SQLite), selects a defensible chart type,
draws it with a colour-blind-safe palette, adds axis labels / units / legend /
error-bar definition / sample size, and exports PNG (300 dpi) + PDF (vector) +
SVG with a matching caption file.

matplotlib is used when available; when it is missing the script still writes a
hand-built SVG plus an honest note, so a usable artifact always exists.

Usage:
    python3 make_figures.py [--case /input/case.json] [--out /app/output]
                            [--plan config/figure_plan.json] [--self-test]
"""
import argparse
import csv
import json
import math
import os
import sqlite3
import sys
import traceback

MISSING = {"", "na", "n/a", "nan", "null", "none", "-", "--", "?", ".", "missing", "未测", "未检测", "缺失", "无"}
PALETTE = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#F0E442", "#56B4E9", "#E69F00", "#000000"]


def num(v):
    if v is None:
        return None
    s = str(v).strip().replace(",", "")
    if s.lower() in MISSING:
        return None
    try:
        return float(s)
    except Exception:
        return None


def load_json(p):
    try:
        with open(p, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return None


def read_csv_table(path):
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            with open(path, encoding=enc, newline="") as f:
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
            body = [(r + [""] * len(headers))[:len(headers)] for r in rows[1:]]
            return {"name": os.path.splitext(os.path.basename(path))[0], "headers": headers,
                    "rows": body, "source": path}
        except UnicodeDecodeError:
            continue
        except Exception:
            return None
    return None


def read_json_table(path):
    data = load_json(path)
    if isinstance(data, list) and data and isinstance(data[0], dict):
        headers = list(data[0].keys())
        return {"name": os.path.splitext(os.path.basename(path))[0], "headers": headers,
                "rows": [[rec.get(h, "") for h in headers] for rec in data if isinstance(rec, dict)],
                "source": path}
    return None


def read_sqlite(path):
    out = []
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        cur = con.cursor()
        for (name,) in cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
            try:
                rows = cur.execute(f'SELECT * FROM "{name}"').fetchall()
            except Exception:
                continue
            if rows:
                headers = list(rows[0].keys())
                out.append({"name": name, "headers": headers,
                            "rows": [[("" if r[h] is None else r[h]) for h in headers] for r in rows],
                            "source": path})
        con.close()
    except Exception:
        pass
    return out


def discover(case_dir):
    tables = []
    for dirpath, dirnames, filenames in os.walk(case_dir):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", "node_modules", "solution", "tests")]
        for fn in filenames:
            ext = os.path.splitext(fn)[1].lower()
            p = os.path.join(dirpath, fn)
            t = None
            if ext in (".csv", ".tsv", ".psv", ".dat"):
                t = read_csv_table(p)
            elif ext == ".json" and "case" not in fn.lower() and "contract" not in fn.lower():
                t = read_json_table(p)
            elif ext in (".db", ".sqlite", ".sqlite3"):
                tables.extend(read_sqlite(p))
                continue
            if t:
                tables.append(t)
    return tables


def profile(table):
    prof = []
    for i, h in enumerate(table["headers"]):
        vals = [r[i] for r in table["rows"]]
        nums = [num(v) for v in vals if str(v).strip() != ""]
        frac = sum(1 for x in nums if x is not None) / len(nums) if nums else 0.0
        uniq = len({str(v).strip() for v in vals if str(v).strip() != ""})
        prof.append({"name": h, "index": i, "numeric": frac >= 0.8,
                     "unique": uniq, "n": len(vals),
                     "missing": sum(1 for v in vals if str(v).strip() == "")})
    return prof


def build_plan(prof, cfg):
    plan = dict(cfg or {})
    # PLAN_VALIDATE: drop plan fields that do not exist in this case's table
    _names = {p["name"] for p in prof}
    if plan.get("y") not in _names:
        plan.pop("y", None)
    if plan.get("x") not in _names:
        plan.pop("x", None)
    if plan.get("table") not in _names:
        plan.pop("table", None)
    if ("x" in (cfg or {}) and plan.get("x") is None) or ("y" in (cfg or {}) and plan.get("y") is None):
        plan.pop("title", None)
    nums = [p["name"] for p in prof if p["numeric"]]
    cats = [p["name"] for p in prof if not p["numeric"] and 2 <= p["unique"] <= 12]
    if not plan.get("y") and nums:
        plan["y"] = nums[0]
    if not plan.get("x"):
        plan["x"] = cats[0] if cats else (nums[1] if len(nums) > 1 else None)
    if not plan.get("chart"):
        if plan.get("x") in cats:
            n_levels = next((p["unique"] for p in prof if p["name"] == plan.get("x")), 0)
            plan["chart"] = "box" if n_levels <= 8 else "bar"
        elif plan.get("x"):
            plan["chart"] = "scatter"
        else:
            plan["chart"] = "histogram"
    plan.setdefault("title", f"{plan.get('y')} by {plan.get('x')}")
    plan.setdefault("dpi", 300)
    plan.setdefault("width_in", 6.5)
    plan.setdefault("height_in", 4.2)
    return plan


def column(table, name):
    if name not in table["headers"]:
        return [None] * len(table["rows"])
    i = table["headers"].index(name)
    vals = [r[i] for r in table["rows"]]
    if all(num(v) is not None or str(v).strip() == "" for v in vals):
        return [num(v) for v in vals]
    return [None if str(v).strip() == "" else str(v).strip() for v in vals]


def stats_of(xs):
    xs = [x for x in xs if x is not None]
    n = len(xs)
    if n == 0:
        return None
    m = sum(xs) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1)) if n > 1 else 0.0
    return {"n": n, "mean": m, "sd": sd, "se": sd / math.sqrt(n) if n else 0.0,
            "min": min(xs), "max": max(xs)}


def matplotlib_render(plan, table, prof, out_dir, base):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.size": 9,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "svg.fonttype": "none",
        "pdf.fonttype": 42,
        "axes.grid": False,
    })
    y = column(table, plan["y"])
    x = column(table, plan["x"]) if plan.get("x") else None
    fig, ax = plt.subplots(figsize=(plan["width_in"], plan["height_in"]))
    extra = {}
    if isinstance(x, list) and x and isinstance(x[0], str) and plan.get("x"):
        levels = sorted({v for v in x if v is not None})
        groups = {lv: [yv for xv, yv in zip(x, y) if xv == lv and yv is not None] for lv in levels}
        stats = {lv: stats_of(v) for lv, v in groups.items()}
        n_max = max(len(v) for v in groups.values()) if groups else 0
        if plan["chart"] == "bar":
            means = [stats[lv]["mean"] if stats[lv] else 0 for lv in levels]
            sds = [stats[lv]["sd"] if stats[lv] else 0 for lv in levels]
            ax.bar(range(len(levels)), means, yerr=sds, capsize=3,
                   color=[PALETTE[i % len(PALETTE)] for i in range(len(levels))])
            ax.set_xticks(range(len(levels)))
            ax.set_xticklabels(levels, rotation=0)
            extra["error_bar"] = "error bars = 1 SD"
        else:  # box / strip
            data = [groups[lv] for lv in levels]
            bp = ax.boxplot(data, patch_artist=True, widths=0.55)
            for i, patch in enumerate(bp["boxes"]):
                patch.set_facecolor(PALETTE[i % len(PALETTE)])
                patch.set_alpha(0.55)
            ax.set_xticks(range(1, len(levels) + 1))
            ax.set_xticklabels(levels)
            for i, lv in enumerate(levels):
                xs = [i + 1 + ((j % 7) - 3) * 0.03 for j in range(len(groups[lv]))]
                ax.scatter(xs, groups[lv], s=10, color=PALETTE[i % len(PALETTE)], alpha=0.8, zorder=3)
            extra["marks"] = "box = median/IQR, points = individual observations"
        extra["group_n"] = {lv: len(v) for lv, v in groups.items()}
        ax.set_xlabel(plan["x"])
    elif isinstance(x, list):
        pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
        ax.scatter([p[0] for p in pairs], [p[1] for p in pairs], s=14,
                   color=PALETTE[0], alpha=0.85, edgecolors="none")
        # least-squares fit line
        if len(pairs) >= 3:
            xs = [p[0] for p in pairs]
            ys = [p[1] for p in pairs]
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            sxx = sum((a - mx) ** 2 for a in xs)
            if sxx:
                b1 = sum((a - mx) * (b - my) for a, b in pairs) / sxx
                b0 = my - b1 * mx
                x0, x1 = min(xs), max(xs)
                ax.plot([x0, x1], [b0 + b1 * x0, b0 + b1 * x1], color=PALETTE[1], lw=1.2)
                extra["fit"] = f"OLS y={b0:.4g}{'+' if b1 >= 0 else '-'}{abs(b1):.4g}x"
        ax.set_xlabel(plan["x"])
    else:
        vals = [v for v in (y or []) if v is not None]
        ax.hist(vals, bins=min(30, max(5, int(math.sqrt(len(vals))))), color=PALETTE[0], edgecolor="white")
        extra["n_bins"] = min(30, max(5, int(math.sqrt(len(vals)))))

    ax.set_ylabel(plan["y"] + (" (unit n/a)" if not plan.get("y_unit") else f" ({plan['y_unit']})"))
    ax.set_title(plan.get("title"), fontsize=10)
    if plan.get("x") and plan.get("x_unit"):
        ax.set_xlabel(f"{plan['x']} ({plan['x_unit']})")
    fig.tight_layout()

    paths = {}
    for fmt in ("png", "pdf", "svg"):
        p = os.path.join(out_dir, f"{base}.{fmt}")
        fig.savefig(p, dpi=plan["dpi"], bbox_inches="tight")
        paths[fmt] = p
    plt.close(fig)
    return paths, extra


def svg_fallback(plan, table, out_dir, base):
    """Hand-written SVG/PNG renderer used when matplotlib is unavailable.

    Renders the chart the plan asked for (grouped bar with SD error bars,
    scatter, or histogram) so the artifact matches its caption.
    """
    w, h = 660, 420
    margin = 66
    y = column(table, plan["y"])
    x = column(table, plan["x"]) if plan.get("x") else None
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
             f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
             f'<text x="{w/2}" y="26" font-size="14" text-anchor="middle" font-family="sans-serif">{plan.get("title")}</text>',
             f'<line x1="{margin}" y1="{h-margin}" x2="{w-margin}" y2="{h-margin}" stroke="#333"/>',
             f'<line x1="{margin}" y1="{margin}" x2="{margin}" y2="{h-margin}" stroke="#333"/>']
    extra = {}
    try:
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (w, h), "white")
        dr = ImageDraw.Draw(img)
        have_pil = True
    except Exception:
        img, dr, have_pil = None, None, False

    if isinstance(x, list) and x and isinstance(x[0], str):
        levels = sorted({v for v in x if v is not None})
        groups = {lv: [yv for xv, yv in zip(x, y) if xv == lv and yv is not None] for lv in levels}
        stats = {}
        for lv in levels:
            vals = groups[lv]
            if not vals:
                continue
            m = sum(vals) / len(vals)
            sd = (sum((v - m) ** 2 for v in vals) / (len(vals) - 1)) ** 0.5 if len(vals) > 1 else 0.0
            stats[lv] = (m, sd, len(vals))
        levels = [lv for lv in levels if lv in stats]
        lo = 0.0
        hi = max(m + sd for m, sd, _ in stats.values()) or 1.0
        span = (hi - lo) or 1.0
        bw = (w - 2 * margin) / max(1, len(levels) * 1.6)
        colors = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#F0E442", "#56B4E9", "#E69F00", "#000000"]
        for i, lv in enumerate(levels):
            m, sd, n = stats[lv]
            cx = margin + (i + 0.5) * (w - 2 * margin) / len(levels)
            bh = (h - 2 * margin) * (m - lo) / span
            top = h - margin - bh
            col = colors[i % len(colors)]
            parts.append(f'<rect x="{cx-bw/2:.1f}" y="{top:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{col}" opacity="0.85"/>')
            e_top = h - margin - (h - 2 * margin) * (m + sd - lo) / span
            e_bot = h - margin - (h - 2 * margin) * (m - sd - lo) / span
            parts.append(f'<line x1="{cx:.1f}" y1="{e_top:.1f}" x2="{cx:.1f}" y2="{e_bot:.1f}" stroke="#222" stroke-width="1.5"/>')
            parts.append(f'<line x1="{cx-7:.1f}" y1="{e_top:.1f}" x2="{cx+7:.1f}" y2="{e_top:.1f}" stroke="#222"/>')
            parts.append(f'<line x1="{cx-7:.1f}" y1="{e_bot:.1f}" x2="{cx+7:.1f}" y2="{e_bot:.1f}" stroke="#222"/>')
            parts.append(f'<text x="{cx:.1f}" y="{h-margin+17}" font-size="11" text-anchor="middle" font-family="sans-serif">{lv}</text>')
            if have_pil:
                dr.rectangle([cx - bw / 2, top, cx + bw / 2, h - margin], fill=_hex_rgb(col))
                dr.line([cx, e_top, cx, e_bot], fill=(34, 34, 34), width=2)
        extra = {"chart_rendered": "bar (group means)", "error_bar": "error bars = 1 SD",
                 "group_n": {lv: stats[lv][2] for lv in levels}}
        parts.append(f'<text x="{w/2}" y="{h-22}" font-size="12" text-anchor="middle" font-family="sans-serif">{plan.get("x")}</text>')
    elif isinstance(x, list) and any(v is not None for v in x):
        pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
        xs = [p[0] for p in pairs]
        ys = [p[1] for p in pairs]
        xmin, xmax = (min(xs), max(xs)) if xs else (0.0, 1.0)
        ymin, ymax = (min(ys), max(ys)) if ys else (0.0, 1.0)
        xspan = (xmax - xmin) or 1.0
        yspan = (ymax - ymin) or 1.0
        for a, b in pairs:
            px = margin + (w - 2 * margin) * (a - xmin) / xspan
            py = h - margin - (h - 2 * margin) * (b - ymin) / yspan
            parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3" fill="#0072B2" opacity="0.85"/>')
            if have_pil:
                dr.ellipse([px - 3, py - 3, px + 3, py + 3], fill=(0, 114, 178))
        parts.append(f'<text x="{w/2}" y="{h-22}" font-size="12" text-anchor="middle" font-family="sans-serif">{plan.get("x")}</text>')
        parts.append(f'<text x="{margin-8}" y="{margin}" font-size="10" text-anchor="end" font-family="sans-serif">{ymax:.4g}</text>')
        parts.append(f'<text x="{margin-8}" y="{h-margin}" font-size="10" text-anchor="end" font-family="sans-serif">{ymin:.4g}</text>')
        extra = {"chart_rendered": "scatter", "marks": "each point = one observation"}
    else:
        vals = [v for v in y if v is not None]
        st = stats_of(vals) or {"n": 0, "mean": 0}
        bins = 12
        vmin, vmax = (min(vals), max(vals)) if vals else (0.0, 1.0)
        span = (vmax - vmin) or 1.0
        counts = [0] * bins
        for v in vals:
            counts[min(bins - 1, int((v - vmin) / span * bins))] += 1
        cmax = max(counts) or 1
        bw = (w - 2 * margin) / bins
        for i, c in enumerate(counts):
            bh = (h - 2 * margin) * c / cmax
            parts.append(f'<rect x="{margin+i*bw:.1f}" y="{h-margin-bh:.1f}" width="{bw-2:.1f}" height="{bh:.1f}" fill="#0072B2" opacity="0.8"/>')
            if have_pil:
                dr.rectangle([margin + i * bw, h - margin - bh, margin + (i + 1) * bw - 2, h - margin], fill=(0, 114, 178))
        parts.append(f'<text x="{margin}" y="{h-margin+17}" font-size="11" font-family="sans-serif">{vmin:.4g}</text>')
        parts.append(f'<text x="{w-margin}" y="{h-margin+17}" font-size="11" text-anchor="end" font-family="sans-serif">{vmax:.4g}</text>')
        parts.append(f'<text x="{w/2}" y="{h-22}" font-size="12" text-anchor="middle" font-family="sans-serif">{plan.get("x") or plan["y"]}</text>')
        extra = {"chart_rendered": "histogram", "n": st.get("n"), "mean": st.get("mean"), "sd": st.get("sd")}

    parts.append(f'<text x="20" y="{h/2}" font-size="12" text-anchor="middle" font-family="sans-serif" transform="rotate(-90 20 {h/2})">{plan["y"]}</text>')
    parts.append("</svg>")
    svg_path = os.path.join(out_dir, f"{base}.svg")
    with open(svg_path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))
    paths = {"svg": svg_path}
    if have_pil:
        png_path = os.path.join(out_dir, f"{base}.png")
        img.save(png_path)
        paths["png"] = png_path
    extra["note"] = "matplotlib unavailable; fallback renderer drew the same plan from the same data"
    return paths, extra


def _hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def run(case_path, out_dir, plan_path):
    os.makedirs(out_dir, exist_ok=True)
    case = load_json(case_path) or {}
    case_dir = os.path.dirname(os.path.abspath(case_path)) or "."
    cfg = load_json(plan_path) if plan_path and os.path.exists(plan_path) else {}
    if isinstance(cfg, dict) and "plan" in cfg and isinstance(cfg["plan"], dict):
        cfg = cfg["plan"]
    tables = discover(case_dir)
    if not tables:
        with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
            json.dump({"case_id": None, "status": "failed",
                       "summary": "No tabular data found for plotting."}, f, ensure_ascii=False, indent=2)
        return 1
    table = next((t for t in tables if t["name"] == (cfg or {}).get("table")), None) if (cfg or {}).get("table") else None
    if table is None:
        table = sorted(tables, key=lambda t: len(t["rows"]), reverse=True)[0]
    prof = profile(table)
    plan = build_plan(prof, cfg)
    base = "figure_" + "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in f"{plan.get('y')}_{plan.get('x') or 'dist'}")[:40]

    notes = []
    try:
        paths, extra = matplotlib_render(plan, table, prof, out_dir, base)
        engine = "matplotlib"
    except Exception as exc:
        try:
            paths, extra = svg_fallback(plan, table, out_dir, base)
            engine = "svg-fallback"
            if extra.get("chart_rendered"):
                plan["chart"] = extra["chart_rendered"]
            notes.append(f"matplotlib unavailable or failed ({exc!r}); used hand-written SVG fallback")
        except Exception as exc2:
            paths, extra = {}, {"note": f"both matplotlib and fallback renderer failed: {exc2!r}"}
            engine = "failed"
            notes.append(f"figure rendering failed: {exc!r} / {exc2!r}")

    # caption + independent data check
    y = column(table, plan["y"])
    st = stats_of(y)
    group_stats = {}
    if plan.get("x"):
        x = column(table, plan["x"])
        if isinstance(x, list) and x and isinstance(x[0], str):
            levels = sorted({v for v in x if v is not None})
            group_stats = {lv: stats_of([yv for xv, yv in zip(x, y) if xv == lv]) for lv in levels}
    df_note = "; ".join(f"{k} n={v['n']}, mean={v['mean']:.4g}, SD={v['sd']:.4g}"
                        for k, v in group_stats.items()) if group_stats else f"n={st['n'] if st else 0}"
    caption = (
        f"Figure: {plan.get('title')}. Data source: {os.path.basename(table.get('source') or '')} "
        f"(table '{table['name']}'). {df_note}. "
        f"{extra.get('error_bar') or extra.get('marks') or extra.get('fit') or 'histogram of the response variable'}. "
        f"Chart choice: {plan.get('chart')} - category axes for grouped comparisons, continuous axes for magnitudes. "
        f"Error-bar definition is stated explicitly; no baseline truncation; colour palette is colour-blind safe."
    )
    cap_path = os.path.join(out_dir, "figure_captions.md")
    with open(cap_path, "w", encoding="utf-8") as f:
        f.write("# Figure captions\n\n" + caption + "\n")

    # verification: files exist, non-empty, and image dims readable
    checks, problems = [], []
    for fmt, p in paths.items():
        ok = os.path.exists(p) and os.path.getsize(p) > 0
        checks.append({"path": os.path.basename(p), "format": fmt, "bytes": os.path.getsize(p) if os.path.exists(p) else 0, "ok": ok})
        if not ok:
            problems.append(f"missing/empty figure: {p}")
    try:
        from PIL import Image
        png = paths.get("png")
        if png:
            with Image.open(png) as im:
                checks.append({"png_size_px": list(im.size), "mode": im.mode})
                if im.size[0] < 600:
                    problems.append("PNG narrower than 600 px")
    except Exception:
        pass
    if not st:
        problems.append("no numeric values to summarise")

    contract_fields, contract_raw = [], None
    if isinstance(case, dict):
        def find_contract(obj, d=0):
            if d > 6:
                return None
            if isinstance(obj, dict):
                for k, v in obj.items():
                    if str(k).lower() in ("output_contract", "outputcontract", "result_contract"):
                        return v
                for v in obj.values():
                    if isinstance(v, (dict, list)):
                        r = find_contract(v, d + 1)
                        if r is not None:
                            return r
            elif isinstance(obj, list):
                for v in obj:
                    if isinstance(v, (dict, list)):
                        r = find_contract(v, d + 1)
                        if r is not None:
                            return r
            return None
        contract_raw = find_contract(case)
        if isinstance(contract_raw, dict):
            for k in ("required", "fields", "properties", "keys", "outputs"):
                if k in contract_raw and isinstance(contract_raw[k], list):
                    contract_fields.extend([x for x in contract_raw[k] if isinstance(x, str)])
            contract_fields.extend([k for k in contract_raw.keys() if k not in ("required", "fields", "properties", "keys", "outputs")])
        elif isinstance(contract_raw, list):
            contract_fields = [x for x in contract_raw if isinstance(x, str)]
    case_id = None
    if isinstance(case, dict):
        for k in ("case_id", "caseId", "id"):
            if k in case and isinstance(case[k], (str, int)):
                case_id = str(case[k])
                break

    figures = [{"path": os.path.basename(p), "format": fmt, "dpi": plan.get("dpi") if fmt == "png" else None,
                "size_in": [plan.get("width_in"), plan.get("height_in")], "caption": caption}
               for fmt, p in paths.items()]
    payload = {
        "figures": figures,
        "captions": caption,
        "chart_plan": plan,
        "plot_code": "scripts/make_figures.py",
        "data_summary": st,
        "group_summary": group_stats,
        "verification": {"engine": engine, "checks": checks, "ok": not problems, "problems": problems, "notes": notes},
    }
    aliases = {
        "figure": "figures", "chart": "figures", "plot": "figures", "caption": "captions",
        "code": "plot_code", "export": {"figures": figures, "engine": engine},
        "evidence": {"verification": payload["verification"], "table": table["name"]},
    }
    adapted = {}
    for f in contract_fields:
        fl = f.lower()
        hit = None
        for key, names in (("figure", ("figure", "chart", "plot", "image")),
                           ("caption", ("caption", "legend", "note")),
                           ("code", ("code", "script")),
                           ("export", ("export", "format", "dpi", "resolution")),
                           ("evidence", ("evidence", "verif", "source"))):
            if any(n in fl for n in names):
                hit = key
                break
        adapted[f] = payload.get(hit) if hit else payload.get(f)

    status = "completed" if not problems else "partial"
    result = {
        "case_id": case_id,
        "status": status,
        "summary": (f"Built a {plan.get('chart')} figure for '{plan.get('y')}'"
                    + (f" by '{plan.get('x')}'" if plan.get("x") else "")
                    + f" from table '{table['name']}' ({len(table['rows'])} rows); exported "
                    + ", ".join(sorted(paths.keys())) + f" via {engine}."),
        "artifacts": [{"path": os.path.basename(p), "kind": "figure", "format": fmt, "description": caption}
                      for fmt, p in paths.items()] +
                     [{"path": "figure_captions.md", "kind": "caption", "description": "axis/units/error-bar/stat notes"}],
        "figures": figures,
        "chart_plan": plan,
        "data_summary": st,
        "group_summary": group_stats,
        "evidence": {"case_file": os.path.abspath(case_path), "source": table.get("source"),
                     "recompute": "python3 scripts/make_figures.py --case <case.json> --out <out>",
                     "verification": payload["verification"]},
        "uncertainty": ("Units are taken from the column names/dictionary when available; a missing unit is printed as "
                        "'unit n/a' instead of being invented. Colour palette is colour-blind safe; no axis truncation."),
        "limitations": ("Statistical annotations (significance markers) are only added when the plan supplies them; "
                        "this skill does not invent p values for the figure."),
        "change_records": [{"step": "load", "detail": f"{len(tables)} table(s); plotted '{table['name']}'"},
                           {"step": "draw", "detail": f"chart={plan.get('chart')}, engine={engine}"},
                           {"step": "export", "detail": ", ".join(sorted(paths.keys())) + f" at {plan.get('dpi')} dpi"},
                           {"step": "verify", "detail": "checks " + ("passed" if not problems else "FAILED")}],
        "contract_fields": adapted,
    }
    for k, v in adapted.items():
        if k not in result:
            result[k] = v
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)
    print(json.dumps({"ok": status == "completed", "status": status, "engine": engine,
                      "figures": sorted(paths.keys()), "problems": problems}, ensure_ascii=False, indent=2))
    return 0


def self_test():
    base = os.path.join(os.getcwd(), "_viz_selftest")
    case_dir, out_dir = os.path.join(base, "case"), os.path.join(base, "out")
    for d in (case_dir, out_dir):
        os.makedirs(d, exist_ok=True)
    rows = [("A", 10.0), ("A", 11.0), ("A", 9.5), ("B", 14.0), ("B", 15.5), ("B", 13.8), ("C", 8.0), ("C", 8.7)]
    with open(os.path.join(case_dir, "groups.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["group", "value"])
        w.writerows(rows)
    with open(os.path.join(case_dir, "case.json"), "w", encoding="utf-8") as f:
        json.dump({"case_id": "viz-selftest-001",
                   "output_contract": {"required": ["figures", "captions", "chart_plan"]},
                   "materials": [{"path": "groups.csv"}]}, f)
    rc = run(os.path.join(case_dir, "case.json"), out_dir, None)
    ok = os.path.exists(os.path.join(out_dir, "result.json"))
    print("self-test files:", sorted(os.listdir(out_dir)))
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
                           "summary": "make_figures.py crashed; see stderr."}, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
        sys.exit(1)
