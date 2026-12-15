#!/usr/bin/env python3
"""Build an editable academic presentation from a structured paper outline.

The agent first reads the paper and writes `outline.json` (page roles, claims,
bullets, figure references, source locations, speaker notes). This script turns
that outline into a real .pptx - one claim per slide, evidence footnote on
every content slide, speaker notes, optional figure embeds, template layouts
when a template deck is supplied - then verifies and previews it.

Usage:
    python3 build_deck.py --outline outline.json --out /app/output [--template template.pptx]
    python3 build_deck.py --self-test
"""
import argparse
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_utils as P  # noqa: E402

THEME_DEFAULT = {"font": "Arial", "title_size": 28, "body_size": 17, "caption_size": 10,
                 "text_color": "1a1a1a", "primary": "0072B2", "background": "FFFFFF"}
ROLES = {"question", "background", "method", "result", "discussion", "limitation", "conclusion",
         "title", "section", "outline", "acknowledgement"}
MAX_BULLETS = 6


def pick_layout(prs, want):
    layouts = list(prs.slide_layouts)
    if not layouts:
        raise RuntimeError("template has no slide layouts")
    want_low = want.lower()
    for layout in layouts:
        name = (layout.name or "").lower()
        if want_low == "title" and ("title slide" in name or name.strip() == "title"):
            return layout
        if want_low == "section" and ("section" in name):
            return layout
        if want_low == "content" and ("content" in name or "title and" in name):
            return layout
    # fallback: title slide for the cover, otherwise the first layout that has a body placeholder
    if want_low == "title":
        return layouts[0]
    for layout in layouts:
        if len(layout.placeholders) >= 2:
            return layout
    return layouts[min(1, len(layouts) - 1)]


def placeholder_by_idx(layout, idx):
    for ph in layout.placeholders:
        if ph.placeholder_format.idx == idx:
            return ph
    return None


def set_title(slide, text, theme, size=None):
    title = slide.shapes.title
    if title is not None:
        tf = title.text_frame
        tf.clear()
        run = tf.paragraphs[0].add_run()
        run.text = str(text)
        run.font.size = P.Pt(size or theme["title_size"])
        run.font.bold = True
        try:
            run.font.name = theme["font"]
        except Exception:
            pass
        return title
    return P.add_textbox(slide, 0.6, 0.35, 12.1, 0.9, text, size_pt=size or theme["title_size"], bold=True)


def set_bullets(slide, bullets, theme):
    body = None
    for ph in slide.placeholders:
        if ph.placeholder_format.idx != 0:
            body = ph
            break
    if body is None:
        body = P.add_textbox(slide, 0.7, 1.45, 11.9, 4.6, "", size_pt=theme["body_size"])
    tf = body.text_frame
    tf.word_wrap = True
    tf.clear()
    # split bullet text at newlines; keep it editable
    lines = []
    for b in bullets or []:
        lines.extend(str(b).split("\n")) if "\n" in str(b) else lines.append(str(b))
    if not lines:
        lines = [""]
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        run = p.add_run()
        run.text = ("• " if i > 0 else "• ") + str(line)
        run.font.size = P.Pt(theme["body_size"])
        try:
            run.font.name = theme["font"]
        except Exception:
            pass
    return body


def add_source_footnote(slide, source, theme):
    if not source:
        return None
    text = "来源：" + (source if isinstance(source, str) else json.dumps(source, ensure_ascii=False))
    return P.add_textbox(slide, 0.6, 6.85, 12.1, 0.4, text,
                         size_pt=theme["caption_size"], color="666666")


def add_figure(slide, fig_path, theme):
    if not fig_path or not os.path.exists(fig_path):
        return False
    try:
        from pptx.util import Inches
        slide.shapes.add_picture(fig_path, Inches(6.9), Inches(1.55), width=Inches(5.9))
        return True
    except Exception:
        return False


def build(outline, out_dir, template=None):
    os.makedirs(out_dir, exist_ok=True)
    theme = dict(THEME_DEFAULT)
    theme.update(outline.get("theme") or {})
    slides_spec = outline.get("slides") or []
    if not slides_spec:
        raise RuntimeError("outline has no slides")

    if template and os.path.exists(template):
        prs = P.open_deck(template)
        P.delete_all_slides(prs)
        template_used = os.path.basename(template)
    else:
        prs = P.new_deck()
        template_used = None

    plan = []
    idx = 0
    for spec in slides_spec:
        role = str(spec.get("role") or "result").lower()
        if role not in ROLES:
            role = "result"
        title = str(spec.get("title") or "").strip()
        bullets = [str(b) for b in (spec.get("bullets") or [])]
        notes = str(spec.get("notes") or "").strip()
        source = spec.get("source")
        figure = spec.get("figure") or {}
        fig_path = None
        if isinstance(figure, dict):
            fig_path = figure.get("path")
        elif isinstance(figure, str):
            fig_path = figure

        # cover slide
        if role in ("title",) or (idx == 0 and role not in ("section",)):
            layout = pick_layout(prs, "title")
            slide = prs.slides.add_slide(layout)
            set_title(slide, title or outline.get("title") or "学术汇报", theme, size=int(theme["title_size"]) + 6)
            subtitle = spec.get("subtitle") or outline.get("subtitle") or ""
            if subtitle:
                ph = None
                for p in slide.placeholders:
                    if p.placeholder_format.idx != 0:
                        ph = p
                        break
                if ph is not None:
                    ph.text_frame.clear()
                    r = ph.text_frame.paragraphs[0].add_run()
                    r.text = str(subtitle)
                    r.font.size = P.Pt(theme["body_size"])
                else:
                    P.add_textbox(slide, 0.8, 4.3, 11.7, 0.8, subtitle, size_pt=theme["body_size"])
            plan.append({"index": idx, "role": role, "title": title, "layout": slide.slide_layout.name,
                         "source": source, "notes": notes, "bullets": [], "figure": None})
            idx += 1
            continue

        # split long bullet lists over continuation slides
        chunks = [bullets[i:i + MAX_BULLETS] for i in range(0, len(bullets), MAX_BULLETS)] or [[]]
        for c_i, chunk in enumerate(chunks):
            want = "section" if role == "section" else "content"
            layout = pick_layout(prs, want)
            slide = prs.slides.add_slide(layout)
            shown_title = title if c_i == 0 else f"{title}（续 {c_i + 1}）"
            set_title(slide, shown_title, theme)
            set_bullets(slide, chunk if chunk else [""], theme)
            if fig_path and c_i == 0:
                add_figure(slide, fig_path, theme)
            add_source_footnote(slide, source or (figure.get("source") if isinstance(figure, dict) else None), theme)
            if notes:
                try:
                    slide.notes_slide.notes_text_frame.text = notes
                except Exception:
                    pass
            plan.append({"index": idx, "role": role, "title": shown_title,
                         "layout": slide.slide_layout.name, "source": source, "notes": notes,
                         "bullets": chunk, "figure": fig_path if fig_path and c_i == 0 and os.path.exists(fig_path) else None})
            idx += 1

    deck_path = os.path.join(out_dir, "presentation.pptx")
    prs.save(deck_path)
    deck = P.open_deck(deck_path)  # reopen = integrity check

    # previews: real render when LibreOffice exists, otherwise approximate PNGs
    pdf_render = P.render_deck_pdf(deck_path, os.path.join(out_dir, "render"))
    previews = []
    if pdf_render.get("ok"):
        previews.append({"path": os.path.relpath(pdf_render["pdf"], out_dir), "format": "pdf", "kind": "real_render"})
    else:
        for i in range(len(deck.slides)):
            png = os.path.join(out_dir, "preview", f"slide_{i + 1:02d}.png")
            os.makedirs(os.path.dirname(png), exist_ok=True)
            r = P.render_approx_png(deck, i, png)
            if r.get("ok"):
                previews.append({"path": os.path.relpath(png, out_dir), "format": "png", "kind": "approximate_layout_preview"})

    notes_ok = all(bool(s.notes_slide.notes_text_frame.text.strip()) for s in deck.slides if s.has_notes_slide)
    source_ok = all(bool(p["source"]) for p in plan if p["role"] in ("result", "method", "background", "discussion", "limitation", "conclusion"))
    size_ok = True
    max_slides = outline.get("max_slides")
    if max_slides and len(deck.slides) > int(max_slides):
        size_ok = False

    slides_plan_path = os.path.join(out_dir, "slides_plan.json")
    P.write_json(slides_plan_path, {"title": outline.get("title"), "audience": outline.get("audience"),
                                    "duration_min": outline.get("duration_min"), "max_slides": max_slides,
                                    "theme": theme, "slides": plan})
    evidence = [{"slide": p["index"] + 1, "role": p["role"], "claim": p["title"], "source": p["source"]}
                for p in plan]
    evidence_path = os.path.join(out_dir, "evidence_map.json")
    P.write_json(evidence_path, {"evidence_map": evidence,
                                 "coverage": {"slides": len(plan), "with_source": sum(1 for e in evidence if e["source"])}})

    # notes file for reading
    notes_md = os.path.join(out_dir, "speaker_notes.md")
    with open(notes_md, "w", encoding="utf-8") as f:
        for p in plan:
            f.write(f"## Slide {p['index'] + 1} · {p['title']} ({p['role']})\n\n{p['notes'] or '（无备注）'}\n\n")

    problems = []
    if not notes_ok:
        problems.append("some slides have empty speaker notes")
    if not source_ok:
        problems.append("some content slides have no source reference")
    if not size_ok:
        problems.append(f"slide count exceeds max_slides={max_slides}")
    if not previews:
        problems.append("no preview could be rendered")
    status = "completed" if not problems else "partial"

    case = {}
    for cand in (os.path.join(os.path.dirname(os.path.abspath(outline_path_holder[0])), "case.json"),
                 "/input/case.json"):
        if os.path.exists(cand):
            case = P.load_json(cand) or {}
            break
    artifacts = [{"path": "presentation.pptx", "kind": "editable_deck", "format": "pptx"},
                 {"path": "slides_plan.json", "kind": "slide_plan", "format": "json"},
                 {"path": "evidence_map.json", "kind": "evidence_map", "format": "json"},
                 {"path": "speaker_notes.md", "kind": "notes", "format": "md"}] + \
                [{"path": p["path"], "kind": p["kind"], "format": p["format"]} for p in previews]
    contract = P.load_contract(case) if case else None
    fields = P.contract_fields(contract) if contract else []
    payload = {"deck": "presentation.pptx", "slides": plan, "evidence": evidence,
               "notes": "speaker_notes.md", "previews": previews}
    adapted = {}
    for f in fields:
        fl = f.lower()
        if any(k in fl for k in ("deck", "presentation", "pptx", "slide")):
            adapted[f] = "presentation.pptx"
        elif any(k in fl for k in ("evidence", "source", "map")):
            adapted[f] = evidence
        elif any(k in fl for k in ("note", "script", "speaker")):
            adapted[f] = "speaker_notes.md"
        elif any(k in fl for k in ("render", "preview", "export")):
            adapted[f] = previews
        elif any(k in fl for k in ("plan", "structure")):
            adapted[f] = plan
        else:
            adapted[f] = None
    result = {
        "case_id": P.case_id_of(case) if case else None,
        "status": status,
        "summary": f"Built {len(deck.slides)}-slide editable academic deck from a {len(slides_spec)}-page outline; "
                   f"sources on {sum(1 for e in evidence if e['source'])}/{len(evidence)} content slides; "
                   f"previews: {[p['kind'] for p in previews][:3]}.",
        "artifacts": artifacts,
        "deck": "presentation.pptx",
        "slides": plan,
        "evidence_map": evidence,
        "previews": previews,
        "template_used": template_used,
        "evidence": {"outline_file": os.path.basename(outline_path_holder[0]),
                     "recompute": "python3 scripts/build_deck.py --outline <outline.json> --out <out>",
                     "notes_coverage": notes_ok, "source_coverage": source_ok,
                     "preview_kind": previews[0]["kind"] if previews else None},
        "uncertainty": ("Slide structure follows the supplied outline; figure embeds only happen when the referenced "
                        "file exists. Previews are approximate unless LibreOffice rendered the deck to PDF."),
        "limitations": ("This skill does not read the paper itself - the agent's outline is the source of truth; "
                        "it does not invent numbers or figures, and technical checks do not certify talk quality."),
        "change_records": [{"step": "outline", "detail": f"{len(slides_spec)} outline pages"},
                           {"step": "build", "detail": f"{len(deck.slides)} slides"},
                           {"step": "verify", "detail": f"notes={notes_ok}, sources={source_ok}, problems={problems}"}],
        "problems": problems,
        "contract_fields": adapted,
    }
    for k, v in adapted.items():
        if k not in result:
            result[k] = v
    P.write_json(os.path.join(out_dir, "result.json"), result)
    print(json.dumps({"status": status, "slides": len(deck.slides), "previews": len(previews),
                      "preview_kinds": [p["kind"] for p in previews][:4], "problems": problems},
                     ensure_ascii=False, indent=2))
    return 0 if status == "completed" else 1


outline_path_holder = [""]


def self_test():
    base = os.path.join(os.getcwd(), "_deck_selftest")
    out_dir = os.path.join(base, "out")
    os.makedirs(out_dir, exist_ok=True)
    outline = {
        "title": "Synthetic Study of Widget Stiffness",
        "subtitle": "Group meeting · 10 min",
        "audience": "lab group", "duration_min": 10, "max_slides": 12,
        "slides": [
            {"role": "title", "title": "Synthetic Study of Widget Stiffness", "subtitle": "Lab meeting"},
            {"role": "question", "title": "Why does widget stiffness vary?", "bullets": ["Two suppliers", "Heat treatment differs"],
             "source": "Sec. 1, p.2", "notes": "Set up the question briefly."},
            {"role": "method", "title": "We measured 40 widgets", "bullets": ["Instron tensile test", "3 temperatures"],
             "source": "Methods 2.1, p.4", "notes": "Explain the protocol."},
            {"role": "result", "title": "Stiffness drops at 180 C", "bullets": ["-18% vs baseline", "consistent across batches"],
             "source": "Fig. 2, Table 1", "notes": "Point at the curve."},
            {"role": "limitation", "title": "Only two suppliers", "bullets": ["Batch effects not fully separated"],
             "source": "Discussion 4.2", "notes": "Be honest about scope."},
            {"role": "conclusion", "title": "Three takeaways", "bullets": ["Heat treatment matters", "Supplier variance smaller", "Next: wider sampling"],
             "source": "Conclusion", "notes": "Summarise."}
        ]
    }
    outline_path = os.path.join(base, "outline.json")
    P.write_json(outline_path, outline)
    outline_path_holder[0] = outline_path
    rc = build(outline, out_dir, None)
    return rc == 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--outline", default="/input/outline.json")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--template", default=None)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        try:
            sys.exit(0 if self_test() else 1)
        except Exception:
            traceback.print_exc()
            sys.exit(1)
    outline_path_holder[0] = args.outline
    outline = P.load_json(args.outline)
    if outline is None:
        print(json.dumps({"status": "failed", "error": f"outline unreadable: {args.outline}"}, ensure_ascii=False))
        sys.exit(2)
    try:
        sys.exit(build(outline, args.out, args.template))
    except Exception as exc:
        traceback.print_exc()
        try:
            os.makedirs(args.out, exist_ok=True)
            P.write_json(os.path.join(args.out, "result.json"),
                         {"case_id": None, "status": "failed", "error": repr(exc),
                          "summary": "build_deck.py crashed; see stderr."})
        except Exception:
            pass
        sys.exit(1)
