#!/usr/bin/env python3
"""Shared PowerPoint utilities for the academic-presentation skills.

Wraps python-pptx with the operations the three slide skills need:
deck inspection, text replacement with style preservation, text-fit
estimation, slide duplication/reordering, template-layout inheritance,
approximate PNG previews (always labelled approximate) and an optional real
LibreOffice render, plus the Playground contract glue.

python-pptx is optional at import time: callers report honestly when it is
missing instead of pretending a deck was produced.
"""
import copy
import json
import math
import os
import shutil
import subprocess

try:
    from pptx import Presentation
    from pptx.util import Inches, Pt, Emu
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    PPTX_OK = True
except Exception:  # pragma: no cover - reported by callers
    PPTX_OK = False


# ------------------------------------------------------------------- io
def load_json(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return None


def write_json(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=str)


def read_text(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return f.read()
    except Exception:
        return None


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def discover_files(root, exts):
    out = []
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in ("__pycache__", ".git")]
        for fn in fns:
            if os.path.splitext(fn)[1].lower() in exts:
                out.append(os.path.join(dp, fn))
    return sorted(out)


# ---------------------------------------------------------------- deck ops
def open_deck(path):
    if not PPTX_OK:
        raise RuntimeError("python-pptx is not available in this runtime")
    return Presentation(path)


def new_deck():
    if not PPTX_OK:
        raise RuntimeError("python-pptx is not available in this runtime")
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    return prs


def slide_size_emu(prs):
    return int(prs.slide_width), int(prs.slide_height)


def slide_size_in(prs):
    w, h = slide_size_emu(prs)
    return round(w / 914400.0, 3), round(h / 914400.0, 3)


def iter_shapes(slide):
    for shape in slide.shapes:
        yield shape


def shape_text(shape):
    if not getattr(shape, "has_text_frame", False) or shape.text_frame is None:
        return ""
    return shape.text_frame.text


def shape_kind(shape):
    try:
        if shape.shape_type is not None:
            return str(shape.shape_type).split(".")[-1].split(" ")[0]
    except Exception:
        pass
    if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
        return "TEXT"
    return "SHAPE"


def all_text_shapes(slide):
    return [s for s in iter_shapes(slide) if getattr(s, "has_text_frame", False) and s.has_text_frame]


def find_shape(slide, name):
    for s in iter_shapes(slide):
        if getattr(s, "name", None) == name:
            return s
    return None


def deck_inventory(prs):
    inv = {"slides": len(prs.slides), "size_in": slide_size_in(prs),
           "layouts": [l.name for l in prs.slide_layouts],
           "masters": [m.name for m in prs.slide_masters],
           "slides_detail": []}
    for i, slide in enumerate(prs.slides):
        detail = {"index": i, "layout": slide.slide_layout.name, "shapes": len(slide.shapes),
                  "texts": [], "pictures": 0, "notes": "", "role_guess": None}
        for shape in iter_shapes(slide):
            kind = shape_kind(shape)
            if kind == "PICTURE" or kind == "Pictures":
                detail["pictures"] += 1
            t = shape_text(shape)
            if t.strip():
                detail["texts"].append(t.strip()[:200])
        try:
            if slide.has_notes_slide:
                detail["notes"] = slide.notes_slide.notes_text_frame.text
        except Exception:
            pass
        inv["slides_detail"].append(detail)
    return inv


# ------------------------------------------------------------- text fitting
def estimate_text_width_pt(text, font_size_pt):
    """Approximate rendered width in points: CJK ~1.0 em, latin ~0.55 em."""
    if not text:
        return 0.0
    w = 0.0
    for ch in str(text):
        w += font_size_pt * (1.0 if ord(ch) > 0x2E80 else 0.55)
    return w


def estimate_lines(text, box_width_pt, font_size_pt):
    if box_width_pt <= 0:
        return 1
    return max(1, math.ceil(estimate_text_width_pt(text, font_size_pt) / box_width_pt))


def shape_box_pt(shape):
    try:
        w = float(shape.width) / 12700.0
        h = float(shape.height) / 12700.0
        return w, h
    except Exception:
        return 0.0, 0.0


def fit_shape_text(shape, min_pt=8.0, max_pt=None, line_spacing=1.2):
    """Shrink font sizes until the text estimates fit the shape box.

    Returns {'fits': bool, 'before_pt': float|None, 'after_pt': float, 'lines': int, 'shrunk': bool}.
    """
    if not getattr(shape, "has_text_frame", False) or shape.text_frame is None:
        return {"fits": True, "before_pt": None, "after_pt": None, "lines": 0, "shrunk": False}
    tf = shape.text_frame
    box_w, box_h = shape_box_pt(shape)
    text = tf.text or ""
    if box_w <= 1 or box_h <= 1:
        return {"fits": True, "before_pt": None, "after_pt": None, "lines": 0, "shrunk": False}
    sizes = []
    for p in tf.paragraphs:
        for r in p.runs:
            if r.font.size is not None:
                sizes.append(float(r.font.size.pt))
    base = max(sizes) if sizes else 18.0
    if max_pt:
        base = min(base, float(max_pt))
    size = base
    lines = 1
    while size >= min_pt:
        lines = 0
        for p in tf.paragraphs:
            txt = p.text or ""
            lines += max(1, estimate_lines(txt, box_w, size))
        needed = lines * size * line_spacing
        if needed <= box_h:
            break
        size -= 1.0
    size = max(min_pt, round(size, 1))
    for p in tf.paragraphs:
        for r in p.runs:
            r.font.size = Pt(size)
    return {"fits": size > min_pt or lines * size * line_spacing <= box_h,
            "before_pt": round(base, 1), "after_pt": size, "lines": lines,
            "shrunk": size < base}


# ------------------------------------------------------------- writing text
def set_text_frame(tf, lines, size_pt=None, bold_first=False, color=None, align=None):
    """Write lines (list[str]) into a text frame, keeping it editable."""
    tf.clear()
    for idx, line in enumerate(lines):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        run = p.add_run()
        run.text = str(line)
        if size_pt:
            run.font.size = Pt(float(size_pt))
        if idx == 0 and bold_first:
            run.font.bold = True
        if color:
            try:
                run.font.color.rgb = RGBColor.from_string(str(color).lstrip("#").upper())
            except Exception:
                pass
        if align is not None:
            p.alignment = align


def add_textbox(slide, left_in, top_in, width_in, height_in, text, size_pt=14,
                color="1a1a1a", bold=False, align=None):
    box = slide.shapes.add_textbox(Inches(left_in), Inches(top_in), Inches(width_in), Inches(height_in))
    tf = box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    run = p.add_run()
    run.text = str(text)
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    try:
        run.font.color.rgb = RGBColor.from_string(str(color).lstrip("#").upper())
    except Exception:
        pass
    if align is not None:
        p.alignment = align
    return box


# ------------------------------------------------------- slide manipulation
def delete_all_slides(prs):
    xml_slides = prs.slides._sldIdLst
    for sld in list(xml_slides):
        rId = sld.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        prs.part.drop_rel(rId)
        xml_slides.remove(sld)


def delete_slide(prs, index):
    if not (0 <= index < len(prs.slides)):
        raise IndexError(f"slide index {index} out of range")
    xml_slides = prs.slides._sldIdLst
    slides = list(xml_slides)
    rId = slides[index].get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
    prs.part.drop_rel(rId)
    xml_slides.remove(slides[index])


def duplicate_slide(prs, index):
    source = prs.slides[index]
    layout = source.slide_layout
    dest = prs.slides.add_slide(layout)
    for shape in list(dest.shapes):
        shape._element.getparent().remove(shape._element)
    for shape in source.shapes:
        dest.shapes._spTree.append(copy.deepcopy(shape._element))
    # copy notes
    try:
        if source.has_notes_slide:
            notes = source.notes_slide.notes_text_frame.text
            dest.notes_slide.notes_text_frame.text = notes
    except Exception:
        pass
    return dest


def move_slide(prs, from_index, to_index):
    slides = list(prs.slides)
    if not (0 <= from_index < len(slides)):
        raise IndexError("from_index out of range")
    slide = slides[from_index]
    xml_slides = prs.slides._sldIdLst
    sld = list(xml_slides)[from_index]
    xml_slides.remove(sld)
    xml_slides.insert(max(0, min(to_index, len(xml_slides))), sld)
    return slide


# ---------------------------------------------------------------- previews
def find_office_renderer():
    for exe in ("soffice", "libreoffice", "soffice.bin"):
        p = shutil.which(exe)
        if p:
            return p
    for cand in (r"C:\Program Files\LibreOffice\program\soffice.exe",
                 r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
        if os.path.exists(cand):
            return cand
    return None


def render_deck_pdf(pptx_path, out_dir):
    """Real render via LibreOffice headless when available; else honest failure."""
    exe = find_office_renderer()
    if not exe:
        return {"ok": False, "renderer": None,
                "error": "LibreOffice/soffice not available; no real PPTX render possible"}
    try:
        os.makedirs(out_dir, exist_ok=True)
        cmd = [exe, "--headless", "--convert-to", "pdf", "--outdir", out_dir, pptx_path]
        r = subprocess.run(cmd, capture_output=True, timeout=240)
        pdfs = [f for f in os.listdir(out_dir) if f.lower().endswith(".pdf")]
        if pdfs:
            return {"ok": True, "renderer": "libreoffice", "pdf": os.path.join(out_dir, pdfs[0])}
        return {"ok": False, "renderer": "libreoffice", "error": r.stderr.decode("utf-8", "replace")[:300]}
    except Exception as e:
        return {"ok": False, "renderer": "libreoffice", "error": repr(e)}


def render_approx_png(prs, slide_index, png_path, scale=140):
    """Approximate PNG from slide geometry - explicitly NOT an Office render."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception as e:
        return {"ok": False, "error": f"Pillow unavailable: {e!r}", "approx": True}
    try:
        w_in, h_in = slide_size_in(prs)
        W, H = int(w_in * scale), int(h_in * scale)
        img = Image.new("RGB", (W, H), "white")
        dr = ImageDraw.Draw(img)
        font = None
        try:
            font = ImageFont.load_default()
        except Exception:
            pass
        slide = prs.slides[slide_index]
        for shape in slide.shapes:
            try:
                x = int(shape.left / 914400.0 * scale)
                y = int(shape.top / 914400.0 * scale)
                w = int(shape.width / 914400.0 * scale)
                h = int(shape.height / 914400.0 * scale)
            except Exception:
                continue
            kind = shape_kind(shape)
            if kind == "PICTURE" or kind == "Pictures":
                dr.rectangle([x, y, x + w, y + h], outline=(160, 160, 160), fill=(235, 235, 235))
                dr.text((x + 4, y + 4), "[picture]", fill=(120, 120, 120), font=font)
                continue
            txt = shape_text(shape)
            if txt.strip():
                dr.rectangle([x, y, x + w, y + h], outline=(200, 200, 200))
                # naive wrap
                max_chars = max(8, int(w / (0.55 * 9)))
                lines = []
                for raw in txt.split("\n"):
                    while len(raw) > max_chars:
                        lines.append(raw[:max_chars])
                        raw = raw[max_chars:]
                    lines.append(raw)
                for i, line in enumerate(lines[:12]):
                    dr.text((x + 2, y + 2 + i * 12), line, fill=(30, 30, 30), font=font)
        img.save(png_path)
        return {"ok": True, "path": png_path, "approx": True}
    except Exception as e:
        return {"ok": False, "error": repr(e), "approx": True}


# ------------------------------------------------------------- contract glue
def load_contract(case):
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
