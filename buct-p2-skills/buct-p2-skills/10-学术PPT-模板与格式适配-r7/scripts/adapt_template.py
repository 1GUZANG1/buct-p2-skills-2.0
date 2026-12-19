#!/usr/bin/env python3
"""Adapt an existing academic deck to a target template (master/layout inheritance).

Instead of recolouring a few slides, this opens the TEMPLATE as the base deck (so
slide size, masters, layouts and theme really are inherited), removes its sample
slides, then rebuilds each source slide on a chosen template layout: title, body,
pictures, notes. A rules file controls fonts, sizes, colours, content margin,
footer and page numbers; text that would overflow is shrunk (with a floor and an
honest overflow report).

Usage:
    python3 adapt_template.py --deck source.pptx --template template.pptx --rules rules.json --out /app/output
    python3 adapt_template.py --self-test
"""
import argparse
import placement
import office
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_utils as P  # noqa: E402

DEFAULT_RULES = {
    "font_family": "Arial",
    "title_size": 28, "body_size": 16, "caption_size": 10, "min_size": 9,
    "colors": {"primary": "0072B2", "text": "1a1a1a", "footer": "808080"},
    "content_margin_in": 0.55,
    "footer_text": "",
    "page_numbers": True,
}


def choose_layout(prs, want, slide_index):
    layouts = list(prs.slide_layouts)
    if not layouts:
        raise RuntimeError("template has no slide layouts")
    low = want.lower()
    named = {id(l): (l.name or "").lower() for l in layouts}
    if low == "title":
        for layout in layouts:
            if "title slide" in named[id(layout)] or named[id(layout)].strip() == "title":
                return layout
        return layouts[0]
    # content slide: prefer an explicit content/body layout, never the cover layout
    for layout in layouts:
        name = named[id(layout)]
        if ("content" in name or "body" in name) and "title slide" not in name:
            return layout
    for layout in layouts:
        name = named[id(layout)]
        if len(layout.placeholders) >= 2 and "title slide" not in name:
            return layout
    return layouts[min(1, len(layouts) - 1)]


def content_area_in(rules):
    margin = float(rules.get("content_margin_in", 0.55))
    return margin, margin + 0.5, margin, margin


def apply_font(shape, size_pt, font, color=None, bold=None):
    if not getattr(shape, "has_text_frame", False) or shape.text_frame is None:
        return
    for p in shape.text_frame.paragraphs:
        for r in p.runs:
            r.font.size = P.Pt(float(size_pt))
            try:
                r.font.name = font
            except Exception:
                pass
            if color:
                try:
                    r.font.color.rgb = P.RGBColor.from_string(str(color).lstrip("#").upper())
                except Exception:
                    pass
            if bold is not None:
                r.font.bold = bold


def adapt(deck_path, template_path, rules, out_dir, case_path=None):
    os.makedirs(out_dir, exist_ok=True)
    if not os.path.exists(template_path):
        raise RuntimeError(f"template not found: {template_path}")
    template_prs = P.open_deck(template_path)
    template_info = {"size_in": P.slide_size_in(template_prs),
                     "masters": [m.name for m in template_prs.slide_masters],
                     "layouts": [l.name for l in template_prs.slide_layouts]}
    P.delete_all_slides(template_prs)

    src_prs = P.open_deck(deck_path)
    total = len(src_prs.slides)
    reports = []
    for i, src_slide in enumerate(src_prs.slides):
        role = "title" if i == 0 else "content"
        layout = choose_layout(template_prs, role, i)
        dest = template_prs.slides.add_slide(layout)
        report = {"source_slide": i + 1, "template_layout": layout.name, "placeholders": len(layout.placeholders)}
        try:
            report["template_hashes"] = office.lineage(layout)
            placement.rebuild(src_slide, dest, template_info["size_in"], rules, report, apply_font, i, total)
        except Exception as e:
            report["content_error"] = repr(e)
            traceback.print_exc()

        # fit text in every text shape; record overflow fixes
        fits = []
        for shape in P.all_text_shapes(dest):
            r = P.fit_shape_text(shape, min_pt=float(rules.get("min_size", 9)), line_spacing=1.37)
            if r.get("shrunk") or not r.get("fits", True):
                fits.append({"shape": shape.name, "lines": r.get("lines"), "before_pt": r.get("before_pt"),
                             "after_pt": r.get("after_pt"), "fits": r.get("fits")})
        report["text_fit"] = fits
        reports.append(report)

    adapted_path = os.path.join(out_dir, "adapted.pptx")
    template_prs.save(adapted_path)
    deck, previews, problems, rendering = office.check(
        adapted_path, reports, template_info["size_in"], float(rules["min_size"]), src_prs)
    P.write_json(os.path.join(out_dir, "adapt_report.json"),
                 {"rules": rules, "rendering": rendering, "template": template_info,
                  "slides": reports,
                  "layouts_used": sorted({r["template_layout"] for r in reports})})

    overflow = [r for rep in reports for r in rep.get("text_fit", []) if not r.get("fits", True)]

    if len(deck.slides) != total:
        problems.append(f"slide count changed: {total} -> {len(deck.slides)}")
    if any(r.get("content_error") for r in reports):
        problems.append("one or more slides failed to copy content")
    if any(r.get("picture_errors") for r in reports):
        problems.append("one or more pictures failed to copy")
    if overflow:
        problems.append(f"{len(overflow)} text frames still overflow at the minimum font size")
    if not previews:
        problems.append("no preview rendered")
    status = "completed" if not problems else "partial"

    artifacts = [{"path": "adapted.pptx", "kind": "editable_deck", "format": "pptx"},
                 {"path": "adapt_report.json", "kind": "adaptation_report", "format": "json"}] + \
                [{"path": p["path"], "kind": p["kind"], "format": p["format"]} for p in previews]
    result = {
        "case_id": None,
        "status": status,
        "summary": (f"Rebuilt {len(deck.slides)} slides on {len(set(r['template_layout'] for r in reports))} "
                    f"template layout(s); theme/master inherited from the template; "
                    f"{len(overflow)} unresolved overflow frame(s)."),
        "artifacts": artifacts,
        "template": template_info,
        "layouts_used": sorted({r["template_layout"] for r in reports}),
        "slides": reports,
        "previews": previews, "rendering": rendering,
        "evidence": {"source_deck": os.path.basename(deck_path),
                     "template_deck": os.path.basename(template_path),
                     "recompute": "python3 scripts/adapt_template.py --deck <deck> --template <tpl> --rules <rules.json> --out <out>",
                     "inheritance": "every slide was created from template_prs.slide_layouts, so master/layout/theme inheritance is real"},
        "uncertainty": "Check fonts and artwork visually. Only PowerPoint provides measured frame bounds.",
        "limitations": "Top-level text and images are reflowed. Review crops, rich runs, charts, tables and groups.",
        "change_records": [{"step": "template", "detail": f"{len(template_info['layouts'])} layouts"},
                           {"step": "adapt", "detail": f"{len(deck.slides)} slides rebuilt"},
                           {"step": "verify", "detail": f"overflow={len(overflow)}, problems={problems}"}],
        "problems": problems,
    }
    P.write_json(os.path.join(out_dir, "result.json"), result)
    if case_path:
        from case_evidence import attach
        attach(result, case_path, deck_path, src_prs, deck)
        status = result["status"]
        P.write_json(os.path.join(out_dir, "result.json"), result)
    print(json.dumps({"status": status, "slides": len(deck.slides),
                      "layouts_used": result["layouts_used"], "overflow": len(overflow),
                      "previews": len(previews), "problems": problems}, ensure_ascii=False, indent=2))
    return 0 if status == "completed" else 1


def self_test():
    base = os.path.join(os.getcwd(), "_adapt_selftest")
    out_dir = os.path.join(base, "out")
    os.makedirs(out_dir, exist_ok=True)
    # source deck 4:3 with some text
    src = P.Presentation()
    src.slide_width = P.Inches(10)
    src.slide_height = P.Inches(7.5)
    for i, (t, body) in enumerate([("Source Title", "Intro line"), ("Methods", "We did A and B"), ("Results", "Numbers went up")]):
        slide = src.slides.add_slide(src.slide_layouts[1 if i else 0])
        slide.shapes.title.text_frame.text = t
        for shape in P.all_text_shapes(slide):
            if shape.shape_id != slide.shapes.title.shape_id:
                shape.text_frame.text = body
                break
        slide.notes_slide.notes_text_frame.text = f"note {i}"
    deck_path = os.path.join(base, "source.pptx")
    src.save(deck_path)
    # template deck 16:9 with distinct layouts
    tpl = P.Presentation()
    tpl.slide_width = P.Inches(13.333)
    tpl.slide_height = P.Inches(7.5)
    tpl.slides.add_slide(tpl.slide_layouts[0]).shapes.title.text_frame.text = "Sample cover"
    tpl.slides.add_slide(tpl.slide_layouts[1]).shapes.title.text_frame.text = "Sample content"
    tpl_path = os.path.join(base, "template.pptx")
    tpl.save(tpl_path)
    rules = dict(DEFAULT_RULES)
    rules["footer_text"] = "Synthetic Lab Meeting"
    rc = adapt(deck_path, tpl_path, rules, out_dir)
    res = P.load_json(os.path.join(out_dir, "result.json")) or {}
    print("self-test status:", res.get("status"), "| sizes:", (res.get("template") or {}).get("size_in"))
    return rc == 0


if __name__ == "__main__":
    if len(sys.argv) == 1 or sys.argv[1] in ("auto", "run") or any(
            arg.split("=")[0] in ("--input", "--in", "--output", "--work", "--plan") for arg in sys.argv[1:]):
        sys.path.insert(0, os.path.dirname(HERE))
        from auto import main
        sys.exit(main())
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", help="defaults to case.json beside the source deck")
    ap.add_argument("--deck", default="/input/deck.pptx")
    ap.add_argument("--template", default="/input/template.pptx")
    ap.add_argument("--rules", default=None)
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        try:
            sys.exit(0 if self_test() else 1)
        except Exception:
            traceback.print_exc()
            sys.exit(1)
    rules = dict(DEFAULT_RULES)
    if args.rules and os.path.exists(args.rules):
        rules.update(P.load_json(args.rules) or {})
    try:
        case = args.case or os.path.join(os.path.dirname(args.deck), "case.json")
        sys.exit(adapt(args.deck, args.template, rules, args.out, case if args.case or os.path.isfile(case) else None))
    except Exception as exc:
        traceback.print_exc()
        try:
            os.makedirs(args.out, exist_ok=True)
            P.write_json(os.path.join(args.out, "result.json"),
                         {"case_id": None, "status": "failed", "error": repr(exc),
                          "summary": "adapt_template.py crashed; see stderr."})
        except Exception:
            pass
        sys.exit(1)
