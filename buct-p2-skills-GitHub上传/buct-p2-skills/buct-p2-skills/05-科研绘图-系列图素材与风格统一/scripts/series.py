"""G01. Keep the source scene immutable except for explicit style and image slots."""
import argparse
import base64
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter

XL = "{http://www.w3.org/1999/xlink}href"
ET.register_namespace("", "http://www.w3.org/2000/svg")
ET.register_namespace("xlink", XL[1:-5])
PROPS = {"fill", "stroke", "stroke-width", "font-size", "font-family",
         "font-weight", "stroke-linecap", "stroke-linejoin", "color"}
TAGS = {"text", "tspan", "path", "rect", "ellipse", "circle", "line", "polygon", "polyline"}


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def save(p, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def local(root, name):
    p = (root / name).resolve()
    if not p.is_relative_to(root.resolve()):
        raise ValueError("outside input: " + name)
    return p


def tag(e):
    return e.tag.split("}")[-1]


def svg(data):
    if b"<!ENTITY" in data:
        raise ValueError("entity declaration")
    root = ET.fromstring(data)
    if tag(root) != "svg":
        raise ValueError("not svg")
    return root


def contract(spec):
    if isinstance(spec, list):
        result = {}
        for x in spec:
            if isinstance(x, str):
                result[x] = {}
            elif isinstance(x, dict):
                k = x.get("name") or x.get("field") or x.get("key")
                if k:
                    result[k] = x
                else:
                    result.update(contract(x))
        return result
    if not isinstance(spec, dict):
        raise ValueError("invalid contract")
    groups = ("required", "properties", "fields", "output_fields", "required_fields")
    if any(k in spec for k in groups):
        result = {}
        for k in groups:
            if isinstance(spec.get(k), (dict, list)):
                result.update(contract(spec[k]))
        return result
    return {k: v if isinstance(v, dict) else {} for k, v in spec.items()}


def validate(value, schema, path):
    types = {"array": list, "string": str, "object": dict, "integer": int,
             "number": (int, float), "boolean": bool, "null": type(None)}
    t = schema.get("type")
    if value is None or (isinstance(t, str) and t in types and
                         (not isinstance(value, types[t]) or
                          (type(value) is bool and t in ("integer", "number")))):
        return [path + " missing or wrong type"]
    if "enum" in schema and value not in schema["enum"]:
        return [path + " enum"]
    errors = []
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(path + " minItems")
        for i, x in enumerate(value):
            if isinstance(schema.get("items"), dict):
                errors.extend(validate(x, schema["items"], f"{path}[{i}]"))
    if isinstance(value, dict):
        for k in schema.get("required", []) if isinstance(schema.get("required"), list) else []:
            if k not in value:
                errors.append(path + "." + k)
        for k, sub in schema.get("properties", {}).items():
            if k in value and isinstance(sub, dict):
                errors.extend(validate(value[k], sub, path + "." + k))
    return errors


def probe(src, case, out):
    files = []
    for p in sorted(src.rglob("*")):
        if not p.is_file() or not p.resolve().is_relative_to(src.resolve()):
            continue
        entry = {"path": p.relative_to(src).as_posix(), "bytes": p.stat().st_size}
        try:
            if p.suffix.lower() == ".svg":
                root = svg(p.read_bytes())
                entry["canvas"] = root.attrib
                entry["elements"] = [
                    [tag(e), e.get("id"), e.get("data-stage"), e.get("class"),
                     "".join(e.itertext()) if tag(e) == "text" else "",
                     {k: v for k, v in e.items() if k in PROPS or k == "style"}]
                    for e in root.iter() if tag(e) in TAGS | {"image", "g", "use"}]
            elif p.name == "task.md":
                entry["instructions"] = p.read_text(encoding="utf-8-sig")
        except Exception as exc:
            entry["error"] = str(exc)
        files.append(entry)
    for task in (Path("task.md"), Path("/app/work/task.md"), Path("/app/task.md")):
        if task.is_file() and not any("instructions" in f for f in files):
            files.append(dict(path=str(task), instructions=task.read_text(encoding="utf-8-sig", errors="replace")))
    report = dict(case=case, files=files, fields=list(contract(case.get("output_contract", case.get("output_fields", {})))),
                  tools={k: shutil.which(k) for k in ("resvg", "rsvg-convert", "inkscape", "fc-match")})
    save(out / "probe.json", report)
    print(json.dumps(report, ensure_ascii=False)[:4000])


def style(e, props):
    if tag(e) not in TAGS:
        raise ValueError("style needs a leaf selector")
    if re.search(r"url\([^)]*;|/\*|!important", e.get("style", ""), re.I):
        raise ValueError("complex inline CSS needs review")
    parts = [s for s in e.get("style", "").split(";") if s.strip()]
    for k, v in props.items():
        if k not in PROPS or re.search(r"[;{}]|url\s*\(", str(v), re.I):
            raise ValueError("unsupported property " + k)
        if k.startswith("font") and tag(e) not in ("text", "tspan"):
            raise ValueError("font on non-text")
        parts = [s for s in parts if s.partition(":")[0].strip() != k]
        e.set(k, str(v))
        parts.append(k + ":" + str(v))
    if props:
        e.set("style", ";".join(parts))


def match(e, key):
    if key.startswith("#"):
        return e.get("id") == key[1:]
    if key.startswith("."):
        return key[1:] in e.get("class", "").split()
    return key in (e.get("data-stage"), e.get("data-role"), e.get("id")) or key == "@" + tag(e)


def fingerprint(root, allowed):
    rows = []
    for i, e in enumerate(root.iter()):
        skip = allowed.get(i, set())
        rows.append([e.tag, sorted((k, v) for k, v in e.items() if k not in skip), e.text, e.tail])
    return digest(json.dumps(rows, ensure_ascii=False).encode())


def asset(p):
    data = p.read_bytes()
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif data.startswith(b"\xff\xd8"):
        mime = "image/jpeg"
    else:
        icon = svg(data)
        if any(tag(e) in ("script", "foreignObject", "image") for e in icon.iter()):
            raise ValueError("non-standalone icon")
        mime = "image/svg+xml"
    return "data:" + mime + ";base64," + base64.b64encode(data).decode(), digest(data)


def preview(path, warn):
    png = path.with_suffix(".png")
    failures = []
    commands = [["resvg", str(path), str(png)], ["rsvg-convert", "-o", str(png), str(path)],
                ["inkscape", str(path), "--export-filename=" + str(png)]]
    for cmd in commands + [None, []]:
        if cmd and not shutil.which(cmd[0]):
            continue
        try:
            png.unlink(missing_ok=True)
            if cmd:
                subprocess.run(cmd, timeout=30, check=True, capture_output=True)
                method = cmd[0]
            elif cmd is None:
                import cairosvg
                cairosvg.svg2png(bytestring=path.read_bytes(), write_to=str(png))
                method = "cairosvg"
            else:
                from simple_preview import draw
                draw(svg(path.read_bytes()), png)
                method = "Pillow approximate"
            raw = png.read_bytes()
            if not raw.startswith(b"\x89PNG\r\n\x1a\n") or b"IEND" not in raw[-12:]:
                raise ValueError("invalid preview")
            if cmd == []:
                warn("approximate preview, check fonts and shapes")
            return png.name, method
        except Exception as exc:
            failures.append(str(exc)[:130])
    png.unlink(missing_ok=True)
    warn("preview failed: " + ", ".join(failures))
    return None, None


def process(src, out, fig, config, warnings):
    name = fig["file"]
    stem = fig.get("output", Path(name).stem)
    if not re.fullmatch(r"[\w.-]+", stem) or stem in (".", ".."):
        raise ValueError("bad output stem")
    path = out / (stem + ".svg")
    data = local(src, name).read_bytes()
    root = svg(data)
    original = svg(data)
    changes, labels, instances, allowed = [], [], [], {}
    counts = Counter()
    rules = config["rules"]
    slots = fig.get("slots", {})
    ids = Counter(e.get("id") for e in root.iter() if e.get("id"))

    def warn(msg):
        warnings.append(name + ": " + msg)

    if max(ids.values(), default=0) > 1:
        raise ValueError("duplicate id")
    if any(tag(e) in ("style", "use", "textPath") for e in root.iter()):
        warn("review CSS, use or textPath inheritance")
    protected = set()
    for group in root.iter():
        if tag(group) in ("defs", "symbol", "marker", "clipPath", "mask", "pattern") or group.get("id") in fig.get("protect", []):
            protected.update(group.iter())
    for i, e in enumerate(root.iter()):
        key = e.get("id") or f"index:{i}"
        if tag(e) in ("script", "foreignObject"):
            raise ValueError("non-static svg")
        if tag(e) == "text":
            labels.append([name, key, "".join(e.itertext()), e.get("x"), e.get("y")])
        if e in protected:
            continue
        selected = [slots[key]] if key in slots else [k for k in rules if match(e, k)]
        props, icon = {}, None
        before = dict(e.attrib)
        for k in selected:
            rule = rules[k]
            counts[k] += 1
            for prop, v in rule.get("style", {}).items():
                if prop in props and props[prop] != v:
                    raise ValueError(key + " conflicting " + prop)
                props[prop] = v
            if rule.get("asset"):
                if icon:
                    raise ValueError(key + " ambiguous icon")
                icon = rule["asset"]
        if props:
            style(e, props)
            allowed[i] = set(props) | {"style"}
        sha = None
        if icon:
            if tag(e) != "image":
                raise ValueError(key + " requires existing image slot")
            try:
                uri, sha = asset(local(src, icon))
                e.set(XL, uri)
                if "href" in e.attrib:
                    e.set("href", uri)
                allowed.setdefault(i, set()).update(("href", XL))
            except Exception as exc:
                warn(key + " missing/invalid asset " + str(exc))
        href = e.get("href", e.get(XL, ""))
        if tag(e) == "image" and not href.startswith("data:"):
            warn(key + " unresolved image " + href[:100])
        if selected:
            instances.append(dict(id=key, index=i, roles=selected, asset=icon, sha256=sha, style=props))
        if before != e.attrib:
            changes.append(dict(figure=name, id=key, index=i, before=before, after=dict(e.attrib)))
    expected = fig.get("counts", {})
    for uid in fig.get("protect", []):
        if uid not in ids:
            warn("unknown protected id " + uid)
    for k, n in expected.items():
        if counts[k] != n:
            warn(f"{k} count {counts[k]} expected {n}")
    for k in slots:
        if not any(item["id"] == k for item in instances):
            warn("unmatched slot " + k)
    if not instances:
        warn("no targets")
    raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    sig = fingerprint(original, allowed)
    if fingerprint(svg(raw), allowed) != sig:
        raise ValueError("protected content changed")
    path.write_bytes(raw)
    if any(e.get("href", e.get(XL, "")).strip() and
           not e.get("href", e.get(XL, "")).startswith(("data:", "#")) for e in root.iter()):
        png, method = None, None
        warn("external link, preview skipped")
    else:
        png, method = preview(path, warn)
    record = dict(source=name, source_sha256=digest(data), svg=path.name, png=png,
                  renderer=method, protected_sha256=sig, counts=dict(counts), instances=instances)
    return record, labels, changes


def plan(src, case, override):
    cfg = {}
    for candidate in ("style_config.json", "asset_mapping.json", "series.json"):
        if (src / candidate).is_file():
            cfg.update(read(local(src, candidate)))
    cfg.update(case)
    if override:
        custom = read(override)
        if "rules" in custom:
            for key in ("styles", "asset_mapping"):
                cfg.pop(key, None)
        cfg.update(custom)
    rules = dict(cfg.get("rules", {}))
    for k, v in cfg.get("styles", {}).items():
        rules.setdefault(k, {})["style"] = v
    for k, v in cfg.get("asset_mapping", {}).items():
        rules.setdefault(k, {})["asset"] = v
    figs = cfg.get("figures", cfg.get("drafts"))
    auto = figs is None
    if auto:
        assets = {r.get("asset") for r in rules.values()}
        figs = [p.relative_to(src).as_posix() for p in sorted(src.rglob("*.svg"))
                if p.relative_to(src).as_posix() not in assets and
                not re.search(r"(^|/)(assets?|icons?|references?|refs?|参考|素材)(/|[_.-])", p.relative_to(src).as_posix(), re.I)]
    figures = [dict(file=f) if isinstance(f, str) else dict(f, file=f.get("file") or f.get("path") or f.get("source")) for f in figs]
    return dict(rules=rules, figures=figures, bindings=cfg.get("bindings", {}),
                evidence=cfg.get("evidence", {})), auto


def run(src, case, out, override):
    warnings, records, changes, labels = [], [], [], []
    try:
        cfg, auto = plan(src, case, override)
        if auto:
            warnings.append("inferred drafts, confirm list")
        if not case.get("case_id") and case.get("case_id") != 0:
            warnings.append("missing case_id")
        if not any(p.is_file() for p in (src / "task.md", Path("task.md"), Path("/app/work/task.md"), Path("/app/task.md"))):
            warnings.append("task.md unavailable")
        names = set()
        for fig in cfg["figures"]:
            try:
                stem = fig.get("output", Path(fig["file"]).stem).casefold()
                if stem in names:
                    raise ValueError("duplicate output")
                names.add(stem)
                record, rows, edits = process(src, out, fig, cfg, warnings)
                records.append(record)
                labels.extend(rows)
                changes.extend(edits)
            except Exception as exc:
                warnings.append(str(fig)[:120] + ": " + str(exc))
        for k, rule in cfg["rules"].items():
            if not any(k in r["counts"] for r in records):
                warnings.append("unused rule " + k)
            font = rule.get("style", {}).get("font-family")
            if font and shutil.which("fc-match"):
                found = subprocess.check_output(["fc-match", "-f", "%{family}", font], timeout=5).decode()
                if font.split(",")[0].strip(" '\"").lower() not in found.lower():
                    warnings.append(font + " may substitute " + found)
            elif font:
                warnings.append("font unverified " + font)
    except Exception as exc:
        warnings.append("plan: " + str(exc))
        cfg = dict(rules={}, figures=[], bindings={}, evidence={})
    if not records:
        warnings.append("no usable figures")
    save(out / "style_config.json", cfg)
    save(out / "asset_mapping.json", dict(asset_mapping={k: v["asset"] for k, v in cfg["rules"].items()
                                                         if isinstance(v, dict) and v.get("asset")}, figures_used=records))
    with (out / "labels.csv").open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([["figure", "id", "text", "x", "y"], *labels])
    svgs = [r["svg"] for r in records]
    pngs = [r["png"] for r in records if r["png"]]
    result = dict(case_id=case.get("case_id"), figures=records, svg_files=svgs, png_files=pngs,
                  evidence=cfg["evidence"],
                  style_config="style_config.json", asset_mapping="asset_mapping.json", labels="labels.csv",
                  change_records=changes, uncertainty=warnings, status="partial" if records else "failed",
                  limitations=["No automatic semantic, glyph coverage or overlap certification."])
    pool = dict(result, files=svgs + pngs, rules=cfg["rules"], mapping=read(out / "asset_mapping.json"),
                figure_count=len(records), evidence=cfg["evidence"])
    aliases = dict(previews="png_files", png_previews="png_files", editable_svgs="svg_files",
                   unified_figures="figures", output_files="files", style_config_path="style_config",
                   asset_map="asset_mapping", asset_mapping_path="asset_mapping", label_checklist="labels")
    fields = contract(case.get("output_contract", case.get("output_fields", {})))
    for k, schema in fields.items():
        key = cfg["bindings"].get(k, aliases.get(k, k))
        if k in ("case_id", "status", "limitations", "uncertainty", "change_records"):
            continue
        if key in ("style_config", "asset_mapping") and schema.get("type") == "object":
            key = "rules" if key == "style_config" else "mapping"
        result[k] = pool.get(key, cfg["evidence"].get(key))
        if result[k] is None:
            warnings.append("unmapped field " + k)
    if not warnings:
        result["status"] = "success"
    errors = [msg for k, schema in fields.items() for msg in validate(result.get(k), schema, k)]
    if errors:
        warnings.extend(errors)
        if records:
            result["status"] = "partial"
    files = svgs + pngs + ["labels.csv", "style_config.json", "asset_mapping.json"]
    result["checksums"] = {p: digest((out / p).read_bytes()) for p in files}
    save(out / "result.json", result)
    print(result["status"], len(records), warnings)


def check(src, case, out):
    r = read(out / "result.json")
    errors = []
    if r["case_id"] is None or r["case_id"] != case.get("case_id"):
        errors.append("case_id")
    for k, schema in contract(case.get("output_contract", case.get("output_fields", {}))).items():
        errors.extend(validate(r.get(k), schema, k))
    for p, sha in r["checksums"].items():
        if digest(local(out, p).read_bytes()) != sha:
            errors.append(p)
    for rec in read(out / "asset_mapping.json")["figures_used"]:
        source = local(src, rec["source"]).read_bytes()
        before = svg(source)
        after = svg(local(out, rec["svg"]).read_bytes())
        nodes = list(after.iter())
        allowed = {}
        counts = Counter()
        for item in rec["instances"]:
            i = item["index"]
            e = nodes[i]
            props = item["style"]
            counts.update(item["roles"])
            allowed[i] = set(props) | ({"style"} if props else set())
            for k, v in props.items():
                if e.get(k) != str(v):
                    errors.append(item["id"] + " style")
            if item["sha256"]:
                allowed[i].update(("href", XL))
                uri, sha = asset(local(src, item["asset"]))
                if sha != item["sha256"] or e.get(XL) != uri or e.get("href", uri) != uri:
                    errors.append(item["id"] + " icon")
        if (dict(counts) != rec["counts"] or digest(source) != rec["source_sha256"] or
                fingerprint(before, allowed) != rec["protected_sha256"] or
                fingerprint(after, allowed) != rec["protected_sha256"]):
            errors.append(rec["svg"] + " source or geometry")
    print("check", r["status"], errors or "contract and integrity OK", r["uncertainty"])
    return 1 if errors else (2 if r["status"] == "failed" else 0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", nargs="?", choices=["probe", "run", "check"])
    parser.add_argument("--input", type=Path, default=os.getenv("SERIES_INPUT", "/input"))
    parser.add_argument("--output", type=Path, default=os.getenv("SERIES_OUTPUT", "/app/output"))
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--self-test", action="store_true")
    a = parser.parse_args()
    if a.self_test:
        for spec in [{"required": ["a"]}, {"properties": {"a": {"type": "string"}}},
                     {"fields": [{"name": "a"}]}, ["a"], {"output_fields": ["a"]}]:
            assert list(contract(spec)) == ["a"]
        root = svg(b'<svg><text x="2" style="fill:red">A</text></svg>')
        sig = fingerprint(root, {1: {"style", "fill"}})
        style(root[0], {"fill": "blue"})
        assert fingerprint(root, {1: {"style", "fill"}}) == sig
        root[0].set("x", "3")
        assert fingerprint(root, {1: {"style", "fill"}}) != sig
        print("self-test OK")
        return
    if not a.action:
        parser.error("action required")
    src, out = a.input.resolve(), a.output.resolve()
    if out.is_relative_to(src):
        parser.error("use a separate output folder")
    out.mkdir(parents=True, exist_ok=True)
    try:
        case = read(local(src, "case.json"))
    except (OSError, ValueError) as exc:
        case = {"input_error": str(exc)}
        print(case)
    if a.action == "probe":
        probe(src, case, out)
    elif a.action == "run":
        run(src, case, out, a.plan)
    else:
        return check(src, case, out)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(type(exc).__name__, str(exc), file=sys.stderr)
        sys.exit(2)
