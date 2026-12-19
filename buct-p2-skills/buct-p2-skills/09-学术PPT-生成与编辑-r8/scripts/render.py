"""render.py - real slide rendering and visual evidence.

Engine order
------------
1. LibreOffice ``soffice --headless`` -> PDF -> PNG (pdftoppm, if present)
2. Windows PowerPoint COM -> PDF + native PNG export (no extra dependency)
3. honest ``unavailable`` with approximate layout checks only

The module never claims a visual review it did not perform.  ``status`` is one
of ``rendered`` / ``pdf-only`` / ``failed`` / ``unavailable`` and
``render_verified`` is true only when every slide produced a PNG and the PDF
page count equals the deck slide count.

All subprocess calls use argument lists (no shell), so paths with spaces and
non-ASCII characters are safe.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import ensure_dir, json_dumps, norm_text, one_line, sha256_file, truncate

RENDER_SCHEMA = "academic-slides/render/1.0"
PPTX_SLIDE_DPI = 110


# ---------------------------------------------------------------------------
# tool discovery
# ---------------------------------------------------------------------------

def _first_existing(paths):
    for p in paths:
        if p and Path(p).is_file():
            return str(p)
    return ""


def which(name):
    return shutil.which(name) or ""


def find_soffice():
    env = os.environ.get("ACADPPT_SOFFICE") or os.environ.get("SOFFICE_BIN") or ""
    candidates = [env]
    for name in ("soffice", "libreoffice", "office-renderer"):
        found = which(name)
        if found:
            candidates.append(found)
    candidates += [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        "/usr/bin/soffice",
        "/usr/local/bin/soffice",
        "/opt/libreoffice/program/soffice",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    ]
    return _first_existing(candidates)


def find_powerpoint():
    if os.name != "nt":
        return ""
    env = os.environ.get("ACADPPT_POWERPOINT") or ""
    candidates = [env]
    for root in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
        candidates += [
            os.path.join(root, "Microsoft Office", "root", "Office16", "POWERPNT.EXE"),
            os.path.join(root, "Microsoft Office", "Office16", "POWERPNT.EXE"),
            os.path.join(root, "Microsoft Office", "root", "Office15", "POWERPNT.EXE"),
        ]
    return _first_existing(candidates)


def find_pdftoppm():
    return _first_existing([which("pdftoppm")])


def find_pdftotext():
    return _first_existing([which("pdftotext")])


def find_pdfinfo():
    return _first_existing([which("pdfinfo")])


def find_pdffonts():
    return _first_existing([which("pdffonts")])


def tool_report():
    return {
        "soffice": find_soffice(),
        "powerpoint": find_powerpoint(),
        "pdftoppm": find_pdftoppm(),
        "pdftotext": find_pdftotext(),
        "pdfinfo": find_pdfinfo(),
        "pdffonts": find_pdffonts(),
        "pillow": _has_pillow(),
        "pypdf": _has_pypdf(),
    }


def _has_pillow():
    try:
        import PIL  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _has_pypdf():
    try:
        import pypdf  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _run(cmd, timeout=180, cwd=None):
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=timeout, cwd=cwd)
        return {
            "cmd": [str(c) for c in cmd],
            "returncode": proc.returncode,
            "stdout": proc.stdout.decode("utf-8", "replace")[:8000],
            "stderr": proc.stderr.decode("utf-8", "replace")[:8000],
            "timeout": False,
        }
    except subprocess.TimeoutExpired:
        return {"cmd": [str(c) for c in cmd], "returncode": None,
                "stdout": "", "stderr": "timeout after %ss" % timeout, "timeout": True}
    except Exception as exc:  # noqa: BLE001
        return {"cmd": [str(c) for c in cmd], "returncode": None,
                "stdout": "", "stderr": "%s: %s" % (type(exc).__name__, exc), "timeout": False}


# ---------------------------------------------------------------------------
# PDF helpers
# ---------------------------------------------------------------------------

def pdf_page_count(pdf_path):
    pdfinfo = find_pdfinfo()
    if pdfinfo:
        r = _run([pdfinfo, str(pdf_path)], timeout=30)
        m = re.search(r"^Pages:\s*(\d+)", r.get("stdout", ""), re.M)
        if m:
            return int(m.group(1)), "pdfinfo"
    try:
        import pypdf
        reader = pypdf.PdfReader(str(pdf_path))
        return len(reader.pages), "pypdf"
    except Exception:  # noqa: BLE001
        pass
    # last resort: count page objects (unreliable for nested page trees)
    try:
        data = Path(pdf_path).read_bytes()
        counts = [int(x) for x in re.findall(rb"/Count\s+(\d+)", data)]
        if counts:
            return max(counts), "pdf-count"
    except Exception:  # noqa: BLE001
        pass
    return None, ""


def pdf_page_text(pdf_path, page_no):
    pdftotext = find_pdftotext()
    if pdftotext:
        r = _run([pdftotext, "-layout", "-enc", "UTF-8", "-f", str(page_no), "-l", str(page_no),
                  str(pdf_path), "-"], timeout=30)
        if r.get("returncode") == 0:
            return r.get("stdout", "")
    try:
        import pypdf
        reader = pypdf.PdfReader(str(pdf_path))
        if 1 <= page_no <= len(reader.pages):
            return reader.pages[page_no - 1].extract_text() or ""
    except Exception:  # noqa: BLE001
        pass
    return ""


def pdf_fonts(pdf_path):
    pdffonts = find_pdffonts()
    rows = []
    if pdffonts:
        r = _run([pdffonts, str(pdf_path)], timeout=30)
        lines = r.get("stdout", "").splitlines()
        for line in lines[2:]:
            parts = re.split(r"\s{1,}", line.strip())
            if len(parts) >= 4:
                rows.append({"name": parts[0], "type": parts[1],
                             "embedded": parts[-4] if len(parts) >= 8 else "",
                             "raw": line.strip()})
        return rows, "pdffonts"
    try:
        import pypdf
        reader = pypdf.PdfReader(str(pdf_path))
        seen = {}
        for page in reader.pages:
            res = page.get("/Resources") or {}
            fonts = res.get("/Font") or {}
            try:
                fonts = fonts.get_object()
            except Exception:  # noqa: BLE001
                pass
            for _, ref in (fonts.items() if hasattr(fonts, "items") else []):
                try:
                    f = ref.get_object()
                    base = str(f.get("/BaseFont", ""))
                    desc = f.get("/FontDescriptor")
                    embedded = False
                    if desc is not None:
                        desc = desc.get_object()
                        embedded = any(k in desc for k in ("/FontFile", "/FontFile2", "/FontFile3"))
                    seen[base] = embedded
                except Exception:  # noqa: BLE001
                    continue
        return [{"name": k, "embedded": str(v)} for k, v in sorted(seen.items())], "pypdf"
    except Exception:  # noqa: BLE001
        return [], ""


# ---------------------------------------------------------------------------
# PNG helpers
# ---------------------------------------------------------------------------

def _natural_key(path):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", path.name)]


def _png_info(path):
    info = {"path": path.name, "bytes": path.stat().st_size}
    try:
        from PIL import Image
        with Image.open(path) as im:
            info["width"], info["height"] = im.size
            small = im.convert("L").resize((80, 45))
            pixels = list(small.getdata())
            nonwhite = sum(1 for p in pixels if p < 245)
            info["ink_ratio"] = round(nonwhite / float(len(pixels) or 1), 4)
            info["blank"] = info["ink_ratio"] < 0.01
    except Exception as exc:  # noqa: BLE001
        info["image_error"] = "%s: %s" % (type(exc).__name__, exc)
    return info


def _normalise_pngs(raw_dir, out_dir):
    out = []
    ensure_dir(out_dir)
    raw = [p for p in Path(raw_dir).iterdir() if p.suffix.lower() == ".png"]
    raw.sort(key=_natural_key)
    for i, src in enumerate(raw, 1):
        dst = Path(out_dir) / ("slide-%02d.png" % i)
        try:
            if dst.exists():
                dst.unlink()
            shutil.move(str(src), str(dst))
            out.append(dst)
        except Exception:  # noqa: BLE001
            pass
    return out


# ---------------------------------------------------------------------------
# engines
# ---------------------------------------------------------------------------

def _render_soffice(pptx_path, tmp, timeout):
    soffice = find_soffice()
    if not soffice:
        return None
    work = Path(tmp) / "soffice"
    ensure_dir(work)
    deck = work / "deck.pptx"
    shutil.copy2(pptx_path, deck)
    profile = work / "profile"
    ensure_dir(profile)
    r = _run([soffice, "--headless", "--norestore", "--nologo",
              "-env:UserInstallation=" + profile.as_uri(),
              "--convert-to", "pdf:impress_pdf_Export",
              "--outdir", str(work), str(deck)], timeout=timeout)
    pdf = work / "deck.pdf"
    if not pdf.exists():
        return {"ok": False, "engine": "soffice", "run": r,
                "error": "soffice did not produce a PDF"}
    pngs = []
    pdftoppm = find_pdftoppm()
    if pdftoppm:
        prefix = work / "page"
        r2 = _run([pdftoppm, "-png", "-r", str(PPTX_SLIDE_DPI), str(pdf), str(prefix)], timeout=timeout)
        pngs = sorted(work.glob("page-*.png"), key=_natural_key)
        if not pngs:
            return {"ok": True, "engine": "soffice", "pdf": pdf, "pngs": [],
                    "run": r, "raster_run": r2, "error": "pdftoppm produced no PNG"}
        return {"ok": True, "engine": "soffice", "pdf": pdf, "pngs": pngs, "run": r, "raster_run": r2}
    return {"ok": True, "engine": "soffice", "pdf": pdf, "pngs": [],
            "run": r, "error": "pdftoppm unavailable; PDF only"}


def _ps_quote(path):
    return "'" + str(path).replace("'", "''") + "'"


def _render_powerpoint(pptx_path, tmp, timeout):
    exe = find_powerpoint()
    if not exe:
        return None
    work = Path(tmp) / "ppt"
    ensure_dir(work)
    deck = work / "deck.pptx"
    shutil.copy2(pptx_path, deck)
    pdf = work / "deck.pdf"
    png_dir = work / "png"
    ensure_dir(png_dir)
    ps = (
        "$ErrorActionPreference = 'Stop'\n"
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
        "$ppt = New-Object -ComObject PowerPoint.Application\n"
        "try {\n"
        "  $pres = $ppt.Presentations.Open(%s, $true, $false, $false)\n"
        "  $pres.SaveAs(%s, 32)\n"
        "  $pres.Export(%s, 'PNG', 1280, 720)\n"
        "  $pres.Close()\n"
        "  Write-Output 'OK'\n"
        "} finally {\n"
        "  $ppt.Quit()\n"
        "}\n"
    ) % (_ps_quote(deck), _ps_quote(pdf), _ps_quote(png_dir))
    script = work / "render.ps1"
    script.write_bytes(b"\xef\xbb\xbf" + ps.encode("utf-8"))
    r = _run(["powershell", "-NoProfile", "-NonInteractive",
              "-ExecutionPolicy", "Bypass", "-File", str(script)], timeout=timeout)
    pngs = sorted(png_dir.glob("*.png"), key=_natural_key) + sorted(png_dir.glob("*.PNG"), key=_natural_key)
    # de-duplicate case-insensitive duplicates
    seen, unique = set(), []
    for p in pngs:
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    if not pdf.exists() and not unique:
        return {"ok": False, "engine": "powerpoint", "run": r,
                "error": truncate((r.get("stderr") or r.get("stdout") or "PowerPoint export failed"), 500)}
    return {"ok": True, "engine": "powerpoint", "pdf": pdf if pdf.exists() else None,
            "pngs": unique, "run": r}


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def approximate_checks(pptx_path):
    """Structural layout checks that do not require a renderer."""
    out = {"available": False, "engine": "python-pptx (approx)"}
    try:
        import deckops
        prs = deckops.open_deck(pptx_path)
        out["available"] = True
        out["slide_count"] = len(prs.slides)
        out["overflow"] = deckops.overflow_report(prs)
        out["slides"] = []
        for i, slide in enumerate(prs.slides, 1):
            out["slides"].append({
                "index": i,
                "title": deckops.title_text(slide),
                "layout": deckops.slide_layout_name(slide),
                "notes": bool(deckops.notes_text(slide).strip()),
                "pictures": len(deckops.pictures(slide)),
                "tables": len(deckops.tables(slide)),
            })
    except Exception as exc:  # noqa: BLE001
        out["error"] = "%s: %s" % (type(exc).__name__, exc)
    return out


def render_deck(pptx_path, out_dir, timeout=180, engine="auto"):
    """Render a .pptx and return an evidence dict.  Never raises for tool loss."""
    pptx_path = str(pptx_path)
    out = Path(out_dir)
    ensure_dir(out)
    result = {
        "schema": RENDER_SCHEMA,
        "source": Path(pptx_path).name,
        "source_sha256": sha256_file(pptx_path) if Path(pptx_path).exists() else "",
        "status": "unavailable",
        "engine": "",
        "pdf": None,
        "page_count": None,
        "png_count": 0,
        "pages": [],
        "render_verified": False,
        "visual_review": "not-performed",
        "approximate": True,
        "warnings": [],
        "tools": tool_report(),
    }
    if not Path(pptx_path).exists():
        result["status"] = "failed"
        result["warnings"].append("deck file not found")
        result["approx"] = approximate_checks(pptx_path)
        return result

    approx = approximate_checks(pptx_path)
    result["approx"] = approx
    deck_slides = approx.get("slide_count")

    chosen = None
    engines = []
    if engine in ("auto", "soffice"):
        engines.append("soffice")
    if engine in ("auto", "powerpoint"):
        engines.append("powerpoint")
    tmp = tempfile.mkdtemp(prefix="acadppt-render-")
    try:
        for name in engines:
            if name == "soffice":
                chosen = _render_soffice(pptx_path, tmp, timeout)
            elif name == "powerpoint":
                chosen = _render_powerpoint(pptx_path, tmp, timeout)
            if chosen and chosen.get("ok"):
                result["engine"] = chosen.get("engine", name)
                break
            if chosen and not chosen.get("ok"):
                result["warnings"].append("%s: %s" % (name, chosen.get("error", "failed")))
        if not chosen or not chosen.get("ok"):
            result["status"] = "unavailable"
            result["warnings"].append("no real renderer available; visual acceptance is NOT claimed (approx only)")
            return result

        pdf = chosen.get("pdf")
        if pdf and Path(pdf).exists():
            dst_pdf = out / "deck.pdf"
            shutil.copy2(pdf, dst_pdf)
            result["pdf"] = dst_pdf.name
            result["pdf_sha256"] = sha256_file(dst_pdf)
            count, count_src = pdf_page_count(dst_pdf)
            result["page_count"] = count
            result["page_count_source"] = count_src
            result["fonts"], result["font_source"] = pdf_fonts(dst_pdf)

        raw_pngs = chosen.get("pngs") or []
        pngs = _normalise_pngs(Path(raw_pngs[0]).parent, out) if raw_pngs else []
        result["png_count"] = len(pngs)
        result["pages"] = [_png_info(p) for p in pngs]

        # per-page title matching against deck titles and PDF text
        titles = [s.get("title", "") for s in approx.get("slides", [])]
        matched = 0
        for i, page in enumerate(result["pages"], 1):
            text = pdf_page_text(out / result["pdf"], i) if result.get("pdf") else ""
            page["text_chars"] = len(text.strip())
            page["text_excerpt"] = one_line(text)[:300]
            title = titles[i - 1] if i - 1 < len(titles) else ""
            needle = norm_text(title)[:40]
            page["expected_title"] = title
            page["title_found"] = bool(needle and needle in norm_text(text))
            if page["title_found"]:
                matched += 1
            page["blank"] = page.get("blank", None)

        result["titles_matched"] = matched
        result["titles_total"] = len(titles)
        if result.get("pdf") and result["png_count"]:
            result["status"] = "rendered"
        elif result.get("pdf"):
            result["status"] = "pdf-only"
        else:
            result["status"] = "failed"
        result["render_verified"] = bool(
            result["status"] == "rendered"
            and deck_slides is not None
            and result["page_count"] == deck_slides
            and result["png_count"] == deck_slides
            and all(not p.get("blank", False) for p in result["pages"])
        )
        result["visual_review"] = "automated-only" if result["render_verified"] else "partial"
        if deck_slides is not None and result["page_count"] not in (None, deck_slides):
            result["warnings"].append("PDF page count %s != deck slide count %s" %
                                      (result["page_count"], deck_slides))
        if result["status"] == "pdf-only":
            result["warnings"].append("PDF produced but PNG rasterisation unavailable; visual acceptance partial")
        blanks = [p["path"] for p in result["pages"] if p.get("blank")]
        if blanks:
            result["warnings"].append("blank-looking pages: %s" % ", ".join(blanks[:6]))
        result["approximate"] = result["status"] != "rendered"
        return result
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def render_summary(render):
    if not render:
        return "no render"
    text = "%s via %s" % (render.get("status"), render.get("engine") or "n/a")
    if render.get("page_count") is not None:
        text += ", %s pages, %s PNG" % (render.get("page_count"), render.get("png_count"))
    if render.get("render_verified"):
        text += ", verified"
    return text


def main(argv=None):
    import argparse
    from core import write_json
    ap = argparse.ArgumentParser(description="Render a PPTX to PDF/PNG evidence")
    ap.add_argument("deck")
    ap.add_argument("--out", default="render")
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--engine", default="auto", choices=["auto", "soffice", "powerpoint"])
    args = ap.parse_args(argv)
    ev = render_deck(args.deck, args.out, timeout=args.timeout, engine=args.engine)
    write_json(Path(args.out) / "render.json", ev)
    print(json_dumps(render_summary(ev)))
    return 0 if ev.get("status") in ("rendered", "pdf-only") else 2


if __name__ == "__main__":
    raise SystemExit(main())
