"""core.py - shared utilities for the academic-slides skill.

Responsibilities
----------------
* deterministic file / JSON / hashing helpers
* input discovery (task text, case contract, decks, templates, materials)
* material text extraction with locators (PDF / DOCX / PPTX / XLSX / CSV / text)
* requirement parsing (slide count, audience, duration, language, output name)
* output_contract normalisation (all five common shapes + nesting)
* result.json assembly helpers

No network access. No third-party import at module import time except the
standard library; optional extractors are imported lazily and degrade loudly
inside the returned warnings list.
"""

import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import zipfile
from pathlib import Path

SKILL_NAME = "academic-slides"
SKILL_VERSION = "1.0.0"
RESULT_SCHEMA = "academic-slides/result/1.0"

DECK_SUFFIXES = {".pptx", ".pptm", ".ppsx"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".emf", ".wmf"}
TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".tex", ".rst", ".html", ".htm"}
DATA_SUFFIXES = {".csv", ".tsv", ".xlsx", ".xlsm", ".json"}
PAPER_SUFFIXES = {".pdf", ".docx"}
MATERIAL_SUFFIXES = TEXT_SUFFIXES | DATA_SUFFIXES | PAPER_SUFFIXES | IMAGE_SUFFIXES | DECK_SUFFIXES

TASK_NAME_RE = re.compile(
    r"(^|/)(task|prompt|brief|instructions?|requirements?|assignment|request|edit[_-]?instructions?)"
    r"([._-].*)?\.(md|markdown|txt|rst|json)$",
    re.I,
)
TEMPLATE_HINT_RE = re.compile(r"(template|模板|theme|主题|master|母版|layout|版式)", re.I)
DECK_HINT_RE = re.compile(r"(deck|slide|start|draft|input|source|original|初稿|原稿|起始|汇报|演示|课件)", re.I)
MATERIAL_HINT_RE = re.compile(r"(paper|article|manuscript|report|data|figure|table|论文|文献|材料|数据|图|表)", re.I)


# ---------------------------------------------------------------------------
# basic helpers
# ---------------------------------------------------------------------------

def log(msg):
    print(str(msg), flush=True)


def warn(msg):
    print("WARN: " + str(msg), flush=True)


def ensure_dir(path):
    Path(path).mkdir(parents=True, exist_ok=True)
    return Path(path)


def read_text_safe(path, max_bytes=4_000_000):
    """Read a text file with a small encoding ladder. Never raises for I/O."""
    p = Path(path)
    try:
        raw = p.read_bytes()[:max_bytes]
    except Exception as exc:  # noqa: BLE001
        return "", "read failed: %s" % exc
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    for enc in ("utf-8", "gb18030", "utf-16", "latin-1"):
        try:
            return raw.decode(enc), ""
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "decoded with replacement characters"


def load_json_safe(path):
    text, err = read_text_safe(path)
    if err and not text:
        return None, err
    try:
        return json.loads(text), ""
    except Exception as exc:  # noqa: BLE001
        return None, "invalid json: %s" % exc


def json_dumps(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, default=str)


def write_text(path, text):
    p = Path(path)
    ensure_dir(p.parent)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(str(text), encoding="utf-8", newline="\n")
    os.replace(str(tmp), str(p))
    return p


def write_json(path, obj):
    return write_text(path, json_dumps(obj) + "\n")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_text(text):
    return sha256_bytes(str(text).encode("utf-8"))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def stable_id(obj, length=16):
    if not isinstance(obj, str):
        obj = json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)
    return sha256_text(obj)[:length]


def rel_to(path, root):
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except Exception:  # noqa: BLE001
        return Path(path).name


def clean_filename(name, fallback="presentation.pptx"):
    name = (name or "").strip().strip('"\'“”「」')
    name = name.replace("\\", "/").split("/")[-1]
    name = re.sub(r"[<>:\"|?*\x00-\x1f]", "_", name)
    if not name:
        return fallback
    if not name.lower().endswith(".pptx"):
        name += ".pptx"
    return name


def truncate(text, max_chars, ellipsis="…"):
    text = str(text or "")
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    cut = text[: max_chars - len(ellipsis)]
    # prefer a clause boundary near the end
    for sep in ("；", "。", ";", "，", ",", " "):
        pos = cut.rfind(sep)
        if pos >= int(max_chars * 0.55):
            cut = cut[:pos]
            break
    return cut.rstrip() + ellipsis


def norm_text(text):
    """Whitespace-insensitive comparison form (guards only, not for output)."""
    text = unicodedata.normalize("NFKC", str(text or ""))
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\n+", "\n", text)
    return text.strip()


def one_line(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def guess_lang(text):
    sample = str(text or "")[:4000]
    cjk = len(re.findall(r"[\u3400-\u9fff]", sample))
    latin = len(re.findall(r"[A-Za-z]", sample))
    if cjk == 0 and latin == 0:
        return "zh"
    return "zh" if cjk >= max(8, latin * 0.15) else "en"


def split_sentences(text, max_len=600):
    """Multilingual sentence splitter that protects common decimal/abbrev cases."""
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"-\n(?=[a-z])", "", text)  # de-hyphenate PDF line breaks
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    # protect decimals / common abbreviations
    protected = text
    protected = re.sub(r"(?<=\d)\.(?=\d)", "␟", protected)
    for abbr in ("et al", "e.g", "i.e", "Fig", "Figs", "Dr", "Prof", "vs", "cf", "No"):
        protected = re.sub(r"\b%s\." % re.escape(abbr), abbr + "␟", protected)
    parts = re.split(r"(?<=[。！？!?；;])|(?<=[.])\s+(?=[A-Z0-9\u4e00-\u9fff])", protected)
    out = []
    for part in parts:
        part = part.replace("␟", ".").strip(" \t\n")
        if not part:
            continue
        if len(part) > max_len:
            # split very long run-ons at Chinese commas / semicolons
            chunks = re.split(r"(?<=[，,、；;])", part)
            buf = ""
            for chunk in chunks:
                if len(buf) + len(chunk) <= max_len:
                    buf += chunk
                else:
                    if buf.strip():
                        out.append(buf.strip())
                    buf = chunk
            if buf.strip():
                out.append(buf.strip())
        else:
            out.append(part)
    return [s for s in out if len(one_line(s)) >= 4]


def words(text):
    text = str(text or "")
    latin = re.findall(r"[A-Za-z][A-Za-z0-9_\-]{1,}", text.lower())
    cjk = re.findall(r"[\u3400-\u9fff]", text)
    bigrams = ["".join(cjk[i:i + 2]) for i in range(max(0, len(cjk) - 1))]
    return latin + cjk + bigrams


def jaccard(a, b):
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / float(len(sa | sb))


def run_cmd(cmd, timeout=60, cwd=None, env=None):
    """Run a command without a shell. Returns (code, stdout, stderr)."""
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            shell=False,
        )
        return (
            proc.returncode,
            proc.stdout.decode("utf-8", "replace"),
            proc.stderr.decode("utf-8", "replace"),
        )
    except FileNotFoundError:
        return 127, "", "not found: %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "", "timeout after %ss: %s" % (timeout, cmd[0])
    except Exception as exc:  # noqa: BLE001
        return 1, "", "%s: %s" % (type(exc).__name__, exc)


def which(name):
    return shutil.which(name) or ""


# ---------------------------------------------------------------------------
# input discovery
# ---------------------------------------------------------------------------

def _walk_files(root, max_files=600, max_depth=6):
    root = Path(root)
    found = []
    if not root.exists():
        return found
    for dirpath, dirnames, filenames in os.walk(str(root)):
        rel_dir = Path(dirpath).relative_to(root)
        depth = len(rel_dir.parts)
        if depth >= max_depth:
            dirnames[:] = []
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in {"__MACOSX"})
        for name in sorted(filenames):
            if name.startswith(".") or name.endswith((".tmp", ".pyc")):
                continue
            p = Path(dirpath) / name
            try:
                size = p.stat().st_size
            except OSError:
                size = 0
            found.append({
                "path": p,
                "rel": p.relative_to(root).as_posix(),
                "name": name,
                "suffix": p.suffix.lower(),
                "size": size,
            })
            if len(found) >= max_files:
                return found
    return found


def _pick_case_json(files):
    candidates = [f for f in files if f["suffix"] == ".json" and re.search(r"(case|task|input|problem)", f["name"], re.I)]
    candidates.sort(key=lambda f: (0 if f["rel"].lower() in ("case.json", "input/case.json") else 1,
                                   0 if f["name"].lower() == "case.json" else 1,
                                   len(f["rel"]), f["rel"]))
    for f in candidates:
        data, err = load_json_safe(f["path"])
        if isinstance(data, dict):
            return f, data, err
    # any dict json that looks like a case
    for f in [x for x in files if x["suffix"] == ".json"]:
        data, err = load_json_safe(f["path"])
        if isinstance(data, dict) and any(k in data for k in
                                          ("case_id", "caseId", "task", "output_contract", "outputs")):
            return f, data, err
    return None, {}, ""


def _case_text_fields(case):
    chunks = []
    keys = (
        "task", "task_description", "description", "prompt", "instruction", "instructions",
        "requirements", "brief", "goal", "objective", "notes", "constraints", "rules",
        "source_rules", "uncertainty_rules", "deliverable", "deliverables",
    )
    for key in keys:
        value = case.get(key)
        if isinstance(value, str) and value.strip():
            chunks.append("[case.%s]\n%s" % (key, value.strip()))
        elif isinstance(value, list) and value:
            if all(isinstance(x, str) for x in value):
                chunks.append("[case.%s]\n- " % key + "\n- ".join(value))
    meta = case.get("metadata") or case.get("meta")
    if isinstance(meta, dict):
        for key in ("audience", "duration", "language", "slide_count", "title", "template"):
            if meta.get(key) is not None and not isinstance(meta.get(key), (dict, list)):
                chunks.append("[case.meta.%s] %s" % (key, meta.get(key)))
    return "\n\n".join(chunks)


def _case_edit_payload(case):
    for key in (
        "edits", "edit_instructions", "editInstructions", "operations", "changes",
        "slide_edits", "instructions", "tasks", "steps",
    ):
        value = case.get(key)
        if isinstance(value, (list, dict)) and value:
            return value, key
    return None, ""


def _contract_from_case(case):
    for key in (
        "output_contract", "outputContract", "output_schema", "result_contract",
        "result_schema", "contract", "required_outputs", "output_fields", "expected_output",
    ):
        if key in case and case[key] not in (None, "", [], {}):
            return case[key], key
    # Some cases put the contract shape directly at the top level:
    # {required: [...], properties: {...}} / {fields: [...]} / {type: object, properties: {...}}
    if isinstance(case.get("properties"), dict):
        return case, "case.json:properties"
    if isinstance(case.get("fields"), (list, dict)) and case.get("fields"):
        return case, "case.json:fields"
    if isinstance(case.get("required"), list) and all(isinstance(x, str) for x in case["required"]):
        return case, "case.json:required"
    return None, ""


def discover(input_dir):
    """Discover case files and classify decks/templates/materials deterministically."""
    root = Path(input_dir)
    files = _walk_files(root)
    case_file, case, case_err = _pick_case_json(files)

    # --- task text files (bounded) ----------------------------------------
    task_files = []
    for f in files:
        if f["suffix"] not in (".md", ".markdown", ".txt", ".rst", ".json", ".html", ".htm"):
            continue
        score = 0
        if TASK_NAME_RE.search("/" + f["rel"]):
            score += 5
        if f["name"].lower() in ("task.md", "task.txt", "readme.md", "readme.txt"):
            score += 4
        if re.search(r"(task|prompt|instruct|requirement|说明|任务|要求|指令)", f["rel"], re.I):
            score += 3
        if case_file and f["rel"] == case_file["rel"]:
            score -= 10
        if score > 0:
            task_files.append((score, f))
    task_files.sort(key=lambda x: (-x[0], len(x[1]["rel"]), x[1]["rel"]))
    task_texts = []
    task_sources = []
    for score, f in task_files[:6]:
        text, err = read_text_safe(f["path"], max_bytes=400_000)
        if text.strip():
            task_texts.append("# source: %s\n%s" % (f["rel"], text))
            task_sources.append({"path": f["rel"], "chars": len(text), "warning": err})
    case_text = _case_text_fields(case)
    task_text = "\n\n".join(task_texts + ([case_text] if case_text else []))

    # --- contract ----------------------------------------------------------
    contract = None
    contract_source = ""
    for f in files:
        if re.search(r"(output[_-]?contract|contract|result[_-]?schema|output[_-]?schema)\.json$", f["name"], re.I):
            data, err = load_json_safe(f["path"])
            if isinstance(data, (dict, list)):
                contract, contract_source = data, f["rel"]
                break
    if contract is None:
        value, key = _contract_from_case(case)
        if value is not None:
            contract, contract_source = value, "case.json:%s" % key
    if contract is None:
        # a fenced json block in task.md that looks like a contract
        for block in extract_json_blocks(task_text):
            if isinstance(block, dict) and any(k in block for k in
                                              ("output_contract", "required", "output_fields", "fields", "properties")):
                contract = block.get("output_contract", block)
                contract_source = "task.md:json-block"
                break

    # --- decks / templates -------------------------------------------------
    deck_files = [f for f in files if f["suffix"] in DECK_SUFFIXES]
    explicit_deck = ""
    for key in ("deck", "deck_path", "input_deck", "starting_deck", "source_deck", "presentation"):
        val = case.get(key)
        if isinstance(val, str) and val.strip():
            explicit_deck = val.strip()
            break
        if isinstance(val, dict):
            val2 = val.get("path") or val.get("file")
            if isinstance(val2, str) and val2.strip():
                explicit_deck = val2.strip()
                break
    m = re.search(r"(?:起始稿|起始文件|输入稿|原稿|starting deck|input deck|deck)\s*[:：=]\s*([^\s，,。;；]+\.(?:pptx|pptm|ppsx))", task_text, re.I)
    if not explicit_deck and m:
        explicit_deck = m.group(1)

    def match_rel(rel_hint):
        hint = rel_hint.replace("\\", "/").strip().lstrip("./")
        for f in files:
            if f["rel"] == hint or f["name"] == hint or f["rel"].endswith("/" + hint):
                return f
        return None

    explicit_deck_file = match_rel(explicit_deck) if explicit_deck else None
    template_files = [f for f in deck_files if TEMPLATE_HINT_RE.search(f["rel"])]
    deck_files_no_template = [f for f in deck_files if f not in template_files]
    if explicit_deck_file and explicit_deck_file in deck_files:
        starting_deck = explicit_deck_file
        template_files = [f for f in template_files if f["rel"] != starting_deck["rel"]]
    elif deck_files_no_template:
        # prefer obvious deck names; otherwise the largest non-template deck
        ranked = sorted(
            deck_files_no_template,
            key=lambda f: (
                0 if DECK_HINT_RE.search(f["rel"]) else 1,
                0 if f["size"] > 20_000 else 1,
                -f["size"],
                f["rel"],
            ),
        )
        starting_deck = ranked[0]
    elif deck_files:
        # A lone deck that is explicitly named as a template/theme is a donor,
        # not a starting deck.  Generation should not "edit" its sample pages.
        if template_files:
            starting_deck = None
        else:
            starting_deck = deck_files[0]
    else:
        starting_deck = None

    template = template_files[0] if template_files else None
    # explicit template path in task/case wins
    explicit_template = ""
    for key in ("template", "template_path", "template_file", "pptx_template"):
        val = case.get(key)
        if isinstance(val, str):
            explicit_template = val
        elif isinstance(val, dict):
            explicit_template = val.get("path") or val.get("file") or ""
        if explicit_template:
            break
    m = re.search(r"(?:模板|template)\s*[:：=]\s*([^\s，,。;；]+\.(?:pptx|pptm|ppsx))", task_text, re.I)
    if not explicit_template and m:
        explicit_template = m.group(1)
    if explicit_template:
        f = match_rel(explicit_template)
        if f:
            template = f
    if template and starting_deck and template["rel"] == starting_deck["rel"] and len(deck_files) > 1:
        other = [f for f in deck_files if f["rel"] != template["rel"]]
        if other:
            starting_deck = sorted(other, key=lambda f: (0 if DECK_HINT_RE.search(f["rel"]) else 1, f["rel"]))[0]

    # --- materials ---------------------------------------------------------
    excluded = set()
    for f in (starting_deck, template, case_file):
        if f:
            excluded.add(f["rel"])
    # task/instruction/README/contract files are instructions, not evidence.
    for _, f in task_files:
        excluded.add(f["rel"])
    if contract_source and contract_source.endswith(".json"):
        excluded.add(contract_source.replace("\\", "/"))
    for f in files:
        if f["name"].lower() in ("task.md", "task.txt", "readme.md", "readme.txt",
                                 "instructions.md", "instructions.txt", "prompt.md", "prompt.txt"):
            excluded.add(f["rel"])
        if re.search(r"(edit[_-]?(instructions?|plan)|edits|output[_-]?contract|contract|result[_-]?schema)\.(md|txt|json)$",
                     f["name"], re.I):
            excluded.add(f["rel"])
    materials = []
    for f in files:
        if f["rel"] in excluded:
            continue
        if f["suffix"] in MATERIAL_SUFFIXES:
            if re.search(r"(^|/)(output|out|dist|render|preview|__pycache__)(/|$)", f["rel"], re.I):
                continue
            materials.append(f)
    # explicit task / case material list (if given) is still included above; keep all.

    # --- figure hints ------------------------------------------------------
    figure_hints = []
    for m in re.finditer(
        r"(?:图|figure|fig\.?)\s*([0-9]+)\s*[：:.\-–—]?\s*([^\n，,。;；]{2,80}?)\s*[（(]?(?:file|文件)?\s*[：:]?\s*([^\s，,。;；()（）]+\.(?:png|jpe?g|gif|bmp|tiff?))",
        task_text, re.I,
    ):
        figure_hints.append({"number": int(m.group(1)), "caption": one_line(m.group(2)), "path": m.group(3)})

    task_type = ""
    for key in ("task_type", "taskType", "mode", "type", "action"):
        val = case.get(key)
        if isinstance(val, str) and val.strip():
            task_type = val.strip().lower()
            break

    edit_payload, edit_payload_key = _case_edit_payload(case)

    deck_info = None
    if starting_deck:
        deck_info = {k: v for k, v in starting_deck.items() if k != "path"}
    template_info = None
    if template:
        template_info = {k: v for k, v in template.items() if k != "path"}

    return {
        "input_dir": str(root),
        "files": [{k: v for k, v in f.items() if k != "path"} for f in files],
        "case_file": ({k: v for k, v in case_file.items() if k != "path"} if case_file else None),
        "case": case,
        "case_error": case_err,
        "task_text": task_text,
        "task_sources": task_sources,
        "task_type_hint": task_type,
        "edit_payload": edit_payload,
        "edit_payload_key": edit_payload_key,
        "contract": contract,
        "contract_source": contract_source,
        "starting_deck": deck_info,
        "starting_deck_abs": str(starting_deck["path"]) if starting_deck else "",
        "template": template_info,
        "template_abs": str(template["path"]) if template else "",
        "materials": [{k: v for k, v in f.items() if k != "path"} for f in materials],
        "material_abs": {f["rel"]: str(f["path"]) for f in materials},
        "figure_hints": figure_hints,
        "warnings": [],
    }


def extract_json_blocks(text):
    blocks = []
    for m in re.finditer(r"```(?:json|JSON)?\s*\n(.*?)```", str(text), re.S):
        try:
            blocks.append(json.loads(m.group(1)))
        except Exception:  # noqa: BLE001
            continue
    return blocks


# ---------------------------------------------------------------------------
# material extraction
# ---------------------------------------------------------------------------

def _extract_pdf(path, warnings):
    pages = []
    try:
        import fitz  # type: ignore
        doc = fitz.open(str(path))
        for i, page in enumerate(doc):
            if i >= 300:
                warnings.append("pdf page limit 300 reached")
                break
            try:
                text = page.get_text("text") or ""
            except Exception:  # noqa: BLE001
                text = ""
            pages.append({"page": i + 1, "text": text})
        doc.close()
        if any(p["text"].strip() for p in pages):
            return pages, "pymupdf"
    except Exception:  # noqa: BLE001
        pass
    exe = which("pdftotext")
    if exe:
        code, out, err = run_cmd([exe, "-layout", "-enc", "UTF-8", str(path), "-"], timeout=90)
        if code == 0 and out.strip():
            chunks = out.split("\f")
            for i, chunk in enumerate(chunks):
                if i >= 300:
                    warnings.append("pdf page limit 300 reached")
                    break
                if chunk.strip() or i < len(chunks) - 1:
                    pages.append({"page": i + 1, "text": chunk})
            return pages, "pdftotext"
        warnings.append("pdftotext failed (code %s): %s" % (code, one_line(err)[:160]))
    try:
        import pdfplumber  # type: ignore
        with pdfplumber.open(str(path)) as pdf:
            for i, page in enumerate(pdf.pages[:300]):
                pages.append({"page": i + 1, "text": page.extract_text() or ""})
        return pages, "pdfplumber"
    except Exception:  # noqa: BLE001
        pass
    warnings.append("no PDF text backend available or extraction produced nothing")
    return pages, "none"


def _extract_docx(path, warnings):
    paragraphs = []
    try:
        import docx  # type: ignore
        doc = docx.Document(str(path))
        for i, p in enumerate(doc.paragraphs):
            text = (p.text or "").strip()
            if text:
                style = ""
                try:
                    style = p.style.name or ""
                except Exception:  # noqa: BLE001
                    style = ""
                paragraphs.append({"loc": "paragraph %d" % (i + 1), "text": text,
                                   "heading": bool(re.search(r"heading|标题", style, re.I))})
        for ti, table in enumerate(doc.tables):
            rows = []
            for row in table.rows:
                rows.append([cell.text.strip() for cell in row.cells])
            if rows:
                paragraphs.append({"loc": "table %d" % (ti + 1), "text": "\n".join(" | ".join(r) for r in rows),
                                   "heading": False, "table": rows})
        return paragraphs, "python-docx"
    except Exception:  # noqa: BLE001
        pass
    try:
        import xml.etree.ElementTree as ET
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        with zipfile.ZipFile(str(path)) as zf:
            xml = zf.read("word/document.xml")
        root = ET.fromstring(xml)
        for i, p in enumerate(root.findall(".//w:p", ns)):
            text = "".join(t.text or "" for t in p.findall(".//w:t", ns)).strip()
            if not text:
                continue
            style = ""
            pstyle = p.find("./w:pPr/w:pStyle", ns)
            if pstyle is not None:
                style = pstyle.get("{%s}val" % ns["w"]) or ""
            paragraphs.append({"loc": "paragraph %d" % (i + 1), "text": text,
                               "heading": bool(re.search(r"heading|标题|^[1-9][.、]", style, re.I))})
        return paragraphs, "docx-xml-fallback"
    except Exception as exc:  # noqa: BLE001
        warnings.append("docx extraction failed: %s" % exc)
        return [], "none"


def _extract_pptx(path, warnings):
    try:
        from pptx import Presentation
        prs = Presentation(str(path))
        units = []
        for i, slide in enumerate(prs.slides):
            texts = []
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    t = shape.text_frame.text.strip()
                    if t:
                        texts.append(t)
            units.append({"loc": "slide %d" % (i + 1), "text": "\n".join(texts),
                          "heading": False, "page": i + 1})
        return units, "python-pptx", len(prs.slides)
    except Exception as exc:  # noqa: BLE001
        warnings.append("pptx extraction failed: %s" % exc)
        return [], "none", 0


def _extract_xlsx(path, warnings):
    try:
        import openpyxl  # type: ignore
        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        units, tables = [], []
        for ws in wb.worksheets[:6]:
            rows = []
            for row in ws.iter_rows(values_only=True):
                values = ["" if v is None else str(v) for v in row]
                if any(v.strip() for v in values):
                    rows.append(values)
                if len(rows) >= 200:
                    break
            if not rows:
                continue
            text = "\n".join(" | ".join(r) for r in rows)
            units.append({"loc": "sheet %s" % ws.title, "text": text, "heading": False})
            tables.append({"title": ws.title, "headers": rows[0], "rows": rows[1:]})
        return units, tables, "openpyxl"
    except Exception:  # noqa: BLE001
        pass
    # minimal xlsx fallback: shared strings + first sheets
    try:
        import xml.etree.ElementTree as ET
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        with zipfile.ZipFile(str(path)) as zf:
            shared = []
            if "xl/sharedStrings.xml" in zf.namelist():
                root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in root.findall("m:si", ns):
                    shared.append("".join(t.text or "" for t in si.findall(".//m:t", ns)))
            sheets = [n for n in zf.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)]
            units, tables = [], []
            for si, name in enumerate(sorted(sheets)[:6]):
                root = ET.fromstring(zf.read(name))
                rows = []
                for row in root.findall(".//m:row", ns):
                    values = []
                    for cell in row.findall("m:c", ns):
                        v = cell.find("m:v", ns)
                        val = v.text if v is not None else ""
                        if cell.get("t") == "s" and val:
                            try:
                                val = shared[int(val)]
                            except Exception:  # noqa: BLE001
                                pass
                        values.append(val or "")
                    if any(v.strip() for v in values):
                        rows.append(values)
                    if len(rows) >= 200:
                        break
                if rows:
                    units.append({"loc": "sheet %d" % (si + 1),
                                  "text": "\n".join(" | ".join(r) for r in rows), "heading": False})
                    tables.append({"title": "sheet %d" % (si + 1), "headers": rows[0], "rows": rows[1:]})
        return units, tables, "xlsx-xml-fallback"
    except Exception as exc:  # noqa: BLE001
        warnings.append("xlsx extraction failed: %s" % exc)
        return [], [], "none"


def _parse_markdown_tables(text, source_id, loc_prefix=""):
    tables = []
    lines = str(text).split("\n")
    i = 0
    while i < len(lines) - 1:
        line = lines[i].strip()
        sep = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if "|" in line and re.match(r"^\|?\s*:?-{2,}", sep):
            headers = [c.strip() for c in line.strip("|").split("|")]
            rows = []
            j = i + 2
            while j < len(lines) and "|" in lines[j] and lines[j].strip():
                rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
                j += 1
            if headers and rows:
                width = len(headers)
                rows = [r[:width] + [""] * max(0, width - len(r)) for r in rows]
                tables.append({"title": "", "headers": headers, "rows": rows,
                               "source_id": source_id, "loc": "%s table@L%d" % (loc_prefix, i + 1)})
            i = j
        else:
            i += 1
    return tables


def _extract_text_file(path, suffix, warnings):
    text, err = read_text_safe(path)
    if err:
        warnings.append("%s: %s" % (Path(path).name, err))
    if suffix in (".html", ".htm"):
        try:
            from html.parser import HTMLParser

            class _Strip(HTMLParser):
                def __init__(self):
                    super().__init__()
                    self.parts = []

                def handle_data(self, data):
                    if data.strip():
                        self.parts.append(data.strip())

            parser = _Strip()
            parser.feed(text)
            text = "\n".join(parser.parts)
        except Exception:  # noqa: BLE001
            text = re.sub(r"<[^>]+>", " ", text)
    lines = text.split("\n")
    if suffix in (".csv", ".tsv"):
        rows = []
        try:
            delimiter = "\t" if suffix == ".tsv" else ","
            reader = csv.reader(io.StringIO(text), delimiter=delimiter)
            for row in reader:
                if any(str(c).strip() for c in row):
                    rows.append([str(c).strip() for c in row])
                if len(rows) >= 500:
                    break
        except Exception as exc:  # noqa: BLE001
            warnings.append("csv parse failed: %s" % exc)
        if rows:
            units = [{"loc": "table", "text": "\n".join(" | ".join(r) for r in rows), "heading": False}]
            headers = rows[0]
            body = [r[:len(headers)] + [""] * max(0, len(headers) - len(r)) for r in rows[1:]]
            return units, [{"title": "", "headers": headers, "rows": body}], "csv"
        return [], [], "csv-empty"
    # text/markdown with paragraph units and heading flags
    units = []
    buf = []
    start = 1
    for idx, line in enumerate(lines, 1):
        if not line.strip():
            if buf:
                units.append({"loc": "L%d-L%d" % (start, idx - 1), "text": "\n".join(buf),
                              "heading": bool(re.match(r"^\s*#{1,6}\s+", buf[0]))})
                buf = []
            continue
        if not buf:
            start = idx
        buf.append(line.rstrip())
        if len(buf) >= 14:
            units.append({"loc": "L%d-L%d" % (start, idx), "text": "\n".join(buf),
                          "heading": bool(re.match(r"^\s*#{1,6}\s+", buf[0]))})
            buf = []
    if buf:
        units.append({"loc": "L%d-L%d" % (start, len(lines)), "text": "\n".join(buf),
                      "heading": bool(re.match(r"^\s*#{1,6}\s+", buf[0]))})
    for u in units:
        m = re.match(r"^\s*#{1,6}\s+(.+)", u["text"].split("\n")[0])
        if m:
            u["heading"] = True
            u["heading_text"] = one_line(m.group(1))
    tables = _parse_markdown_tables(text, "", "")
    return units, tables, "text"


def _extract_image(path, warnings):
    meta = {}
    try:
        from PIL import Image
        with Image.open(str(path)) as im:
            meta = {"width": im.width, "height": im.height, "mode": im.mode}
    except Exception:  # noqa: BLE001
        meta = _image_size_fallback(path)
    text = ""
    exe = which("tesseract")
    if exe:
        code, out, _ = run_cmd([exe, str(path), "stdout", "--psm", "3"], timeout=45)
        if code == 0:
            text = out.strip()
    if not text:
        warnings.append("image %s has no OCR text (tesseract unavailable or empty)" % Path(path).name)
    caption = re.sub(r"[_\-]+", " ", Path(path).stem).strip()
    units = [{"loc": "image", "text": caption + ("\n" + text if text else ""),
              "heading": False, "caption": caption}]
    return units, meta, "pil+ocr" if text else "pil"


def _image_size_fallback(path):
    try:
        with open(path, "rb") as fh:
            head = fh.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            import struct
            w, h = struct.unpack(">II", head[16:24])
            return {"width": w, "height": h}
        if head[:2] == b"\xff\xd8":
            with open(path, "rb") as fh:
                data = fh.read()
            i = 2
            while i < len(data) - 9:
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3):
                    h = int.from_bytes(data[i + 5:i + 7], "big")
                    w = int.from_bytes(data[i + 7:i + 9], "big")
                    return {"width": w, "height": h}
                if marker in (0xD8, 0xD9):
                    i += 2
                    continue
                length = int.from_bytes(data[i + 2:i + 4], "big")
                i += 2 + max(2, length)
    except Exception:  # noqa: BLE001
        pass
    return {}


def extract_material(abs_path, rel_path, max_chars=500_000):
    path = Path(abs_path)
    suffix = path.suffix.lower()
    warnings = []
    units, tables, engine = [], [], "none"
    kind = "unknown"
    meta = {}
    if suffix == ".pdf":
        kind = "pdf"
        pages, engine = _extract_pdf(path, warnings)
        for p in pages:
            units.append({"loc": "p.%d" % p["page"], "page": p["page"], "text": p["text"], "heading": False})
    elif suffix == ".docx":
        kind = "docx"
        units, engine = _extract_docx(path, warnings)
    elif suffix in DECK_SUFFIXES:
        kind = "pptx"
        units, engine, count = _extract_pptx(path, warnings)
        meta["slides"] = count
    elif suffix in (".xlsx", ".xlsm"):
        kind = "table"
        units, tables, engine = _extract_xlsx(path, warnings)
    elif suffix in (".csv", ".tsv"):
        kind = "table"
        units, tables, engine = _extract_text_file(path, suffix, warnings)
    elif suffix in TEXT_SUFFIXES:
        kind = "text"
        units, tables, engine = _extract_text_file(path, suffix, warnings)
    elif suffix in IMAGE_SUFFIXES:
        kind = "image"
        units, meta, engine = _extract_image(path, warnings)
    else:
        text, err = read_text_safe(path, max_bytes=200_000)
        if text:
            kind = "text"
            units = [{"loc": "all", "text": text, "heading": False}]
            engine = "plain"
        if err:
            warnings.append(err)

    total = 0
    trimmed = []
    for u in units:
        text = str(u.get("text") or "")
        if not text.strip():
            continue
        if total + len(text) > max_chars:
            allowed = max(0, max_chars - total)
            if allowed < 200:
                warnings.append("material truncated at %d chars" % max_chars)
                break
            text = text[:allowed]
            u = dict(u)
            u["text"] = text
            u["truncated"] = True
            warnings.append("unit %s truncated" % u.get("loc"))
        total += len(text)
        u = dict(u)
        u["text"] = text
        trimmed.append(u)
    for t in tables:
        t["source"] = rel_path
        t["source_loc"] = t.get("loc") or ("sheet " + str(t.get("title") or ""))
    return {
        "rel": rel_path,
        "abs": str(path),
        "kind": kind,
        "name": path.name,
        "engine": engine,
        "units": trimmed,
        "tables": tables,
        "images": ([{"path": rel_path, "meta": meta}] if kind == "image" else []),
        "chars": total,
        "warnings": warnings,
        "meta": meta,
    }


def build_corpus(input_dir, material_infos):
    """Assign stable S1.. ids and flatten units. Deterministic ordering."""
    mats = []
    for info in material_infos:
        mat = extract_material(info["path"], info["rel"])
        mats.append(mat)
    mats.sort(key=lambda m: (0 if m["kind"] in ("pdf", "docx", "pptx") else 1, m["rel"]))
    sources = []
    units = []
    for i, mat in enumerate(mats, 1):
        sid = "S%d" % i
        mat["id"] = sid
        sources.append({
            "id": sid,
            "path": mat["rel"],
            "kind": mat["kind"],
            "engine": mat["engine"],
            "chars": mat["chars"],
            "pages": len([u for u in mat["units"] if u.get("page")]),
            "units": len(mat["units"]),
            "warnings": mat["warnings"],
            "title": _source_title(mat),
        })
        for j, u in enumerate(mat["units"]):
            units.append({
                "id": "%s-U%d" % (sid, j + 1),
                "source_id": sid,
                "source": mat["rel"],
                "loc": u.get("loc", ""),
                "text": u["text"],
                "heading": bool(u.get("heading")),
                "heading_text": u.get("heading_text", ""),
                "page": u.get("page"),
                "caption": u.get("caption", ""),
                "truncated": bool(u.get("truncated")),
                "kind": mat["kind"],
            })
    tables = []
    ti = 0
    for mat in mats:
        for t in mat["tables"]:
            ti += 1
            t = dict(t)
            t.setdefault("source", mat["rel"])
            t.setdefault("source_id", mat["id"])
            t["id"] = "T%d" % ti
            tables.append(t)
    return {"materials": mats, "sources": sources, "units": units, "tables": tables}


def _source_title(mat):
    if mat["kind"] in ("pdf", "docx", "pptx"):
        for u in mat["units"][:6]:
            line = one_line(u.get("text", "").split("\n")[0])
            if 8 <= len(line) <= 180:
                return truncate(line, 140)
    return Path(mat["rel"]).stem


# ---------------------------------------------------------------------------
# requirement parsing
# ---------------------------------------------------------------------------

def parse_requirements(task_text, case, corpus=None):
    text = str(task_text or "")
    req = {
        "slide_count": None,
        "duration_minutes": None,
        "audience": "",
        "language": "",
        "title": "",
        "output_name": "",
        "template": "",
        "source_rules": "",
    }
    patterns = [
        r"(?:幻灯片页数|页数|张数|总页数|总共|共|正好|exactly|total of|slide count)\s*(?:为|是|:|：|=)?\s*(\d{1,2})\s*(?:页|张|slides?|pages?)",
        # "第3页" / "前3页" are page references, not a requested total
        r"(?<![第前后])(\d{1,2})\s*(?:页|张)\s*(?:幻灯片|slides?|pages?)?(?!\s*(?:之前|之后|以前|以后))",
        r"(\d{1,2})\s*(?:slides?|pages?)\b",
    ]
    for pat in patterns:
        for m in re.finditer(pat, text, re.I):
            n = int(m.group(1))
            before = text[max(0, m.start() - 10):m.start()]
            after = text[m.end():m.end() + 8]
            if not (1 <= n <= 60):
                continue
            if re.search(r"(?:19|20)\d{2}", text[max(0, m.start() - 2):m.end() + 2]):
                continue
            if re.search(r"第\s*$", before):
                continue
            if re.match(r"\s*(?:页|张)", after):
                continue
            # "3页中的图" is a page reference, while "3页中文汇报" is a count.
            if re.match(r"\s*(?:中|里|上)(?:的|，|,|。|；|;|\s|$)", after):
                continue
            req["slide_count"] = n
            break
        if req["slide_count"]:
            break
    m = re.search(r"(\d{1,3})\s*(?:分钟|min(?:ute)?s?)\b", text, re.I)
    if m:
        req["duration_minutes"] = int(m.group(1))
    m = re.search(r"(?:受众|听众|面向|报告对象|对象|audience|intended for)\s*[:：为]?\s*([^\n。;；]{2,60})", text, re.I)
    if m:
        req["audience"] = one_line(m.group(1)).strip("，,。 ")
    if re.search(r"(?:英文|英语|English|in English)", text, re.I):
        req["language"] = "en"
    if re.search(r"(?:中文|汉语|Chinese|in Chinese)", text, re.I):
        req["language"] = "zh"
    if req["language"] not in ("zh", "en"):
        if corpus and corpus.get("units"):
            joined = " ".join(u["text"][:400] for u in corpus["units"][:20])
            req["language"] = guess_lang(joined)
        else:
            req["language"] = "zh"
    # title: explicit, then first markdown H1, then case title/topic
    m = re.search(r"(?:报告标题|演示标题|标题|deck title|presentation title|title)\s*[:：=]\s*([^\n。;；]{2,120})", text, re.I)
    if m:
        req["title"] = one_line(m.group(1)).strip('"“”')
    if not req["title"]:
        m = re.search(r"^\s*#\s+(.+)$", text, re.M)
        if m and not re.search(r"(任务|task|说明|instruction)", m.group(1), re.I):
            req["title"] = one_line(m.group(1))
    for key in ("title", "deck_title", "topic", "name"):
        if not req["title"] and isinstance(case.get(key), str) and case.get(key).strip():
            req["title"] = case[key].strip()
    m = re.search(r"(?:输出(?:文件)?(?:名)?|output(?: file)?(?:name)?|filename)\s*[:：=]\s*([A-Za-z0-9_\- .\u4e00-\u9fff]+\.pptx)", text, re.I)
    if m:
        req["output_name"] = clean_filename(m.group(1))
    # contract may dictate a file name via a presentation field default
    if not req["output_name"]:
        for key in ("output_name", "presentation_name", "deck_name", "filename"):
            v = case.get(key)
            if isinstance(v, str) and v.lower().endswith(".pptx"):
                req["output_name"] = clean_filename(v)
                break
    m = re.search(r"(?:模板|template)\s*[:：=]\s*([^\s，,。;；]+\.(?:pptx|pptm|ppsx))", text, re.I)
    if m:
        req["template"] = m.group(1)
    rules = []
    for pat in (
        r"(?:全来源|来源要求|引用要求|source rule|uncertainty|不确定)[^\n]{0,200}",
    ):
        for mm in re.finditer(pat, text, re.I):
            rules.append(one_line(mm.group(0)))
    req["source_rules"] = "；".join(rules[:5])
    return req


# ---------------------------------------------------------------------------
# output contract
# ---------------------------------------------------------------------------

FIELD_ALIASES = {
    "presentation": ["presentation", "presentation_file", "presentation_path", "deck", "deck_file",
                     "deck_path", "pptx", "pptx_file", "slides_file", "file", "output_file",
                     "output_deck", "output_path", "deliverable"],
    "slide_count": ["slide_count", "slides_count", "num_slides", "number_of_slides", "pages", "page_count"],
    "slides": ["slides", "slide_list", "slide_manifest", "slide_details", "pages_detail"],
    "notes": ["notes", "speaker_notes", "presenter_notes", "notes_summary", "slide_notes"],
    "notes_file": ["notes_file", "speaker_notes_file", "notes_path"],
    "sources": ["sources", "source_map", "references", "citations", "source_index", "source_list"],
    "source_file": ["sources_file", "source_index_file", "references_file"],
    "evidence": ["evidence", "evidence_map", "slide_sources", "traceability", "citations_map"],
    "verification": ["verification", "self_check", "checks", "validations", "verification_report"],
    "uncertainty": ["uncertainty", "uncertainties", "unknowns", "open_questions"],
    "limitations": ["limitations", "constraints", "caveats"],
    "change_records": ["change_records", "changes", "edits", "edit_log", "change_log", "diff"],
    "versions": ["versions", "version_history", "revision_history", "snapshots"],
    "case_id": ["case_id", "caseId", "caseID", "id", "task_id"],
    "status": ["status", "result_status"],
    "title": ["title", "deck_title", "presentation_title", "topic"],
    "audience": ["audience", "target_audience"],
    "duration_minutes": ["duration_minutes", "duration", "minutes", "time_limit"],
    "language": ["language", "lang"],
    "rendering": ["rendering", "render", "preview", "export"],
    "artifacts": ["artifacts", "files", "outputs", "deliverables", "output_files"],
    "summary": ["summary", "executive_summary", "abstract"],
    "reviewed": ["reviewed", "review_status"],
    "coverage": ["coverage", "source_coverage", "full_source_coverage"],
    "figures": ["figures", "figure_manifest", "images"],
    "tables": ["tables", "table_manifest"],
    "template": ["template", "template_used", "template_file"],
    "sources_text": ["sources_text", "source_notes"],
    "result_file": ["result_file", "result_json"],
    "report": ["report", "run_report"],
    "slide_titles": ["slide_titles", "outline", "agenda"],
    "edit_summary": ["edit_summary", "edit_report"],
    "zero_touch_proof": ["zero_touch_proof", "unchanged_slides"],
    "template_integrity": ["template_integrity", "template_audit"],
}


def _type_name(schema):
    if isinstance(schema, dict):
        t = schema.get("type")
        if isinstance(t, list):
            t = t[0] if t else ""
        return str(t or schema.get("kind") or "").lower()
    if isinstance(schema, str):
        return schema.lower()
    return ""


def normalize_contract(contract):
    """Return a list of field specs from the five common contract shapes.

    Shapes handled:
    1. {"required": [...], "properties": {...}} (JSON-schema style)
    2. {"fields": [{"name": ..., "type": ...}, ...]}
    3. ["presentation", ...] (bare list)
    4. {"output_fields": {...}} or {"outputs": {...}}
    5. nested {"properties": {"slides": {"type": "array", "items": {...}}}}

    Every top-level field defaults to required.  When an explicit "required"
    string list is present, only those fields are required.  Nested fields are
    recorded for structural validation but are not injected at result root.
    """
    specs = []
    index = {}

    def add(name, schema, path=None, required=True):
        name = str(name).strip()
        path = str(path or name)
        if not name:
            return
        if path in index:
            spec = index[path]
            if required:
                spec["required"] = True
            return
        if isinstance(schema, dict):
            schema_dict = dict(schema)
        elif isinstance(schema, str):
            schema_dict = {"type": schema}
        elif schema is None:
            schema_dict = {}
        else:
            schema_dict = {"type": schema}
        spec = {
            "name": name,
            "path": path,
            "schema": schema_dict,
            "type": _type_name(schema_dict),
            "required": bool(required),
            "top_level": "." not in path and "[]" not in path,
        }
        index[path] = spec
        specs.append(spec)

    def add_list(items, prefix=""):
        for item in items:
            if isinstance(item, str):
                add(item, {}, prefix + item)
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key") or item.get("id")
                if name:
                    add(name, item, prefix + str(name), required=item.get("required", True))
                    _descend(name, item, prefix + str(name))
                elif "properties" in item:
                    add_mapping(item["properties"], prefix)
                elif "fields" in item:
                    add_list(item["fields"], prefix)

    def _descend(name, schema, path):
        if not isinstance(schema, dict):
            return
        t = _type_name(schema)
        if t in ("object", "dict") and isinstance(schema.get("properties"), dict):
            add_mapping(schema["properties"], path, required_names=schema.get("required"))
        if t in ("array", "list") and isinstance(schema.get("items"), dict):
            item = schema["items"]
            if _type_name(item) in ("object", "dict") and isinstance(item.get("properties"), dict):
                add_mapping(item["properties"], path + "[]", required_names=item.get("required"))

    def add_mapping(mapping, prefix="", required_names=None):
        required_set = set(required_names) if isinstance(required_names, list) else None
        for name, schema in mapping.items():
            path = (prefix + "." + str(name)) if prefix else str(name)
            req = True
            if required_set is not None:
                req = str(name) in required_set
            if isinstance(schema, dict) and "required" in schema and isinstance(schema["required"], bool):
                req = schema["required"]
            add(str(name), schema, path, required=req)
            _descend(name, schema, path)

    if contract is None:
        return []
    if isinstance(contract, list):
        add_list(contract)
        return specs
    if not isinstance(contract, dict):
        return []

    # nested wrapper (sometimes {"output_contract": {...}, "case_id": ...})
    if isinstance(contract.get("output_contract"), (dict, list)):
        return normalize_contract(contract["output_contract"])

    meta_keys = {"case_id", "version", "schema_version", "description", "notes", "note",
                 "name", "title", "task_type", "instructions"}
    found = False
    explicit_required = None

    # 1) JSON-schema style properties + required list
    if isinstance(contract.get("properties"), dict):
        found = True
        add_mapping(contract["properties"], required_names=contract.get("required"))
        if isinstance(contract.get("required"), list) and all(isinstance(x, str) for x in contract["required"]):
            explicit_required = contract["required"]

    # 2) fields / output_fields / outputs
    for key in ("fields", "output_fields", "outputs"):
        value = contract.get(key)
        if isinstance(value, dict):
            found = True
            add_mapping(value)
        elif isinstance(value, list):
            found = True
            add_list(value)

    # 3) "required" used as a field mapping or a field list
    req = contract.get("required")
    if isinstance(req, dict):
        found = True
        add_mapping(req)
    elif isinstance(req, list) and any(isinstance(x, dict) for x in req):
        found = True
        add_list(req)
    elif isinstance(req, list) and all(isinstance(x, str) for x in req):
        # contract carrying only a required-name list (no properties block)
        found = True
        add_list(req)
        explicit_required = req

    # 4) schema wrapper
    schema = contract.get("schema")
    if isinstance(schema, dict):
        if isinstance(schema.get("properties"), dict):
            found = True
            add_mapping(schema["properties"], required_names=schema.get("required"))
        elif any(k in schema for k in ("type", "description")):
            # a single field schema is meaningless at root; ignore
            pass

    if found:
        if isinstance(req, list) and all(isinstance(x, str) for x in req):
            names = set(req)
            for spec in specs:
                if spec.get("top_level"):
                    spec["required"] = spec["name"] in names or spec["path"] in names
        return specs

    # 5) bare mapping field -> type/description
    for key, value in contract.items():
        if key in meta_keys and not isinstance(value, (dict, list)):
            continue
        if isinstance(value, (dict, str, list, int, float, bool)) or value is None:
            add(key, value)
            _descend(key, value, key)
    return specs


def _coerce_value(value, spec):
    t = spec.get("type", "")
    schema = spec.get("schema") or {}
    if value is None:
        return None
    if t in ("string", "str", "text", "path", "file", "filename"):
        if isinstance(value, str):
            return value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
        if isinstance(value, list) and len(value) == 1 and isinstance(value[0], str):
            return value[0]
        return None
    if t in ("integer", "int", "number", "float"):
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            return int(value) if t in ("integer", "int") else value
        if isinstance(value, str) and re.fullmatch(r"-?\d+(?:\.\d+)?", value.strip()):
            return int(float(value)) if t in ("integer", "int") else float(value)
        return None
    if t in ("boolean", "bool"):
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true"
        return None
    if t in ("array", "list"):
        if isinstance(value, list):
            item_schema = schema.get("items") if isinstance(schema, dict) else None
            if isinstance(item_schema, dict) and _type_name(item_schema) in ("string", "str", "path", "file"):
                if value and all(isinstance(v, str) for v in value):
                    return value
                if value and all(isinstance(v, dict) and isinstance(v.get("path"), str) for v in value):
                    return [v["path"] for v in value]
            return value
        return None
    if t in ("object", "dict"):
        return value if isinstance(value, dict) else None
    return value


def _nested_values(context, path):
    """Walk a dotted path, expanding `[]` across list items.

    Returns (values, ok).  `ok` is False when any branch is absent.  Nested
    values are validated but never merged at the result root.
    """
    nodes = [context]
    for part in str(path).split("."):
        is_array = part.endswith("[]")
        key = part[:-2] if is_array else part
        nxt = []
        for node in nodes:
            if not isinstance(node, dict) or key not in node:
                return [], False
            value = node[key]
            if is_array:
                if not isinstance(value, list):
                    return [], False
                nxt.extend(value)
            else:
                nxt.append(value)
        nodes = nxt
    return nodes, True


def resolve_contract(contract, context, artifact_paths=None):
    """Resolve contract fields against the canonical context.

    Unknown / unsupported fields become null and are reported in uncertainty.
    Nested paths (slides[].index, verification.passed) are validated in place
    but are not copied to the result root.
    """
    specs = normalize_contract(contract)
    values = {}
    report = {
        "source_contract": contract,
        "normalized_fields": specs,
        "resolved": {},
        "missing": [],
        "null_fields": [],
        "type_mismatches": [],
        "specs": len(specs),
        "conformant": True,
    }
    if not specs:
        report["conformant"] = True
        report["note"] = "no output_contract supplied; canonical result schema used"
        return {}, report

    for spec in specs:
        name = spec["name"]
        path = spec["path"]
        if not spec.get("top_level"):
            values_nested, ok = _nested_values(context, path)
            if not ok or any(v is None for v in values_nested):
                report["null_fields"].append(path)
                if spec["required"]:
                    report["missing"].append(path)
                    report["conformant"] = False
                report["resolved"][path] = None
            else:
                report["resolved"][path] = values_nested
            continue
        candidates = [context.get(name)]
        # Reverse alias lookup: a contract may use any alias as the field name
        # (e.g. "pptx", "evidence_map", "speaker_notes", "preview"), while the
        # canonical context key is different ("presentation", "evidence", ...).
        for canon, alias_list in FIELD_ALIASES.items():
            low = name.lower()
            if low == canon or low in [str(a).lower() for a in alias_list]:
                candidates.append(context.get(canon))
                for alias in alias_list:
                    candidates.append(context.get(alias))
                break
        for alias in FIELD_ALIASES.get(name, []):
            candidates.append(context.get(alias))
        # fuzzy: compare normalized field names
        norm_name = re.sub(r"[^a-z0-9]", "", name.lower())
        for key, value in context.items():
            if re.sub(r"[^a-z0-9]", "", str(key).lower()) == norm_name:
                candidates.append(value)
        if artifact_paths and re.search(r"(artifact|file|output|path)", name, re.I):
            candidates.append(list(artifact_paths))
        value = next((v for v in candidates if v is not None), None)
        if value is None and name in ("artifacts", "files", "outputs") and artifact_paths:
            value = list(artifact_paths)
        if value is None:
            report["null_fields"].append(name)
            if spec["required"]:
                report["missing"].append(name)
                report["conformant"] = False
            values[name] = None
            report["resolved"][name] = None
            continue
        coerced = _coerce_value(value, spec)
        if coerced is None and value is not None:
            report["type_mismatches"].append({"field": name, "expected": spec["type"], "actual": type(value).__name__})
            if spec["required"]:
                report["conformant"] = False
            values[name] = None
            report["resolved"][name] = None
        else:
            values[name] = coerced
            report["resolved"][name] = coerced
    return values, report


# ---------------------------------------------------------------------------
# result assembly
# ---------------------------------------------------------------------------

def artifact_entry(output_root, rel_path, role, extra=None):
    p = Path(output_root) / rel_path
    entry = {
        "path": rel_path,
        "role": role,
        "exists": p.exists(),
    }
    if p.exists():
        entry["bytes"] = p.stat().st_size
        entry["sha256"] = sha256_file(p)
        if p.suffix.lower() in DECK_SUFFIXES:
            try:
                from pptx import Presentation
                entry["slides"] = len(Presentation(str(p)).slides)
            except Exception:  # noqa: BLE001
                entry["slides"] = None
    if extra:
        entry.update(extra)
    return entry


def merge_contract_fields(result, contract_values):
    """Contract fields live at result.json root so any reader can find them."""
    for key, value in (contract_values or {}).items():
        if key not in result:
            result[key] = value
    return result


def make_result(case_id, status, task_type, summary):
    return {
        "schema_version": RESULT_SCHEMA,
        "skill": {"name": SKILL_NAME, "version": SKILL_VERSION},
        "case_id": case_id,
        "status": status,
        "task_type": task_type,
        "summary": summary,
        "generated_by": "academic-slides deterministic pipeline",
        "artifacts": [],
        "presentation": None,
        "slides": [],
        "notes": [],
        "sources": [],
        "coverage": {},
        "evidence": [],
        "edits": {"applied": 0, "skipped": 0, "failed": 0, "unresolved": [], "records": []},
        "change_records": [],
        "versions": [],
        "verification": {},
        "rendering": {},
        "uncertainty": [],
        "limitations": [],
        "contract": {},
        "reviewed": False,
    }
