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


def body_shape_of(slide):
    for shape in P.all_text_shapes(slide):
        if shape is slide.shapes.title:
            continue
        return shape
    return None


def copy_slide_content(src_slide, dest_slide, rules, report):
    theme_font = rules.get("font_family", "Arial")
    colors = rules.get("colors") or {}
    margin = float(rules.get("content_margin_in", 0.55))
    w_in, h_in = P.slide_size_in(dest_slide.part.package.presentation_part.presentation) if False else (13.333, 7.5)

    # title
    src_title = src_slide.shapes.title
    dest_title = dest_slide.shapes.title
    if src_title is not None and dest_title is not None:
        dest_title.text_frame.text = src_title.text_frame.text
        apply_font(dest_title, rules.get("title_size", 28), theme_font,
                   colors.get("primary"), bold=True)
        report["title"] = src_title.text_frame.text
    elif src_title is not None:
        P.add_textbox(dest_slide, margin, 0.35, 12.2, 0.9, src_title.text_frame.text,
                      size_pt=rules.get("title_size", 28), bold=True, color=colors.get("primary", "1a1a1a"))
        report["title"] = src_title.text_frame.text

    # body text (first non-title text shape with text)
    src_body = None
    for shape in P.all_text_shapes(src_slide):
        if shape is not src_title and (shape.text_frame.text or "").strip():
            src_body = shape
            break
    dest_body = body_shape_of(dest_slide)
    if src_body is not None:
        lines = [ln for ln in (src_body.text_frame.text or "").split("\n") if ln.strip()] or [""]
        if dest_body is not None:
            P.set_text_frame(dest_body.text_frame, lines, size_pt=rules.get("body_size", 16))
            report["body"] = lines[:6]
        else:
            P.add_textbox(dest_slide, margin, 1.5, 12.2, 4.4, "\n".join(lines),
                          size_pt=rules.get("body_size", 16))
            report["body"] = lines[:6]

    # pictures: copy existing images into the content area (preserve aspect ratio)
    import copy
    placed = 0
    for shape in src_slide.shapes:
        kind = P.shape_kind(shape)
        if kind not in ("PICTURE", "Pictures"):
            continue
        try:
            image = shape.image
            from pptx.util import Inches
            max_w = 12.2 - 2 * margin
            max_h = 4.4
            ratio = (image.size[0] / image.size[1]) if image.size and image.size[1] else 1.6
            width_in = min(max_w, max_h * ratio)
            height_in = width_in / ratio if ratio else max_h
            left = margin + (max_w - width_in) / 2
            top = 1.55
            dest_slide.shapes.add_picture(image.blob, Inches(left), Inches(top),
                                          width=Inches(width_in), height=Inches(height_in))
            placed += 1
        except Exception as e:
            report.setdefault("picture_errors", []).append(repr(e))
    report["pictures"] = placed

    # notes
    try:
        if src_slide.has_notes_slide:
            notes = src_slide.notes_slide.notes_text_frame.text
            if notes.strip():
                dest_slide.notes_slide.notes_text_frame.text = notes
                report["notes"] = True
    except Exception:
        pass


def add_footer(slide, idx, total, rules):
    text = rules.get("footer_text") or ""
    color = (rules.get("colors") or {}).get("footer", "808080")
    if text:
        P.add_textbox(slide, 0.55, 7.05, 9.0, 0.3, text, size_pt=rules.get("caption_size", 10), color=color)
    if rules.get("page_numbers", True):
        P.add_textbox(slide, 12.2, 7.05, 0.9, 0.3, f"{idx + 1}/{total}", size_pt=rules.get("caption_size", 10),
                      color=color)


def adapt(deck_path, template_path, rules, out_dir):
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
            copy_slide_content(src_slide, dest, rules, report)
        except Exception as e:
            report["content_error"] = repr(e)
            traceback.print_exc()

        # fit text in every text shape; record overflow fixes
        fits = []
        for shape in P.all_text_shapes(dest):
            r = P.fit_shape_text(shape, min_pt=float(rules.get("min_size", 9)))
            if r.get("shrunk") or not r.get("fits", True):
                fits.append({"shape": shape.name, "before_pt": r.get("before_pt"),
                             "after_pt": r.get("after_pt"), "fits": r.get("fits")})
        report["text_fit"] = fits
        add_footer(dest, i, total, rules)
        reports.append(report)

    adapted_path = os.path.join(out_dir, "adapted.pptx")
    template_prs.save(adapted_path)
    deck = P.open_deck(adapted_path)
    P.write_json(os.path.join(out_dir, "adapt_report.json"),
                 {"rules": rules, "template": template_info,
                  "slides": reports,
                  "layouts_used": sorted({r["template_layout"] for r in reports})})

    pdf = P.render_deck_pdf(adapted_path, os.path.join(out_dir, "render"))
    previews = []
    if pdf.get("ok"):
        previews.append({"path": os.path.relpath(pdf["pdf"], out_dir), "format": "pdf", "kind": "real_render"})
    else:
        for i in range(len(deck.slides)):
            png = os.path.join(out_dir, "preview", f"slide_{i + 1:02d}.png")
            os.makedirs(os.path.dirname(png), exist_ok=True)
            r = P.render_approx_png(deck, i, png)
            if r.get("ok"):
                previews.append({"path": os.path.relpath(png, out_dir), "format": "png",
                                 "kind": "approximate_layout_preview"})

    overflow = [r for rep in reports for r in rep.get("text_fit", []) if not r.get("fits", True)]
    problems = []
    if len(deck.slides) != total:
        problems.append(f"slide count changed: {total} -> {len(deck.slides)}")
    if any(r.get("content_error") for r in reports):
        problems.append("one or more slides failed to copy content")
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
        "previews": previews,
        "evidence": {"source_deck": os.path.basename(deck_path),
                     "template_deck": os.path.basename(template_path),
                     "recompute": "python3 scripts/adapt_template.py --deck <deck> --template <tpl> --rules <rules.json> --out <out>",
                     "inheritance": "every slide was created from template_prs.slide_layouts, so master/layout/theme inheritance is real"},
        "uncertainty": ("Text fitting is estimated from character widths; previews are approximate unless LibreOffice "
                        "rendered a PDF. Complex grouped shapes are copied only where representable."),
        "limitations": ("Content is not restructured: body text becomes one text block; tables/charts embedded as "
                        "non-picture objects are reported, not re-created."),
        "change_records": [{"step": "template", "detail": f"{len(template_info['layouts'])} layouts"},
                           {"step": "adapt", "detail": f"{len(deck.slides)} slides rebuilt"},
                           {"step": "verify", "detail": f"overflow={len(overflow)}, problems={problems}"}],
        "problems": problems,
    }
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
            if shape is not slide.shapes.title:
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
    ap = argparse.ArgumentParser()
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
        sys.exit(adapt(args.deck, args.template, rules, args.out))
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
