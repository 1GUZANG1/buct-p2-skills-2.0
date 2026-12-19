"""content.py - extractive academic content selection.

No generative model is available inside the skill, so every claim, bullet and
speaker-note sentence is selected from the supplied materials and carries a
locator. This is deliberately extractive: it cannot invent numbers or curves.
"""

import math
import re
from collections import Counter

from core import jaccard, one_line, split_sentences, truncate, words

SECTION_KEYS = [
    ("question", [
        r"研究问题", r"研究目的", r"研究目标", r"本文(?:旨在|试图|研究)", r"本研究的(?:问题|目的)",
        r"research question", r"objective", r"aim of (?:this|the) study", r"we (?:investigate|examine|ask)",
        r"this study (?:investigates|examines|aims)", r"hypothesis",
    ]),
    ("background", [
        r"背景", r"引言", r"绪论", r"introduction", r"background", r"motivation", r"literature review",
    ]),
    ("methods", [
        r"方法", r"材料与方法", r"实验设计", r"数据来源", r"样本", r"参与者", r"模型", r"算法",
        r"method", r"materials and methods", r"experimental design", r"dataset", r"participants",
        r"procedure", r"measurement", r"statistical analysis",
    ]),
    ("results", [
        r"结果", r"发现", r"result", r"finding", r"we (?:found|observed|show)", r"table \d",
        r"figure \d", r"performance", r"accuracy", r"显著",
    ]),
    ("discussion", [
        r"讨论", r"discussion", r"implication", r"interpretation", r"mechanism", r"我们(?:认为|推测)",
        r"这些结果", r"these results", r"consistent with",
    ]),
    ("limitations", [
        r"局限", r"不足", r"限制", r"limitation", r"caveat", r"weakness", r"future work", r"进一步研究",
        r"尚未", r"样本量小", r"small sample",
    ]),
    ("conclusion", [
        r"结论", r"总结", r"conclusion", r"in conclusion", r"we conclude", r"summary", r"takeaway",
    ]),
    ("references", [
        r"参考文献", r"references", r"bibliography", r"致谢", r"acknowledg",
    ]),
]

HEADING_PATTERNS = {
    "abstract": r"^(?:abstract|摘要|概要)$",
    "question": r"^(?:研究问题|研究目的|objective|aim|research question)$",
    "background": r"^(?:\d+[.\s、]*)?(?:引言|背景|绪论|introduction|background)$",
    "methods": r"^(?:\d+[.\s、]*)?(?:材料与方法|方法|研究方法|实验方法|methods?|materials and methods|methodology)$",
    "results": r"^(?:\d+[.\s、]*)?(?:结果|研究结果|results?|findings?)$",
    "discussion": r"^(?:\d+[.\s、]*)?(?:讨论|discussion)$",
    "limitations": r"^(?:\d+[.\s、]*)?(?:局限(?:性)?|不足|limitations?|caveats?)$",
    "conclusion": r"^(?:\d+[.\s、]*)?(?:结论|总结|conclusions?|summary)$",
    "references": r"^(?:\d+[.\s、]*)?(?:参考文献|references|bibliography)$",
}

FUTURE_RE = re.compile(
    r"(未来|下一步|后续|展望|建议|进一步|今后|future|next step|further (?:research|study)|recommend|outlook)",
    re.I,
)
UNCERTAIN_RE = re.compile(
    r"(可能|或许|大约|估计|约为|约|尚不清楚|尚未|未报告|不确定|有待|局限|"
    r"may|might|could|approximately|about|uncertain|unclear|not reported|limitation)",
    re.I,
)
CITATION_RE = re.compile(r"\[\s*\d+(?:\s*[-,，]\s*\d+)*\s*\]")
FIGREF_RE = re.compile(
    r"(?:如图|见图|参见|see\s+|as\s+shown\s+in\s+)?(?:figure|fig\.?|图|表|table)\s*\d+[A-Za-z]?(?:\s*(?:所示|中|shows?|illustrates?|presents?))?",
    re.I,
)
BAD_LINE_RE = re.compile(
    r"(版权所有|copyright|all rights reserved|https?://|www\.|@[\w.-]+\.|第\s*\d+\s*页|page\s+\d+\s+of\s+\d+)",
    re.I,
)
META_NOTE_RE = re.compile(
    r"^(?:>\s*)?(?:说明|注|备注|提示|免责声明)\s*[:：].{0,80}"
    r"(?:合成|示例|自测|演示|synthetic|fixture|demo)",
    re.I,
)
NUM_UNIT_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|‰|mg|μg|ug|ng|g|kg|ml|mL|L|℃|°C|h|min|s|ms|μm|um|nm|mm|cm|m|kDa|Da|"
    r"×|fold|倍|例|人|名|年|天|周|月|小时|分钟|秒|个|项)",
    re.I,
)


def clean_sentence(text):
    text = one_line(text)
    text = CITATION_RE.sub("", text)
    text = re.sub(
        r"^\s*(?:figure|fig\.?|图|table|表)\s*\d+[A-Za-z]?\s*(?:shows?|illustrates?|presents?|summari[sz]es?|显示|表明|展示|列出|总结)?\s*(?:that|：|:)?\s*",
        "", text, flags=re.I,
    )
    text = FIGREF_RE.sub("", text)
    text = re.sub(r"\s{2,}", " ", text)
    text = text.strip(" \t,，;；:：")
    return text


def iter_sentences(corpus):
    out = []
    for unit in corpus.get("units", []):
        raw = unit.get("text") or ""
        # Raw table dumps are rendered as native tables, not as prose bullets.
        if unit.get("kind") == "table" or unit.get("loc") == "table":
            continue
        if unit.get("caption") and len(raw) < 80:
            continue
        sents = split_sentences(raw)
        for s in sents:
            s = clean_sentence(s)
            if len(s) < 12 or len(s) > 600:
                continue
            if BAD_LINE_RE.search(s):
                continue
            if META_NOTE_RE.search(s):
                continue
            if re.fullmatch(r"[\d\s.,%‰+\-–—/]+", s):
                continue
            if len(re.findall(r"[A-Za-z\u4e00-\u9fff]", s)) < 8:
                continue
            out.append({
                "text": s,
                "source_id": unit["source_id"],
                "source": unit["source"],
                "loc": unit.get("loc", ""),
                "page": unit.get("page"),
                "unit_id": unit.get("id"),
                "heading": bool(unit.get("heading")),
                "unit_kind": unit.get("kind"),
                "uncertain": bool(UNCERTAIN_RE.search(s)),
                "has_number": bool(NUM_UNIT_RE.search(s) or re.search(r"\d+\.\d+", s)),
                "future": bool(FUTURE_RE.search(s)),
                "order": len(out),
            })
    # dedupe near-identical sentences
    deduped = []
    for s in out:
        toks = words(s["text"])
        if any(jaccard(toks, words(d["text"])) > 0.92 for d in deduped[-80:]):
            continue
        deduped.append(s)
    return deduped


def _section_of_text(text):
    scores = {}
    for section, pats in SECTION_KEYS:
        score = 0
        for pat in pats:
            if re.search(pat, text, re.I):
                score += 1
        if score:
            scores[section] = score
    if not scores:
        return ""
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


def _heading_section(text):
    text = one_line(text).strip(" #*-—–")
    text = re.sub(r"^[一二三四五六七八九十]+[、.\s]+", "", text)
    text = re.sub(r"^\d+(?:\.\d+)*[、.\s]+", "", text)
    if HEADING_PATTERNS.get("abstract") and re.fullmatch(HEADING_PATTERNS["abstract"], text, re.I):
        return "abstract"
    for section, pat in HEADING_PATTERNS.items():
        if section == "abstract":
            continue
        if re.fullmatch(pat, text, re.I):
            return section
    return _section_of_text(text)


def detect_sections(corpus):
    sentences = iter_sentences(corpus)
    sections = {k: [] for k in ("abstract", "question", "background", "methods", "results",
                                "discussion", "limitations", "conclusion", "references", "other")}
    headings = [s for s in sentences if s["heading"] and s["text"]]
    current = ""
    if headings:
        for s in sentences:
            if s["heading"]:
                sec = _heading_section(s["text"])
                if sec:
                    current = sec
                    if sec in ("references",):
                        s["_skip"] = True
                        continue
            if s.get("_skip"):
                continue
            sec = current or _section_of_text(s["text"]) or "other"
            sections.setdefault(sec, []).append(s)
    else:
        for s in sentences:
            sec = _section_of_text(s["text"]) or "other"
            sections[sec].append(s)
    for key in list(sections):
        sections[key] = [s for s in sections[key] if not s.get("_skip")]
    counts = {k: len(v) for k, v in sections.items()}
    return {"sentences": sentences, "sections": sections, "counts": counts,
            "headings_found": len(headings)}


def _term_freq(sentences):
    counter = Counter()
    for s in sentences:
        counter.update(set(words(s["text"])))
    return counter


def score_sentence(sentence, section, tf, used_tokens=None):
    tokens = words(sentence["text"])
    score = sum(math.log(1 + tf.get(t, 0)) for t in set(tokens)) / math.sqrt(max(8, len(tokens)))
    score += 0.35 if sentence.get("has_number") else 0.0
    score += 0.15 if sentence.get("future") and section == "limitations" else 0.0
    score += 0.1 if len(sentence["text"]) <= 180 else -0.05
    if sentence.get("uncertain") and section == "results":
        score -= 0.05
    if used_tokens and jaccard(tokens, used_tokens) > 0.72:
        score -= 0.6
    return score


def pick(section_sentences, k, tf, used_texts, numeric_bias=False):
    ranked = []
    for s in section_sentences:
        if s["text"] in used_texts:
            continue
        score = score_sentence(s, "", tf)
        if numeric_bias and s.get("has_number"):
            score += 0.45
        ranked.append((score, s))
    ranked.sort(key=lambda x: (-x[0], x[1]["loc"], x[1]["text"]))
    picked = []
    for score, s in ranked:
        if any(jaccard(words(s["text"]), words(p["text"])) > 0.7 for p in picked):
            continue
        picked.append(s)
        if len(picked) >= k:
            break
    return picked


LABELS = {
    "question": ("研究问题", "Research question"),
    "background": ("背景", "Background"),
    "methods": ("方法", "Methods"),
    "results": ("结果", "Results"),
    "discussion": ("讨论", "Discussion"),
    "limitations": ("局限", "Limitations"),
    "conclusion": ("结论", "Conclusion"),
    "abstract": ("摘要", "Abstract"),
    "other": ("要点", "Key point"),
}


def short_title(claim, lang="zh", max_chars=24):
    """Turn a claim such as ``结果｜某某显著提高`` into a readable slide title."""
    text = one_line(str(claim or ""))
    if not text:
        return text
    # drop a "section label |" prefix when a real claim follows
    m = re.match(r"^([^｜|]{1,8})\s*[｜|]\s*(.+)$", text)
    if m and len(m.group(2).strip()) >= 4:
        text = m.group(2).strip()
    # drop a result lead-in that would otherwise become the whole title
    text = re.sub(
        r"^(?:研究(?:结果)?|结果|数据|分析)(?:表明|显示|发现)[，,：:]?\s*",
        "", text, flags=re.I)
    limit = max_chars if lang == "zh" else max_chars * 3
    if len(text) > limit:
        # prefer a complete clause up to a Chinese/English comma
        cut = None
        for mm in re.finditer(r"[，,；;：:]", text):
            if 10 <= mm.start() <= limit:
                cut = mm.start()
        if cut:
            text = text[:cut]
        else:
            text = truncate(text, limit, ellipsis="…")
    return text.strip(" ，,。.;；:：")


def make_claim(sentence, section, lang="zh", max_chars=None):
    if max_chars is None:
        max_chars = 30 if lang == "zh" else 88
    text = clean_sentence(sentence["text"]) if sentence else ""
    if not text:
        label = LABELS.get(section, ("要点", "Key point"))[0 if lang == "zh" else 1]
        return label
    # keep the informative clause after a colon when present
    m = re.match(r"^(.{0,30}?)[：:]\s*(.{10,})$", text)
    if m and len(m.group(2)) >= 10:
        text = m.group(2)
    # drop common lead-ins so the claim leads with content
    text = re.sub(
        r"^(?:本文|本研究|我们|作者|该研究|研究(?:结果)?(?:表明|显示|发现)|结果(?:表明|显示)|"
        r"研究发现|数据显示|分析(?:表明|显示)|"
        r"this (?:study|paper|work)|we|our (?:study|results?)|"
        r"the (?:results?|findings?)|results? (?:show|indicate|suggest)(?:ed)? that)\s*[，,]?\s*",
        "", text, flags=re.I,
    )
    text = truncate(text, max_chars, ellipsis="").strip(" ，,。.;；:：")
    label = LABELS.get(section, ("要点", "Key point"))[0 if lang == "zh" else 1]
    if not text:
        return label
    sep = "｜" if lang == "zh" else " | "
    claim = label + sep + text
    if len(claim) > max_chars + 8:
        claim = truncate(claim, max_chars + 8, ellipsis="")
    return claim


def make_bullet(sentence, lang="zh", max_chars=None, include_locator=True):
    if max_chars is None:
        max_chars = 78 if lang == "zh" else 170
    text = clean_sentence(sentence["text"])
    text = truncate(text, max_chars, ellipsis="…")
    loc = sentence.get("loc", "")
    sid = sentence.get("source_id", "")
    if include_locator and sid:
        text += " [%s%s]" % (sid, ("·" + loc) if loc else "")
    return text


def strip_locator(text):
    return re.sub(r"\s*\[S\d+(?:·[^\]]*)?\]\s*$", "", str(text)).strip()


def locator_tag(sentence):
    return "[%s%s]" % (sentence.get("source_id", ""),
                       ("·" + sentence["loc"]) if sentence.get("loc") else "")


def quote_of(sentence, max_chars=240):
    return truncate(sentence.get("text", ""), max_chars, ellipsis="…")


def find_support_for_title(title, corpus, limit=3, prefer_future=True):
    title_tokens = [t for t in words(title) if len(t) > 1 and t not in
                    ("结论", "方法", "结果", "背景", "讨论", "要点", "学术", "汇报", "下一步", "工作",
                     "展望", "建议", "conclusion", "method", "result", "background", "discussion",
                     "next", "steps", "work", "future", "summary")]
    sentences = iter_sentences(corpus)
    tf = _term_freq(sentences)
    scored = []
    for s in sentences:
        toks = words(s["text"])
        overlap = len(set(title_tokens) & set(toks))
        score = overlap * 1.4 + score_sentence(s, "other", tf) * 0.4
        if prefer_future and s.get("future"):
            score += 1.2
        if s.get("has_number"):
            score += 0.15
        if overlap == 0 and not (prefer_future and s.get("future")):
            score -= 1.5
        scored.append((score, s))
    scored.sort(key=lambda x: (-x[0], x[1]["loc"]))
    out = []
    for score, s in scored:
        if score <= 0:
            continue
        if any(jaccard(words(s["text"]), words(o["text"])) > 0.75 for o in out):
            continue
        out.append(s)
        if len(out) >= limit:
            break
    return out


def best_result_sentence(sections, used_texts=None):
    used_texts = used_texts or set()
    results = sections.get("results") or []
    candidates = [s for s in results if s.get("has_number") and s["text"] not in used_texts]
    if not candidates:
        candidates = [s for s in results if s["text"] not in used_texts]
    if not candidates:
        return None
    tf = _term_freq(results)
    candidates.sort(key=lambda s: (-score_sentence(s, "results", tf), s["loc"]))
    return candidates[0]


def coverage(corpus, cited_unit_ids):
    units = corpus.get("units", [])
    cited = set(cited_unit_ids)
    uncovered = [u for u in units if u["id"] not in cited and u.get("text", "").strip()]
    materials_total = len(corpus.get("sources", []))
    materials_cited = len({u["source_id"] for u in units if u["id"] in cited})
    return {
        "materials": materials_total,
        "materials_cited": materials_cited,
        "units": len(units),
        "units_cited": len([u for u in units if u["id"] in cited]),
        "uncovered_units": len(uncovered),
        "uncovered": [{"id": u["id"], "source": u["source"], "loc": u["loc"],
                       "preview": truncate(u.get("text", ""), 100)} for u in uncovered[:20]],
        "note": "coverage counts source units used verbatim or cited on a slide; "
                "uncovered units are listed honestly rather than claimed as used",
    }
