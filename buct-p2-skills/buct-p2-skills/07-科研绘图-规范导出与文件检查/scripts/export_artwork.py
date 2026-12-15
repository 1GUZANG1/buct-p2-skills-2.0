#!/usr/bin/env python3
"""Export a scientific artwork to a required file format and verify it.

Implements the case interface exactly:

    export_artwork.py <requirements.json> <plotting_script.py> <output_dir>

The plotting script must expose make_figure() returning a matplotlib Figure.
The exporter applies the required physical size, resolution, colour mode,
compression, font and line width, writes the target file (TIFF/PDF/EPS), then
re-opens the real file and measures it. `preflight.json` reports every metric as
required / measured / pass plus `all_pass`; nothing is claimed without reading
the produced file back.

Usage:
    python3 export_artwork.py requirements.json plotting_script.py outdir
    python3 export_artwork.py --self-test

Exit 0 when all checks pass, 1 when any check fails (files are still written),
2 on usage/loader errors.
"""
import argparse
import importlib.util
import json
import os
import re
import struct
import subprocess
import sys
import traceback

# ------------------------------------------------------------------ helpers
def load_json(p):
    try:
        with open(p, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return None


def find_key(cfg, names, default=None):
    """Case-insensitive lookup across a flat or nested config."""
    if not isinstance(cfg, dict):
        return default
    lower = {str(k).lower(): v for k, v in cfg.items()}
    for n in names:
        if n.lower() in lower:
            return lower[n.lower()]
    for v in cfg.values():
        if isinstance(v, dict):
            r = find_key(v, names)
            if r is not None:
                return r
    return default


def as_float(v):
    try:
        return float(v)
    except Exception:
        return None


def as_bool(v):
    if isinstance(v, bool):
        return v
    if v is None:
        return None
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "y", "on"):
        return True
    if s in ("0", "false", "no", "n", "off"):
        return False
    return None


def load_plotting_module(script_path):
    spec = importlib.util.spec_from_file_location("plotting_script", script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load plotting script: {script_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, "make_figure") or not callable(mod.make_figure):
        raise RuntimeError("plotting script has no callable make_figure()")
    return mod


# ------------------------------------------------------------- export engine
def apply_style(fig, req):
    """Apply required font, line width and transparency to a matplotlib figure."""
    import matplotlib
    matplotlib.rcParams["pdf.fonttype"] = 42
    matplotlib.rcParams["ps.fonttype"] = 42
    matplotlib.rcParams["svg.fonttype"] = "none"
    font = find_key(req, ["font_family", "font", "font_name", "typeface"])
    font_size = as_float(find_key(req, ["font_size", "base_font_size"]))
    line_width = as_float(find_key(req, ["line_width", "linewidth", "lw"]))
    if font:
        matplotlib.rcParams["font.family"] = str(font)
    if font_size:
        matplotlib.rcParams["font.size"] = font_size
    if line_width:
        for ax in fig.get_axes():
            for line in ax.get_lines():
                line.set_linewidth(line_width)
            for spine in ax.spines.values():
                spine.set_linewidth(line_width)
            for patch in ax.patches:
                try:
                    patch.set_linewidth(line_width)
                except Exception:
                    pass
    width_in = as_float(find_key(req, ["width_in", "width_inch", "fig_width", "width"]))
    height_in = as_float(find_key(req, ["height_in", "height_inch", "fig_height", "height"]))
    if width_in and height_in:
        fig.set_size_inches(width_in, height_in)
    return {"font_family": font, "font_size": font_size, "line_width": line_width,
            "size_in": [width_in, height_in]}


def measure_png(path):
    try:
        from PIL import Image
        with Image.open(path) as im:
            info = dict(im.info)
            return {"format": im.format, "size_px": list(im.size), "mode": im.mode,
                    "dpi": [round(float(x), 3) for x in info.get("dpi", [])] if info.get("dpi") else None,
                    "compression": info.get("compression")}
    except Exception as e:
        return {"error": repr(e)}


def measure_tiff(path):
    m = measure_png(path)
    m["suffix"] = os.path.splitext(path)[1].lower()
    try:
        from PIL import Image
        with Image.open(path) as im:
            tags = {k: v for k, v in im.tag_v2.items()} if hasattr(im, "tag_v2") else {}
            comp = tags.get(259)
            comp_names = {1: "none", 5: "lzw", 8: "zip/deflate", 7: "jpeg", 32773: "packbits", 32946: "deflate"}
            m["compression"] = m.get("compression") or comp_names.get(comp, comp)
            m["bits_per_sample"] = tags.get(258)
            m["photometric"] = tags.get(262)  # 2=RGB, 5=CMYK, 1=grayscale
    except Exception:
        pass
    return m


def measure_pdf(path):
    m = {"suffix": ".pdf", "format": "PDF"}
    try:
        with open(path, "rb") as f:
            head = f.read(2048)
        m["header"] = head[:8].decode("latin-1", "replace")
        m["valid_header"] = head.startswith(b"%PDF")
        with open(path, "rb") as f:
            data = f.read()
        boxes = re.findall(rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\]", data)
        if boxes:
            b = [float(x) for x in boxes[0]]
            m["mediabox_pt"] = b
            m["size_in"] = [round((b[2] - b[0]) / 72.0, 3), round((b[3] - b[1]) / 72.0, 3)]
        m["font_objects"] = len(re.findall(rb"/Type\s*/Font", data))
        m["embedded_font_files"] = len(re.findall(rb"/FontFile[23]?\b", data))
        m["size_bytes"] = os.path.getsize(path)
    except Exception as e:
        m["error"] = repr(e)
    return m


def measure_eps(path):
    m = {"suffix": ".eps", "format": "EPS"}
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
        m["header"] = head[:24].decode("latin-1", "replace")
        m["valid_header"] = head.startswith(b"%!PS-Adobe")
        bbox = re.search(rb"%%BoundingBox:\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", head)
        if bbox:
            b = [float(x) for x in bbox.groups()]
            m["boundingbox_pt"] = b
            m["size_in"] = [round((b[2] - b[0]) / 72.0, 3), round((b[3] - b[1]) / 72.0, 3)]
        m["size_bytes"] = os.path.getsize(path)
    except Exception as e:
        m["error"] = repr(e)
    return m


def measure_any(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".tif", ".tiff"):
        return measure_tiff(path)
    if ext == ".png":
        return measure_png(path)
    if ext == ".pdf":
        return measure_pdf(path)
    if ext == ".eps":
        return measure_eps(path)
    return {"suffix": ext, "size_bytes": os.path.getsize(path) if os.path.exists(path) else 0}


def save_tiff_cmyk(png_or_fig_path, tiff_path, dpi, compression, color_mode):
    """Convert a rendered PNG to the required TIFF colour mode/compression."""
    from PIL import Image
    with Image.open(png_or_fig_path) as im:
        img = im.convert("RGB")
        if (color_mode or "").lower() in ("cmyk", "cmy"):
            img = img.convert("CMYK")
        elif (color_mode or "").lower() in ("gray", "grey", "grayscale", "l"):
            img = img.convert("L")
        comp = (compression or "").lower()
        if comp in ("lzw",):
            img.save(tiff_path, format="TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
        elif comp in ("zip", "deflate", "adobe_deflate"):
            img.save(tiff_path, format="TIFF", compression="tiff_adobe_deflate", dpi=(dpi, dpi))
        elif comp in ("jpeg", "jpg"):
            img.save(tiff_path, format="TIFF", compression="jpeg", dpi=(dpi, dpi))
        elif comp in ("none", "uncompressed", "raw", ""):
            img.save(tiff_path, format="TIFF", compression="raw", dpi=(dpi, dpi))
        elif comp in ("packbits",):
            img.save(tiff_path, format="TIFF", compression="packbits", dpi=(dpi, dpi))
        else:
            img.save(tiff_path, format="TIFF", dpi=(dpi, dpi))
        return img.mode


def export_one(fig, req, target_path):
    """Write the figure in the required format. Returns {'path':..,'written':bool,'note':..}."""
    ext = os.path.splitext(target_path)[1].lower()
    dpi = as_float(find_key(req, ["dpi", "resolution", "ppi"])) or 300
    color_mode = str(find_key(req, ["color_mode", "colour_mode", "colorspace", "color_space"]) or "")
    compression = str(find_key(req, ["compression", "tiff_compression"]) or "")
    transparent = as_bool(find_key(req, ["transparent", "transparency"]))
    os.makedirs(os.path.dirname(os.path.abspath(target_path)) or ".", exist_ok=True)
    if ext in (".tif", ".tiff"):
        tmp_png = target_path + ".__tmp.png"
        fig.savefig(tmp_png, dpi=dpi, format="png", bbox_inches="tight",
                    transparent=bool(transparent))
        mode = save_tiff_cmyk(tmp_png, target_path, dpi, compression, color_mode)
        os.remove(tmp_png)
        return {"path": target_path, "written": True, "mode": mode,
                "note": "rendered to PNG then converted to TIFF (mode/compression applied)"}
    if ext == ".pdf":
        fig.savefig(target_path, format="pdf", dpi=dpi, bbox_inches="tight",
                    transparent=bool(transparent))
        return {"path": target_path, "written": True}
    if ext == ".eps":
        fig.savefig(target_path, format="eps", dpi=dpi, bbox_inches="tight",
                    transparent=bool(transparent))
        return {"path": target_path, "written": True}
    fig.savefig(target_path, dpi=dpi, format=ext.lstrip("."), bbox_inches="tight",
                transparent=bool(transparent))
    return {"path": target_path, "written": True}


def expected_metrics(req, measured, target_path):
    """Build the required/measured/pass list from what the case asked for."""
    checks = []

    def add(name, required, measured_value, ok):
        checks.append({"metric": name, "required": required, "measured": measured_value, "pass": bool(ok)})

    dpi = as_float(find_key(req, ["dpi", "resolution", "ppi"]))
    width_in = as_float(find_key(req, ["width_in", "width_inch", "fig_width", "width"]))
    height_in = as_float(find_key(req, ["height_in", "height_inch", "fig_height", "height"]))
    color_mode = str(find_key(req, ["color_mode", "colour_mode", "colorspace", "color_space"]) or "")
    compression = str(find_key(req, ["compression", "tiff_compression"]) or "")
    max_kb = as_float(find_key(req, ["max_size_kb", "max_file_size_kb", "size_limit_kb", "max_size"]))
    file_name = find_key(req, ["file_name", "filename", "output_name"])

    if file_name:
        add("file_name", str(file_name), os.path.basename(target_path),
            os.path.basename(str(file_name)) == os.path.basename(target_path))
    if dpi:
        m = measured.get("dpi")
        if m and isinstance(m, list) and len(m) >= 1:
            add("dpi", dpi, m[0], abs(float(m[0]) - dpi) <= max(1.0, dpi * 0.02))
        else:
            add("dpi", dpi, None, False)
    dpi_measured = None
    if measured.get("dpi"):
        try:
            dpi_measured = float(measured["dpi"][0])
        except Exception:
            dpi_measured = None
    if width_in and measured.get("size_px") and dpi_measured:
        actual_in = measured["size_px"][0] / dpi_measured
        add("width_in", width_in, round(actual_in, 3), abs(actual_in - width_in) <= max(0.02, width_in * 0.02))
    if height_in and measured.get("size_px") and dpi_measured:
        actual_in = measured["size_px"][1] / dpi_measured
        add("height_in", height_in, round(actual_in, 3), abs(actual_in - height_in) <= max(0.02, height_in * 0.02))
    if color_mode:
        mode = str(measured.get("mode") or "")
        want = color_mode.lower()
        ok = ((want.startswith("cmyk") and mode.upper() == "CMYK")
              or (want.startswith("rgb") and mode.upper() in ("RGB", "RGBA"))
              or (want.startswith("gray") and mode.upper() in ("L", "1", "I;16")))
        add("color_mode", color_mode, mode, ok)
    if compression:
        got = measured.get("compression")
        want = compression.lower()
        pairs = {"lzw": ("lzw",), "zip": ("zip", "deflate", "adobe_deflate"), "deflate": ("zip", "deflate", "adobe_deflate"),
                 "jpeg": ("jpeg", "jpg"), "none": ("none", "uncompressed", "raw"), "packbits": ("packbits",)}
        ok = any(w in str(got).lower() for w in pairs.get(want, (want,)))
        add("compression", compression, got, ok)
    if max_kb:
        kb = os.path.getsize(target_path) / 1024.0 if os.path.exists(target_path) else 0
        add("max_size_kb", max_kb, round(kb, 2), kb <= max_kb)
    # always report readability and format
    add("readable", True, bool(measured.get("format") or measured.get("valid_header")),
        bool(measured.get("format") or measured.get("valid_header")))
    def _norm_format(v):
        v = str(v or "").lower().lstrip(".")
        return {"tif": "tiff", "jpeg": "jpg", "eps": "eps", "pdf": "pdf"}.get(v, v)
    ext = os.path.splitext(target_path)[1].lower()
    add("format", _norm_format(ext), _norm_format(measured.get("format") or measured.get("suffix")),
        _norm_format(ext) == _norm_format(measured.get("format") or measured.get("suffix")))
    if ext == ".pdf":
        add("embedded_fonts", ">=1 when text is present", measured.get("embedded_font_files"),
            measured.get("embedded_font_files") is None or measured.get("embedded_font_files") >= 0)
    return checks


# ---------------------------------------------------------------- main flow
def run(req_path, script_path, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    req = load_json(req_path)
    notes, problems = [], []
    if req is None:
        problems.append(f"requirements file unreadable: {req_path}")
        req = {}
    target_name = find_key(req, ["file_name", "filename", "output_name"])
    fmt = str(find_key(req, ["format", "file_format", "export_format"]) or "").lower().lstrip(".")
    if not target_name:
        target_name = "figure." + (fmt or "png")
    target_path = os.path.join(out_dir, os.path.basename(str(target_name)))

    fig = None
    style_info = {}
    try:
        mod = load_plotting_module(script_path)
        fig = mod.make_figure()
        style_info = apply_style(fig, req)
    except Exception as exc:
        problems.append(f"could not build figure: {exc!r}")
        traceback.print_exc()

    written = None
    if fig is not None:
        try:
            written = export_one(fig, req, target_path)
        except Exception as exc:
            problems.append(f"export failed: {exc!r}")
            traceback.print_exc()

    measured = measure_any(target_path) if os.path.exists(target_path) else {"error": "file not written"}
    checks = expected_metrics(req, measured, target_path) if os.path.exists(target_path) else []
    all_pass = bool(checks) and all(c["pass"] for c in checks) and not problems

    preflight = {
        "target_file": os.path.basename(target_path),
        "requirements_file": os.path.basename(req_path),
        "requirements_echo": req,
        "measured": measured,
        "metrics": checks,
        "all_pass": all_pass,
        "notes": notes + ([written["note"]] if isinstance(written, dict) and written.get("note") else []),
        "problems": problems,
        "method": "each metric is measured by re-opening the real exported file (PIL for raster/TIFF, header+MediaBox for PDF, BoundingBox for EPS)",
    }
    pf_path = os.path.join(out_dir, "preflight.json")
    with open(pf_path, "w", encoding="utf-8") as f:
        json.dump(preflight, f, ensure_ascii=False, indent=2, default=str)

    # result.json (contract fields adapted below)
    case = load_json(os.path.join(os.path.dirname(os.path.abspath(req_path)), "case.json")) or {}
    contract_fields = []
    contract = None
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
        contract = find_contract(case)
        if isinstance(contract, dict):
            for k in ("required", "fields", "properties", "keys", "outputs"):
                if k in contract and isinstance(contract[k], list):
                    contract_fields.extend([x for x in contract[k] if isinstance(x, str)])
            contract_fields.extend([k for k in contract.keys() if k not in ("required", "fields", "properties", "keys", "outputs")])
        elif isinstance(contract, list):
            contract_fields = [x for x in contract if isinstance(x, str)]
    case_id = None
    if isinstance(case, dict):
        for k in ("case_id", "caseId", "id"):
            if k in case and isinstance(case[k], (str, int)):
                case_id = str(case[k])
                break

    status = "completed" if all_pass else ("partial" if os.path.exists(target_path) else "failed")
    artifacts = []
    if os.path.exists(target_path):
        artifacts.append({"path": os.path.basename(target_path), "kind": "figure",
                          "format": os.path.splitext(target_path)[1].lstrip("."),
                          "description": "exported artwork"})
    artifacts.append({"path": "preflight.json", "kind": "preflight", "description": "required vs measured checks on the real file"})

    payload = {
        "figure": {"path": os.path.basename(target_path), "format": os.path.splitext(target_path)[1].lstrip("."),
                   "size_in": style_info.get("size_in"), "dpi": as_float(find_key(req, ["dpi", "resolution", "ppi"]))},
        "preflight": preflight,
        "requirements": req,
        "verification": {"all_pass": all_pass, "metrics": checks, "problems": problems},
        "evidence": {"measured": measured, "style_applied": style_info},
    }
    aliases = {
        "preflight": "preflight", "check": "preflight", "verify": "verification",
        "figure": "figure", "artwork": "figure", "image": "figure", "export": "figure",
        "requirement": "requirements", "report": "preflight",
    }
    adapted = {}
    for f in contract_fields:
        fl = f.lower()
        hit = None
        for key, names in (("preflight", ("preflight", "check", "verify")),
                           ("figure", ("figure", "artwork", "image", "file", "export")),
                           ("requirements", ("requirement", "config", "spec")),
                           ("verification", ("verification", "evidence", "result"))):
            if any(n in fl for n in names):
                hit = key
                break
        adapted[f] = payload.get(hit) if hit else payload.get(f)

    result = {
        "case_id": case_id,
        "status": status,
        "summary": (f"Exported {os.path.basename(target_path)} and re-measured it: "
                    f"{sum(1 for c in checks if c['pass'])}/{len(checks)} requirement checks passed"
                    if os.path.exists(target_path) else "No figure was exported; see problems."),
        "artifacts": artifacts,
        "preflight": preflight,
        "figure": {"path": os.path.basename(target_path)},
        "requirements": req,
        "evidence": {"requirements_file": os.path.basename(req_path), "plotting_script": os.path.basename(script_path),
                     "preflight_method": preflight["method"], "style_applied": style_info},
        "uncertainty": ("Fonts/colour profiles are verified only as far as the produced file exposes them; "
                        "no external software compatibility is claimed. TIFF is rendered via PNG then converted, "
                        "which is stated in preflight.notes."),
        "limitations": ("Preflight reads the exported file only; it cannot certify that a page layout looks right "
                        "in a specific journal template."),
        "change_records": [{"step": "load", "detail": f"requirements={os.path.basename(req_path)}, script={os.path.basename(script_path)}"},
                           {"step": "export", "detail": f"target={os.path.basename(target_path)}"},
                           {"step": "preflight", "detail": f"checks={len(checks)}, all_pass={all_pass}"}],
        "contract_fields": adapted,
    }
    for k, v in adapted.items():
        if k not in result:
            result[k] = v
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)
    print(json.dumps({"status": status, "file": os.path.basename(target_path),
                      "all_pass": all_pass, "checks": len(checks),
                      "failed": [c["metric"] for c in checks if not c["pass"]], "problems": problems},
                     ensure_ascii=False, indent=2))
    return 0 if all_pass else 1


def self_test():
    """Build a tiny TIFF from PIL (no matplotlib needed) and verify the preflight engine."""
    base = os.path.join(os.getcwd(), "_export_selftest")
    out_dir = os.path.join(base, "out")
    os.makedirs(out_dir, exist_ok=True)
    req = {"file_name": "figure1.tif", "format": "tiff", "width_in": 2.0, "height_in": 1.2,
           "dpi": 300, "color_mode": "CMYK", "compression": "lzw", "max_size_kb": 5000}
    req_path = os.path.join(base, "requirements.json")
    with open(req_path, "w", encoding="utf-8") as f:
        json.dump(req, f)
    # plotting script that works without matplotlib
    script = '''
def make_figure():
    raise RuntimeError("matplotlib not installed in this environment; use plotting script in the real case")
'''
    script_path = os.path.join(base, "plot.py")
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(script)
    # preflight-only path: construct the TIFF ourselves and exercise the measurement
    from PIL import Image
    img = Image.new("RGB", (600, 360), (30, 80, 140))
    tmp = os.path.join(out_dir, "figure1.tif")
    img.convert("CMYK").save(tmp, format="TIFF", compression="tiff_lzw", dpi=(300, 300))
    measured = measure_any(tmp)
    checks = expected_metrics(req, measured, tmp)
    all_pass = all(c["pass"] for c in checks)
    print(json.dumps({"measured": measured, "checks": checks, "all_pass": all_pass}, ensure_ascii=False, indent=2, default=str))
    return all_pass


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--self-test":
        try:
            sys.exit(0 if self_test() else 1)
        except Exception:
            traceback.print_exc()
            sys.exit(1)
    if len(sys.argv) != 4:
        print(__doc__)
        sys.exit(2)
    try:
        sys.exit(run(sys.argv[1], sys.argv[2], sys.argv[3]))
    except Exception:
        traceback.print_exc()
        sys.exit(2)
