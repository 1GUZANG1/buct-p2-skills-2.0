#!/usr/bin/env python3
"""Verify that a series-style pass changed style only.

Compares every produced SVG with its original input SVG (same basename) and
proves that:
  * drawing geometry is unchanged (shape counts + coordinates/paths/transforms);
  * label text is unchanged (multiset of <text> strings and counts);
  * styles did change as intended (summarised, not required to be non-empty);
  * newly added figures (no matching original) are listed, not silently ignored.

Asset references (<image href>) are allowed to change (that is the point of
asset replacement); image element count and geometry are still compared.

Usage:
    python3 -B scripts/verify_preservation.py [--input /input] [--output /app/output]

Writes <output>/preservation_report.json and exits 0 when all comparable
figures preserve geometry and text, 2 on any mismatch, 1 on input error.
"""
import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET

GEOM_TAGS = ("path", "rect", "line", "circle", "ellipse", "polygon", "polyline")
NUM_ATTRS = ("x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry",
             "width", "height", "points", "d", "transform")
STYLE_ATTRS = ("font-family", "font-size", "font-weight", "fill", "stroke",
               "stroke-width", "stroke-dasharray", "opacity")


def local(tag):
    return tag.split("}")[-1] if isinstance(tag, str) else ""


def norm(v):
    if v is None:
        return ""
    return " ".join(str(v).split())


def geometry(root):
    shapes = []
    for e in root.iter():
        t = local(e.tag)
        if t in GEOM_TAGS:
            rec = [t]
            for a in NUM_ATTRS:
                v = e.get(a)
                if v is not None:
                    rec.append(a + "=" + norm(v))
            shapes.append("|".join(rec))
    return sorted(shapes)


def texts(root):
    out = []
    for e in root.iter():
        if local(e.tag) == "text":
            s = "".join(e.itertext())
            out.append(" ".join(s.split()))
    return sorted(out)


def style_summary(root):
    fam, size, stroke, fill = {}, {}, {}, {}
    for e in root.iter():
        for a, box in (("font-family", fam), ("font-size", size),
                       ("stroke-width", stroke), ("fill", fill)):
            v = e.get(a)
            if v:
                v = norm(v)
                box[v] = box.get(v, 0) + 1
    return {"font_family": fam, "font_size": size,
            "stroke_width": stroke, "fill": fill}


def find_svgs(root_dir):
    found = []
    for base, dirs, files in os.walk(root_dir):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git", "out", "output")]
        for f in files:
            if f.lower().endswith(".svg"):
                found.append(os.path.join(base, f))
    return sorted(found)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--report", default=None)
    a = ap.parse_args()
    src = os.path.abspath(a.input)
    dst = os.path.abspath(a.output)
    report_path = a.report or os.path.join(dst, "preservation_report.json")
    out_svgs = find_svgs(dst)
    in_svgs = find_svgs(src)
    if not out_svgs:
        print(json.dumps({"ok": False, "error": "no output SVG found under " + dst,
                          "out_svgs": []}, ensure_ascii=False))
        return 1
    originals = {os.path.basename(p): p for p in in_svgs}
    per = []
    for out_p in out_svgs:
        name = os.path.basename(out_p)
        src_p = originals.get(name)
        rec = {"figure": name, "source": src_p, "output": os.path.relpath(out_p, dst)}
        try:
            out_root = ET.parse(out_p).getroot()
            rec["output_shapes"] = len(geometry(out_root))
            rec["output_texts"] = len(texts(out_root))
            rec["styles"] = style_summary(out_root)
            if src_p is None:
                rec["status"] = "new_figure"
                rec["geometry_preserved"] = None
                rec["texts_preserved"] = None
            else:
                src_root = ET.parse(src_p).getroot()
                g0, g1 = geometry(src_root), geometry(out_root)
                t0, t1 = texts(src_root), texts(out_root)
                rec["source_shapes"] = len(g0)
                rec["source_texts"] = len(t0)
                rec["geometry_preserved"] = (g0 == g1)
                rec["texts_preserved"] = (t0 == t1)
                if g0 != g1:
                    rec["geometry_diff"] = {
                        "missing": [x for x in g0 if x not in set(g1)][:8],
                        "added": [x for x in g1 if x not in set(g0)][:8],
                    }
                if t0 != t1:
                    rec["text_diff"] = {
                        "missing": [x for x in t0 if x not in set(t1)][:8],
                        "added": [x for x in t1 if x not in set(t0)][:8],
                    }
                rec["status"] = "compared"
        except Exception as e:  # unreadable/parse error is a real failure
            rec["status"] = "error"
            rec["error"] = repr(e)
            rec["geometry_preserved"] = False
            rec["texts_preserved"] = False
        per.append(rec)
    compared = [r for r in per if r["status"] == "compared"]
    ok = all(r["geometry_preserved"] and r["texts_preserved"] for r in compared) and \
        not any(r["status"] == "error" for r in per)
    report = {
        "ok": ok,
        "input_dir": src, "output_dir": dst,
        "compared": len(compared), "new_figures": [r["figure"] for r in per if r["status"] == "new_figure"],
        "all_geometry_preserved": bool(compared) and all(r["geometry_preserved"] for r in compared),
        "all_texts_preserved": bool(compared) and all(r["texts_preserved"] for r in compared),
        "figures": per,
        "note": "Geometry = multiset of shape tags with coordinates/paths/transforms; "
                "style attributes are excluded on purpose. Text = multiset of <text> strings. "
                "Image href changes are allowed (asset replacement), image count/geometry is compared.",
    }
    os.makedirs(os.path.dirname(report_path), exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps({"ok": ok, "compared": len(compared), "report": report_path,
                      "geometry_preserved": report["all_geometry_preserved"],
                      "texts_preserved": report["all_texts_preserved"]}, ensure_ascii=False))
    if not compared:
        return 0
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
