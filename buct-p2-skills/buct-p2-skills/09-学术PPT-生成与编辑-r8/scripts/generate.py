"""generate.py - build an editable academic deck from discovered materials.

Design rules:
* use the organizer template's masters/layouts and chrome (footer, slide no.)
* every content sentence is extractive and carries a source locator
* charts/tables use actual numeric data only; no placeholder images or curves
* fixed slide counts are honoured exactly
* speaker notes are real notes-slide text, not on-slide clutter
"""

import re
from pathlib import Path

from core import ensure_dir, one_line, truncate, write_text, json_dumps
import content
import deckops
from deckops import PPTX_AVAILABLE, Inches, Pt


ROLE_LABELS_ZH = {
    "title": "封面", "agenda": "汇报路线", "question": "研究问题", "background": "研究背景",
    "methods": "研究方法", "methods_detail": "方法细节", "results": "主要结果",
    "results_detail": "结果详述", "data_table": "关键数据", "discussion": "讨论",
    "limitations": "局限与不确定性", "conclusion": "结论", "sources": "来源与核验",
    "qa": "讨论与提问", "summary": "核心结论", "divider": "章节", "extra": "补充结果",
}
ROLE_LABELS_EN = {
    "title": "Title", "agenda": "Roadmap", "question": "Research question", "background": "Background",
    "methods": "Methods", "methods_detail": "Method details", "results": "Results",
    "results_detail": "Results in detail", "data_table": "Key data", "discussion": "Discussion",
    "limitations": "Limitations & uncertainty", "conclusion": "Conclusion", "sources": "Sources",
    "qa": "Discussion", "summary": "Key findings", "divider": "Section", "extra": "Additional results",
}

META_LIMITATIONS_ZH = [
    "本演示为抽取式自动汇总，未引入输入材料之外的结论、数值或曲线。",
    "未进行外部检索或事实核查；每条要点以来源定位为准。",
    "图表只使用输入表格中的数值；没有表格支撑的关系不做图示。",
    "自动生成的版式与讲稿需作者按目标受众复核后定稿。",
]
META_LIMITATIONS_EN = [
    "This deck is an extractive summary; no conclusion, number or curve outside the inputs was added.",
    "No external search or fact checking was performed; each bullet carries a source locator.",
    "Charts use numeric values from input tables only; relationships without tabular data are not drawn.",
    "Automatically generated layout and notes require author review before delivery.",
]


class Generator:
    def __init__(self, prs, corpus, reqs, work_dir, output_dir, template_abs="",
                 using_template=False, donor_slide=None, existing_mode=False):
        self.prs = prs
        self.corpus = corpus
        self.reqs = reqs
        self.work_dir = Path(work_dir)
        self.output_dir = Path(output_dir)
        self.template_abs = template_abs
        self.using_template = using_template
        self.donor_slide = donor_slide
        self.existing_mode = existing_mode
        self.lang = reqs.get("language") or "zh"
        self.theme = deckops.theme_info(prs)
        self.slide_w, self.slide_h = deckops.slide_size(prs)
        self.sw, self.sh = deckops.inches(self.slide_w), deckops.inches(self.slide_h)
        self.detected = content.detect_sections(corpus)
        self.sections = self.detected["sections"]
        self.tf = content._term_freq(self.detected["sentences"])
        self.used_texts = set()
        self.cited_units = set()
        self.uncertainties = []
        self.warnings = []
        self.figure_count = 0
        self.table_count = 0
        self.figures = []
        self.tables_placed = []
        self.chart_tables_used = set()
        self.drop_records = []
        self.slide_records = []

    # ------------------------------------------------------------------
    # role allocation
    # ------------------------------------------------------------------
    def roles_for(self, n, include_title=True):
        if n <= 0:
            return []
        if n == 1:
            return ["summary"]
        if n == 2:
            return ["title", "summary"] if include_title else ["summary", "extra"] if n == 2 else ["summary"]
        if n == 3:
            return (["title"] if include_title else []) + ["results", "conclusion"]
        if n == 4:
            return (["title"] if include_title else []) + ["methods", "results", "conclusion"]
        if n == 5:
            return (["title"] if include_title else []) + ["question", "methods", "results", "conclusion"]
        roles = []
        if include_title:
            roles.append("title")
        if n >= 13 and include_title:
            roles.append("agenda")
        roles.append("question")
        if n >= 11:
            roles.append("background")
        roles.append("methods")
        if n >= 12:
            roles.append("methods_detail")
        roles.append("results")
        if n >= 9:
            roles.append("results_detail")
        if n >= 7 and self._best_table() is not None:
            roles.append("data_table")
        if n >= 8:
            roles.append("discussion")
        if n >= 7:
            roles.append("limitations")
        roles.append("conclusion")
        if n >= 6:
            roles.append("sources")
        if n >= 14:
            roles.append("qa")
        # fixed count: drop low-priority optional roles. A real data table is
        # kept ahead of narrative extras because it is direct evidence.
        drop_order = ["agenda", "qa", "background", "methods_detail", "results_detail",
                      "discussion", "limitations", "data_table", "sources"]
        protected = {"title", "question", "methods", "results", "conclusion"}
        while len(roles) > n:
            dropped = False
            for role in drop_order:
                if role in roles and role not in protected:
                    roles.remove(role)
                    dropped = True
                    break
            if not dropped:
                roles = roles[:n]
                break
        # add extra result / appendix slides when content-rich
        extras = ["results_extra", "data_table_2", "appendix", "qa", "sources_detail"]
        while len(roles) < n:
            added = False
            for extra in extras:
                if extra == "data_table_2" and len(self.corpus.get("tables", [])) < 2:
                    continue
                if extra in ("qa", "sources_detail") and extra in roles:
                    continue
                insert_at = len(roles)
                for i, role in enumerate(roles):
                    if role in ("sources", "qa"):
                        insert_at = i
                        break
                roles.insert(insert_at, extra)
                added = True
                break
            if not added:
                roles.insert(max(1, len(roles) - 1), "extra")
        return roles[:n]

    def _best_table(self):
        best = None
        best_score = -1
        for table in self.corpus.get("tables", []):
            headers = table.get("headers") or []
            rows = table.get("rows") or []
            if len(headers) < 2 or len(rows) < 2:
                continue
            numeric = deckops.numeric_table(table)
            score = (2 if numeric else 0) + min(len(rows), 10) + min(len(headers), 5) * 0.5
            if score > best_score:
                best, best_score = table, score
        return best

    # ------------------------------------------------------------------
    # content per role
    # ------------------------------------------------------------------
    def _pick(self, section_names, k, numeric_bias=False, predicate=None):
        for name in section_names:
            pool = self.sections.get(name, [])
            if predicate:
                filtered = [s for s in pool if predicate(s)]
                if len(filtered) >= min(2, k):
                    pool = filtered
            picked = content.pick(pool, k, self.tf, self.used_texts, numeric_bias=numeric_bias)
            if picked:
                return picked
        return []

    def _mark_used(self, sentences):
        for s in sentences:
            self.used_texts.add(s["text"])
            if s.get("unit_id"):
                self.cited_units.add(s["unit_id"])
            if s.get("uncertain"):
                self.uncertainties.append({
                    "slide": None,
                    "source": s.get("source_id"),
                    "locator": s.get("loc"),
                    "quote": content.quote_of(s, 180),
                    "note": "source sentence contains an uncertainty/limitation marker",
                })

    def _bullets(self, sentences, max_chars=None, include_locator=True):
        blocks = []
        for s in sentences:
            blocks.append({
                "text": content.make_bullet(s, self.lang, max_chars, include_locator=False),
                "locator": content.locator_tag(s) if include_locator else "",
                "sentence": s,
            })
        return blocks

    def _spec(self, role):
        lang = self.lang
        if role in ("title",):
            title = self._deck_title()
            subtitle_bits = []
            if self.reqs.get("audience"):
                subtitle_bits.append(self.reqs["audience"])
            n_src = len(self.corpus.get("sources", []))
            subtitle_bits.append(("基于 %d 份输入材料" % n_src) if lang == "zh" else ("%d input sources" % n_src))
            if self.reqs.get("duration_minutes"):
                subtitle_bits.append(("约 %d 分钟" % self.reqs["duration_minutes"]) if lang == "zh"
                                     else ("~%d minutes" % self.reqs["duration_minutes"]))
            return {"role": role, "claim": title, "layout_role": "title",
                    "subtitle": " · ".join(subtitle_bits), "bullets": [],
                    "notes": [], "sources": [], "title": title}

        if role == "summary":
            picks = []
            picks += self._pick(["conclusion"], 1)
            picks += self._pick(["results"], 2, numeric_bias=True)
            picks += self._pick(["discussion", "question"], 1)
            picks = picks[:4]
            self._mark_used(picks)
            title = self._deck_title() if self.reqs.get("slide_count") == 1 else self._label("summary")
            return {"role": role, "claim": title, "layout_role": "content",
                    "bullets": self._bullets(picks), "notes": picks, "sources": picks,
                    "title": title}

        if role == "agenda":
            return {"role": role, "claim": self._label("agenda"), "layout_role": "content",
                    "bullets": [], "notes": [], "sources": [], "title": self._label("agenda"),
                    "is_agenda": True}

        if role == "question":
            picks = self._pick(["question"], 3,
                               predicate=lambda s: bool(re.search(
                                   r"(研究问题|目的|目标|本文|本研究|aim|objective|investigate|examine|ask|hypothesis|question)",
                                   s["text"], re.I)))
            if not picks:
                picks = self._pick(["abstract", "background", "other"], 3)
            self._mark_used(picks)
            claim = content.make_claim(picks[0], "question", lang) if picks else self._label("question")
            return self._spec_from_picks(role, "question", claim, picks)

        if role == "background":
            picks = self._pick(["background", "abstract", "other"], 3)
            self._mark_used(picks)
            claim = content.make_claim(picks[0], "background", lang) if picks else self._label("background")
            return self._spec_from_picks(role, "background", claim, picks)

        if role in ("methods", "methods_detail"):
            picks = self._pick(["methods", "other"], 4)
            picks.sort(key=lambda s: s.get("order", 0))
            self._mark_used(picks)
            claim = content.make_claim(picks[0], "methods", lang) if picks else self._label("methods")
            if picks:
                claim = self._label("methods") + ("｜" if lang == "zh" else " | ") + truncate(
                    re.sub(r"^(方法|methods?)\s*[：:]\s*", "", claim, flags=re.I), 30 if lang == "zh" else 86,
                    ellipsis="")
            return self._spec_from_picks(role, "methods", claim, picks)

        if role in ("results", "results_detail", "results_extra", "extra"):
            picks = self._pick(["results"], 3, numeric_bias=True)
            if not picks:
                picks = self._pick(["other", "abstract"], 3, numeric_bias=True)
            picks.sort(key=lambda s: s.get("order", 0))
            self._mark_used(picks)
            claim = content.make_claim(picks[0], "results", lang) if picks else self._label("results")
            spec = self._spec_from_picks(role, "results", claim, picks)
            if role == "results":
                spec["chart_table"] = self._chart_table()
            return spec

        if role in ("data_table", "data_table_2"):
            table = self._best_table()
            if role == "data_table_2":
                candidates = [t for t in self.corpus.get("tables", []) if t is not table]
                table = candidates[0] if candidates else table
            if table is None:
                return self._spec("extra")
            numeric = deckops.numeric_table(table)
            label = numeric["value_column"] if numeric else (table.get("headers") or ["数据"])[0]
            claim = (self._label("data_table") + "｜" + truncate(str(label), 30, ellipsis=""))
            spec = {"role": role, "claim": claim, "layout_role": "content",
                    "bullets": [], "notes": [], "sources": [], "title": claim,
                    "table": table}
            return spec

        if role == "discussion":
            picks = self._pick(["discussion"], 3)
            if not picks:
                picks = self._pick(["results"], 3)
            self._mark_used(picks)
            claim = content.make_claim(picks[0], "discussion", lang) if picks else self._label("discussion")
            return self._spec_from_picks(role, "discussion", claim, picks)

        if role == "limitations":
            picks = self._pick(["limitations"], 3)
            meta = False
            if len(picks) < 1:
                meta = True
            self._mark_used(picks)
            blocks = self._bullets(picks) if picks else []
            meta_lines = META_LIMITATIONS_ZH if lang == "zh" else META_LIMITATIONS_EN
            for line in meta_lines:
                blocks.append({"text": line, "locator": "", "sentence": None, "generated": True})
            claim = (self._label("limitations") + ("｜原文局限与生成边界" if lang == "zh" else " | source caveats & generation limits")
                     if meta else (content.make_claim(picks[0], "limitations", lang) if picks else self._label("limitations")))
            if picks and not meta:
                claim = content.make_claim(picks[0], "limitations", lang)
            return {"role": role, "claim": claim, "layout_role": "content",
                    "bullets": blocks, "notes": picks, "sources": picks,
                    "title": claim, "meta_limitations": meta}

        if role == "conclusion":
            picks = self._pick(["conclusion"], 3)
            if not picks:
                picks = self._pick(["results", "discussion"], 3, numeric_bias=True)
            self._mark_used(picks)
            claim = content.make_claim(picks[0], "conclusion", lang) if picks else self._label("conclusion")
            return self._spec_from_picks(role, "conclusion", claim, picks)

        if role in ("sources", "sources_detail"):
            return {"role": role, "claim": self._label("sources"), "layout_role": "content",
                    "bullets": [], "notes": [], "sources": [], "title": self._label("sources"),
                    "is_sources": True}

        if role == "qa":
            picks = []
            picks += self._pick(["results"], 2, numeric_bias=True)
            self._mark_used(picks)
            return {"role": role, "claim": self._label("qa"), "layout_role": "content",
                    "bullets": self._bullets(picks), "notes": picks, "sources": picks,
                    "title": self._label("qa"), "is_qa": True}

        if role == "divider":
            return {"role": role, "claim": self._label("divider"), "layout_role": "section",
                    "bullets": [], "notes": [], "sources": [], "title": self._label("divider")}

        return self._spec("extra")

    def _spec_from_picks(self, role, section, claim, picks):
        return {"role": role, "claim": claim, "layout_role": "content",
                "bullets": self._bullets(picks), "notes": picks, "sources": picks,
                "title": content.short_title(claim, self.lang), "section": section}

    def _label(self, role):
        labels = ROLE_LABELS_ZH if self.lang == "zh" else ROLE_LABELS_EN
        return labels.get(role, labels.get("extra"))

    def _deck_title(self):
        title = one_line(self.reqs.get("title") or "")
        if title and not re.match(r"^(任务|编辑任务|task|assignment|prompt|说明|要求)$", title, re.I):
            return truncate(title, 90, ellipsis="")
        sources = self.corpus.get("sources", [])
        if sources:
            candidate = one_line(sources[0].get("title") or "")
            if len(candidate) >= 6:
                return truncate(candidate, 90, ellipsis="")
        return "学术汇报" if self.lang == "zh" else "Academic presentation"

    def _chart_table(self):
        for table in self.corpus.get("tables", []):
            key = table.get("id") or table.get("source_loc")
            if key in self.chart_tables_used:
                continue
            numeric = deckops.numeric_table(table)
            if numeric:
                self.chart_tables_used.add(key)
                return table
        return None

    # ------------------------------------------------------------------
    # build all specs
    # ------------------------------------------------------------------
    def _specified_page(self, page, index):
        claim = page["claim"].strip()
        role = str(page.get("role") or page.get("title") or claim)
        refs = [r for r in (page.get("refs") or []) if isinstance(r, dict)]
        sources = []
        errors = self.reqs.setdefault("page_errors", [])
        for ref in refs or [{"quote": claim}]:
            quote = ref.get("quote") or claim
            unit = next((u for u in self.corpus["units"]
                         if (not ref.get("file") or ref["file"] == u["source"])
                         and quote in u["text"]), None)
            if unit:
                sources.append(dict(unit, unit_id=unit["id"], text=quote))
            elif refs:
                errors.append("page %d has an unmatched reference" % index)
        if not sources:
            sources.append(dict(source_id="case", source="case.json",
                                loc="pages[%d]" % (index - 1), text=claim))
        spec = dict(role=role, title=page.get("title") or role, claim=claim,
                    bullets=[dict(text=claim, locator="", sentence=sources[0])],
                    sources=sources, notes=sources, script=page.get("notes"),
                    requested_image=page.get("image"), caption=page.get("caption"))
        if page.get("table"):
            tables = [t for t in self.corpus["tables"] if t["source"] == page["table"]]
            if len(tables) == 1:
                spec["table"] = dict(tables[0], title=page.get("caption") or role)
                spec["title"] = role + "  " + claim if role != claim else claim
            else:
                errors.append("page %d needs a unique source table" % index)
        return spec

    def build_specs(self):
        n = self.reqs.get("slide_count")
        if not n:
            n = min(12, max(5, 6 + len(self.sections.get("results", [])) // 3))
            self.reqs["slide_count"] = n
        n = int(n)
        include_title = not self.existing_mode
        roles = self.roles_for(n, include_title=include_title)
        specs = []
        if self.reqs.get("specified_pages"):
            specs = [self._specified_page(page, i)
                     for i, page in enumerate(self.reqs["specified_pages"], 1)]
            roles = []
        for role in roles:
            spec = self._spec(role)
            # replace empty content roles with an honest meta slide or source slide
            if spec is None:
                spec = self._fallback_spec(role)
            if role not in ("title", "sources", "qa", "agenda", "limitations", "data_table", "data_table_2") \
                    and not spec.get("bullets") and not spec.get("table"):
                spec = self._fallback_spec(role)
            specs.append(spec)
        # fixed count guard
        while len(specs) < n:
            specs.insert(max(1, len(specs) - 1), self._fallback_spec("extra"))
        specs = specs[:n]
        # agenda bullets from final claims
        for spec in specs:
            if spec.get("is_agenda"):
                lines = []
                for i, other in enumerate(specs, 1):
                    if other.get("role") in ("agenda", "sources", "qa", "title"):
                        continue
                    lines.append("%d. %s" % (i, truncate(other["claim"], 46, ellipsis="…")))
                spec["bullets"] = [{"text": line, "locator": "", "sentence": None} for line in lines[:8]]
        # source slide bullets
        for spec in specs:
            if spec.get("is_sources"):
                spec["bullets"] = self._source_bullets()
        # transitions
        for i, spec in enumerate(specs):
            spec["next_claim"] = specs[i + 1]["claim"] if i + 1 < len(specs) else ""
            spec["page_no"] = i + 1
        self.specs = specs
        return specs

    def _fallback_spec(self, role):
        label = self._label(role) if role in ROLE_LABELS_ZH else self._label("extra")
        picks = []
        if self.corpus.get("units"):
            picks = self._pick(["other", "abstract", "background", "results"], 2, numeric_bias=True)
            self._mark_used(picks)
        blocks = self._bullets(picks) if picks else []
        if not blocks:
            blocks = [{"text": ("材料中未找到该页可引用的内容；本页未作推断。" if self.lang == "zh"
                               else "No citable material was found for this slide; no inference was added."),
                       "locator": "", "sentence": None, "generated": True}]
        return {"role": role, "claim": label, "layout_role": "content",
                "bullets": blocks, "notes": picks, "sources": picks, "title": label}

    def _source_bullets(self):
        blocks = []
        for src in self.corpus.get("sources", [])[:10]:
            bits = ["%s｜%s" % (src["id"], src["path"])]
            bits.append(src["kind"].upper())
            if src.get("pages"):
                bits.append(("%d 页" % src["pages"]) if self.lang == "zh" else ("%d pages" % src["pages"]))
            else:
                bits.append(("%d 个单元" % src.get("units", 0)) if self.lang == "zh" else ("%d units" % src.get("units", 0)))
            if src.get("warnings"):
                bits.append(("注意：%s" % truncate(src["warnings"][0], 40)) if self.lang == "zh"
                            else ("note: %s" % truncate(src["warnings"][0], 40)))
            blocks.append({"text": " · ".join(bits), "locator": "", "sentence": None,
                           "source_id": src["id"]})
        if not blocks:
            blocks.append({"text": ("未发现可读材料。" if self.lang == "zh" else "No readable sources found."),
                           "locator": "", "sentence": None, "generated": True})
        return blocks

    # ------------------------------------------------------------------
    # rendering
    # ------------------------------------------------------------------
    def render(self):
        specs = self.specs
        total = len(specs)
        for spec in specs:
            self._render_one(spec, total)
        deckops.refresh_slide_numbers(self.prs)
        return specs

    def _chrome_top(self, slide, layout):
        candidates = []
        for obj in (slide, layout):
            try:
                for shape in obj.shapes:
                    info = deckops.ph_info(shape)
                    if info and info["type"] == "FOOTER":
                        candidates.append(shape.top)
            except Exception:  # noqa: BLE001
                pass
        if candidates:
            return min(deckops.inches(t) for t in candidates)
        return self.sh - 0.42

    def _add_slide(self, layout_role):
        layout = deckops.choose_layout(self.prs, layout_role)
        donor = self.donor_slide
        before = len(self.prs.slides)
        slide = self.prs.slides.add_slide(layout)
        deckops.ensure_unique_partname(slide.part)
        if donor is not None:
            try:
                if deckops.slide_id(donor) != deckops.slide_id(slide):
                    deckops.copy_chrome(donor, slide)
            except Exception:  # noqa: BLE001
                pass
        elif layout is not None:
            deckops.copy_chrome(layout, slide)
        return slide

    def _render_one(self, spec, total):
        role = spec.get("role")
        layout_role = "title" if role == "title" else ("section" if spec.get("layout_role") == "section" else "content")
        slide = self._add_slide(layout_role)
        spec["rendered_index"] = len(self.prs.slides)
        spec["slide_id"] = deckops.slide_id(slide)
        if role == "title":
            self._render_title(slide, spec)
        else:
            self._render_content(slide, spec)
        if spec.get("requested_image") and not spec.get("figure"):
            self.reqs.setdefault("page_errors", []).append(
                "page %s could not place %s" % (spec["page_no"], spec["requested_image"]))
        if spec.get("table") and ("requested_image" in spec) and (
                not spec.get("table_placed") or spec["table_placed"].get("truncated")):
            self.reqs.setdefault("page_errors", []).append("incomplete table on page %s" % spec["page_no"])
        self._render_notes(slide, spec)
        try:
            deckops.refresh_slide_numbers(self.prs)
        except Exception:  # noqa: BLE001
            pass
        # page number fallback
        if role != "title":
            self._page_number(slide, spec.get("page_no") or len(self.prs.slides), total)
        self.slide_records.append({
            "index": len(self.prs.slides),
            "slide_id": spec.get("slide_id"),
            "role": role,
            "claim": spec.get("claim"),
            "layout": deckops.slide_layout_name(slide),
            "title": deckops.title_text(slide),
            "notes_chars": len(deckops.notes_text(slide)),
            "bullets": [b.get("text", "") for b in spec.get("bullets", [])],
            "sources": self._source_tags(spec.get("sources", [])),
        })

    def _set_title(self, slide, text, title_slide=False, box=None):
        shape = deckops.title_shape(slide)
        text = truncate(one_line(text), 110 if self.lang == "en" else 64, ellipsis="…")
        if shape is None:
            if box is None:
                box = {"left": 0.6, "top": 0.42, "width": self.sw - 1.2, "height": 0.85}
            shape = slide.shapes.add_textbox(Inches(box["left"]), Inches(box["top"]),
                                             Inches(box["width"]), Inches(box["height"]))
            shape.name = "Title (added)"
            tf = shape.text_frame
            tf.word_wrap = True
            deckops.set_paragraphs(tf, [{"text": text, "size": 34 if title_slide else 28, "bold": True}],
                                   theme_font=self.theme.get("major_ea") or self.theme.get("major_latin"),
                                   theme_ea=self.theme.get("major_ea"))
        else:
            deckops.set_shape_text(shape, text)
        if not self.using_template:
            if title_slide:
                left = max(0.6, (self.sw - min(10.8, self.sw - 1.4)) / 2.0)
                shape.left = Inches(left)
                shape.top = Inches(2.05)
                shape.width = Inches(min(10.8, self.sw - 1.4))
                shape.height = Inches(1.25)
            else:
                shape.left = Inches(0.55)
                shape.top = Inches(0.32)
                shape.width = Inches(self.sw - 1.1)
                shape.height = Inches(0.82)
        deckops.fit_shape_text(shape, max_pt=36 if title_slide else 30,
                               min_pt=18 if title_slide else 15,
                               default_pt=32 if title_slide else 26, force=True)
        return shape

    def _subtitle_shape(self, slide, top, width, height=0.6):
        for shape in slide.shapes:
            info = deckops.ph_info(shape)
            if info and info["type"] == "SUBTITLE":
                return shape
        shape = slide.shapes.add_textbox(Inches(0.7), Inches(top), Inches(width), Inches(height))
        shape.name = "Subtitle (added)"
        return shape

    def _render_title(self, slide, spec):
        title_shape = self._set_title(slide, spec.get("title") or spec.get("claim"), title_slide=True)
        box = deckops.shape_box(title_shape)
        sub = self._subtitle_shape(slide, box["top"] + box["height"] + 0.15, min(10.0, self.sw - 1.4))
        if not self.using_template:
            sub.left = Inches(max(0.7, (self.sw - min(9.0, self.sw - 1.4)) / 2.0))
            sub.top = Inches(box["top"] + box["height"] + 0.18)
            sub.width = Inches(min(9.0, self.sw - 1.4))
            sub.height = Inches(0.55)
        deckops.set_paragraphs(sub.text_frame, [{"text": spec.get("subtitle", ""), "size": 18}],
                               theme_font=self.theme.get("minor_ea") or self.theme.get("minor_latin"),
                               theme_ea=self.theme.get("minor_ea"))
        try:
            sub.text_frame.word_wrap = True
        except Exception:  # noqa: BLE001
            pass
        self._source_footer(slide, [], spec, title=True)
        self._decorate_default(slide, box)

    def _render_content(self, slide, spec):
        title_shape = self._set_title(slide, spec.get("title") or spec.get("claim"))
        tbox = deckops.shape_box(title_shape)
        content_top = max(1.05, tbox["top"] + tbox["height"] + 0.10)
        footer_y = self._chrome_top(slide, slide.slide_layout) - 0.30
        content_bottom = min(self.sh - 0.55, footer_y - 0.05)
        content_h = max(1.2, content_bottom - content_top)
        left = 0.55
        width = self.sw - 1.1

        layout = slide.slide_layout
        body_shape = deckops.body_shape(slide)
        body_box = deckops.shape_box(body_shape) if body_shape is not None else None
        if body_box and body_box["width"] > 1.0 and body_box["height"] > 1.0:
            left = max(0.35, body_box["left"])
            width = min(self.sw - left - 0.35, max(width * 0.7, body_box["width"]))
            content_top = max(content_top, body_box["top"])
            content_bottom = min(content_bottom, body_box["top"] + body_box["height"])
            content_h = max(1.2, content_bottom - content_top)

        # table slide
        if spec.get("table") is not None:
            self._render_table_slide(slide, spec, left, content_top, width, content_h)
            self._source_footer(slide, spec.get("sources", []), spec)
            self._decorate_default(slide, tbox)
            return

        chart_placed = False
        body_width = width
        if spec.get("chart_table") is not None:
            chart_w = width * 0.42
            body_width = max(3.6, width - chart_w - 0.18)
            chart_placed = self._render_chart(slide, spec, left + body_width + 0.18,
                                              content_top, chart_w, content_h)
            if not chart_placed:
                body_width = width

        blocks = spec.get("bullets", [])
        if spec.get("is_sources") or spec.get("is_agenda") or spec.get("is_qa"):
            include_loc = False
        else:
            include_loc = True
        # place image if no chart and a usable input image exists
        image_placed = False
        if not chart_placed and not spec.get("is_sources") and not spec.get("is_agenda"):
            img_w = max(2.6, width * 0.38)
            image_info = self._render_input_image(slide, spec, left + width - img_w,
                                                  content_top, img_w, content_h)
            if image_info:
                body_width = max(3.6, width - img_w - 0.18)
                image_placed = True

        if body_shape is None:
            body_shape = slide.shapes.add_textbox(Inches(left), Inches(content_top),
                                                  Inches(body_width), Inches(content_h))
            body_shape.name = "Body (added)"
            custom = True
        else:
            body_shape.left = Inches(left)
            body_shape.top = Inches(content_top)
            body_shape.width = Inches(body_width)
            body_shape.height = Inches(content_h)
            custom = False
        tf = body_shape.text_frame
        tf.word_wrap = True
        try:
            tf.margin_left = Inches(0.05)
            tf.margin_right = Inches(0.05)
            tf.margin_top = Inches(0.03)
            tf.margin_bottom = Inches(0.03)
        except Exception:  # noqa: BLE001
            pass
        # shrink-to-fit loop with bullet dropping
        current = blocks[:]
        chosen = None
        while current:
            deckops.set_bullet_blocks(tf, current, bullet=custom,
                                      theme_font=self.theme.get("minor_ea") or self.theme.get("minor_latin"),
                                      theme_ea=self.theme.get("minor_ea"),
                                      locator_pt=8.0)
            fit = deckops.fit_shape_text(body_shape, max_pt=20, min_pt=11, default_pt=18, force=True)
            if not fit.get("overflow"):
                chosen = fit
                break
            if len(current) > 1:
                dropped = current.pop()
                self.drop_records.append({"slide": spec.get("page_no"), "dropped": dropped.get("text", "")[:120],
                                          "reason": "text did not fit at minimum font size"})
                continue
            chosen = fit
            break
        if current is not blocks:
            spec["bullets"] = current
        spec["fit"] = chosen or {}
        self._source_footer(slide, spec.get("sources", []), spec,
                            include_locators=include_loc)
        self._decorate_default(slide, tbox)

    def _render_table_slide(self, slide, spec, left, top, width, height):
        table = spec["table"]
        headers = [str(h) for h in (table.get("headers") or [])][:6]
        rows = [[str(c) for c in row] for row in (table.get("rows") or [])]
        max_rows = 7
        box = {"left": left, "top": top, "width": width, "height": max(1.0, height - 0.55)}
        info = deckops.add_native_table(slide, headers, rows, box, theme=self.theme,
                                        font_size=10, max_rows=max_rows)
        if info:
            self.table_count += 1
            info["number"] = self.table_count
            info["source"] = table.get("source")
            info["source_id"] = table.get("source_id")
            self.tables_placed.append(info)
            caption = ("表%d｜%s" % (self.table_count, table.get("title") or table.get("source_loc") or
                                     "、".join(headers[:3])))
            if info.get("truncated"):
                caption += ("（前%d行）" % len(info["rows"])) if self.lang == "zh" else (" (first %d rows)" % len(info["rows"]))
            caption += "；来源：%s" % (table.get("source_id") or "")
            cbox = slide.shapes.add_textbox(Inches(left), Inches(top + height - 0.48),
                                            Inches(width), Inches(0.3))
            deckops.set_paragraphs(cbox.text_frame, [{"text": caption, "size": 9, "color": "666666"}],
                                   theme_font=self.theme.get("minor_latin"), theme_ea=self.theme.get("minor_ea"))
            spec["table_placed"] = info

    def _render_chart(self, slide, spec, left, top, width, height):
        if width < 2.2 or height < 1.6:
            return False
        table = spec.get("chart_table")
        data = deckops.numeric_table(table) if table else None
        if not data:
            return False
        self.figure_count += 1
        box = {"left": left, "top": top, "width": width, "height": height}
        tag = "%s %s" % (table.get("source_id") or "", table.get("source_loc") or "table")
        info = deckops.add_native_chart(slide, data, box, number=self.figure_count,
                                        theme=self.theme, caption_source=tag, lang=self.lang)
        info["source"] = table.get("source")
        info["source_id"] = table.get("source_id")
        self.figures.append(info)
        spec["figure"] = info
        return True

    def _render_input_image(self, slide, spec, left, top, width, height):
        if width < 2.0 or height < 1.5:
            return None
        candidates = []
        for mat in self.corpus.get("materials", []):
            if mat.get("kind") != "image":
                continue
            if "requested_image" in spec:
                if mat["rel"] == spec["requested_image"]:
                    candidates.append(mat)
                continue
            name = mat.get("name", "").lower()
            if not re.search(r"(fig|figure|chart|plot|graph|示意|图)", name):
                continue
            if mat.get("size", 0) and mat.get("size", 0) < 8000:
                continue
            candidates.append(mat)
        if not candidates:
            return None
        mat = sorted(candidates, key=lambda m: m["rel"])[0]
        path = mat.get("abs")
        if not path or not Path(path).exists():
            return None
        self.figure_count += 1
        cap_h = 0.3
        pic_box = {"left": left, "top": top, "width": width, "height": max(0.8, height - cap_h)}
        try:
            pic = deckops.add_picture_fit(slide, path, pic_box, mode="fit",
                                          name="Figure %d" % self.figure_count,
                                          alt="source: %s" % mat["rel"])
        except Exception as exc:  # noqa: BLE001
            self.warnings.append("failed to place input image %s: %s" % (mat["rel"], exc))
            self.figure_count -= 1
            return None
        caption = "图%d｜%s（来源：%s）" % (self.figure_count, Path(mat["rel"]).stem, mat.get("id"))
        if spec.get("caption"):
            caption = "%s  (%s)" % (spec["caption"], mat.get("id"))
        cbox = slide.shapes.add_textbox(Inches(left), Inches(top + height - cap_h),
                                        Inches(width), Inches(cap_h))
        deckops.set_paragraphs(cbox.text_frame, [{"text": caption, "size": 9, "color": "666666"}],
                               theme_font=self.theme.get("minor_latin"), theme_ea=self.theme.get("minor_ea"))
        info = {"kind": "image", "number": self.figure_count, "source": mat["rel"],
                "source_id": mat.get("id"), "path": mat["rel"], "caption": caption}
        self.figures.append(info)
        spec["figure"] = info
        return info

    def _source_tags(self, sentences):
        tags = []
        for s in sentences:
            if not isinstance(s, dict):
                continue
            sid = s.get("source_id")
            if not sid:
                continue
            loc = s.get("loc") or ""
            tag = "%s %s" % (sid, loc)
            if tag not in tags:
                tags.append(tag)
        if not tags:
            tags = [src["id"] for src in self.corpus.get("sources", [])[:3]]
        return tags[:6]

    def _source_footer(self, slide, sentences, spec, title=False, include_locators=True):
        tags = self._source_tags(sentences)
        if title or not tags:
            srcs = self.corpus.get("sources", [])
            if srcs:
                text = ("材料：%s–%s" % (srcs[0]["id"], srcs[-1]["id"])) if len(srcs) > 1 else ("材料：%s" % srcs[0]["id"])
                if self.lang == "en":
                    text = ("Sources: %s–%s" % (srcs[0]["id"], srcs[-1]["id"])) if len(srcs) > 1 else ("Source: %s" % srcs[0]["id"])
            else:
                text = "来源：无可读材料" if self.lang == "zh" else "Sources: none readable"
        else:
            label = "来源" if self.lang == "zh" else "Sources"
            text = "%s：%s" % (label, "；".join(tags[:5]))
            if len(tags) > 5:
                text += (" 等" if self.lang == "zh" else " et al.")
        if len(text) > 170:
            text = truncate(text, 170, ellipsis="…")
        footer_y = self._chrome_top(slide, slide.slide_layout) - 0.30
        footer_y = max(0.3, min(self.sh - 0.38, footer_y))
        box = slide.shapes.add_textbox(Inches(0.55), Inches(footer_y), Inches(self.sw - 1.9), Inches(0.26))
        box.name = "Source footer"
        deckops.set_paragraphs(box.text_frame, [{"text": text, "size": 8.5, "color": "666666"}],
                               theme_font=self.theme.get("minor_latin"), theme_ea=self.theme.get("minor_ea"))
        try:
            box.text_frame.word_wrap = False
        except Exception:  # noqa: BLE001
            pass

    def _page_number(self, slide, index, total):
        for shape in slide.shapes:
            info = deckops.ph_info(shape)
            if info and info["type"] == "SLIDE_NUMBER":
                return
        footer_y = self._chrome_top(slide, slide.slide_layout) - 0.30
        footer_y = max(0.3, min(self.sh - 0.38, footer_y))
        box = slide.shapes.add_textbox(Inches(self.sw - 1.25), Inches(footer_y), Inches(0.8), Inches(0.24))
        box.name = "Page number"
        deckops.set_paragraphs(box.text_frame, [{"text": "%d / %d" % (index, total), "size": 8,
                                                 "color": "777777", "align": "r"}],
                               theme_font=self.theme.get("minor_latin"), theme_ea=self.theme.get("minor_ea"))

    def _decorate_default(self, slide, title_box):
        if self.using_template:
            return
        accents = self.theme.get("accents") or ["4472C4"]
        try:
            bar = slide.shapes.add_shape(1, Inches(title_box["left"]), Inches(title_box["top"] + title_box["height"] + 0.02),
                                         Inches(min(1.1, title_box["width"] * 0.2)), Inches(0.045))
            deckops._set_fill(bar, accents[0])
            deckops._set_line(bar, None)
        except Exception:  # noqa: BLE001
            pass

    def _render_notes(self, slide, spec):
        if isinstance(spec.get("script"), str) and spec["script"].strip():
            deckops.set_notes_text(slide, spec["script"])
            return
        lang = self.lang
        role = spec.get("role")
        n = self.reqs.get("slide_count") or len(self.specs or [])
        duration = self.reqs.get("duration_minutes")
        lines = []
        if duration:
            sec = max(15, int(round(duration * 60.0 / max(1, n))))
            lines.append(("建议时长：约 %d 秒。" % sec) if lang == "zh" else ("Suggested time: ~%d seconds." % sec))
        if role == "title":
            lines.append(("本汇报面向%s，共 %d 页。主线：研究问题 → 方法 → 结果 → 局限 → 结论。"
                          % (self.reqs.get("audience") or "听众", n)) if lang == "zh"
                         else ("Audience: %s. %d slides. Narrative: question → method → results → limitations → conclusion."
                               % (self.reqs.get("audience") or "audience", n)))
        else:
            lines.append(("本页主张：%s" % spec.get("claim")) if lang == "zh" else ("Slide claim: %s" % spec.get("claim")))
            picks = [s for s in spec.get("notes", []) if isinstance(s, dict)]
            if picks:
                lines.append("讲解要点：" if lang == "zh" else "Talking points:")
                for s in picks:
                    lines.append("· %s（%s）" % (content.quote_of(s, 240), content.locator_tag(s))
                                 if lang == "zh" else "· %s (%s)" % (content.quote_of(s, 260), content.locator_tag(s)))
            if spec.get("meta_limitations"):
                lines.append("本页包含生成过程边界说明，不代表论文作者观点。" if lang == "zh"
                             else "This slide states generation-process limits, not the authors' claims.")
            if spec.get("next_claim"):
                lines.append(("过渡：下一页“%s”。" % spec["next_claim"]) if lang == "zh"
                             else ("Transition: next slide, \"%s\"." % spec["next_claim"]))
        if spec.get("is_sources"):
            cov = content.coverage(self.corpus, self.cited_units)
            lines.append(("来源覆盖：材料 %d 份，已引用 %d 份；来源单元 %d 个，已引用 %d 个。未引用单元见 result.json 的 coverage。"
                          % (cov["materials"], cov["materials_cited"], cov["units"], cov["units_cited"])) if lang == "zh"
                         else ("Coverage: %d/%d materials cited; %d/%d units cited. Uncited units are listed in result.json."
                               % (cov["materials_cited"], cov["materials"], cov["units_cited"], cov["units"])))
        lines.append(("说明：以上内容为输入材料的抽取式汇总，未补充材料之外的数字或结论。"
                      "来源定位见每页页脚与 speaker_notes.md。") if lang == "zh"
                     else ("Note: content is extractive from the inputs; no outside numbers or conclusions were added. "
                           "See the source footer and speaker_notes.md."))
        text = "\n".join(lines)
        deckops.set_notes_text(slide, truncate(text, 1600, ellipsis="…"))


# ---------------------------------------------------------------------------
# entry helpers
# ---------------------------------------------------------------------------

def load_or_create_presentation(template_abs="", fallback_abs=""):
    if not PPTX_AVAILABLE:
        raise RuntimeError(deckops.PPTX_IMPORT_ERROR or "python-pptx unavailable")
    if fallback_abs:
        prs = deckops.Presentation(str(fallback_abs))
        return prs, bool(template_abs)
    if template_abs:
        prs = deckops.Presentation(str(template_abs))
        return prs, True
    prs = deckops.Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    # widen default placeholders on the existing layouts by overriding each new slide
    return prs, False


def generate_deck(corpus, reqs, template_abs, work_dir, output_dir,
                  existing_prs=None, existing_count=0):
    removed_samples = []
    if existing_prs is not None:
        prs = existing_prs
        using_template = True
        existing_mode = True
        donor = prs.slides[len(prs.slides) - 1] if len(prs.slides) else None
    else:
        prs, using_template = load_or_create_presentation(template_abs=template_abs)
        donor = prs.slides[0] if len(prs.slides) else None
        # A template may carry example pages. They are not part of the deliverable.
        for i in reversed(range(len(prs.slides))):
            try:
                removed_samples.append({"index": i + 1, "title": deckops.title_text(prs.slides[i])})
                deckops.delete_slide(prs, i)
            except Exception as exc:  # noqa: BLE001
                print("WARN: could not remove template sample slide %d: %s" % (i + 1, exc))
        existing_mode = False
    gen = Generator(prs, corpus, reqs, work_dir, output_dir, template_abs=template_abs,
                    using_template=using_template, donor_slide=donor,
                    existing_mode=existing_mode)
    gen.template_sample_slides_removed = removed_samples
    specs = gen.build_specs()
    gen.render()
    return prs, gen, specs


def render_custom_slide(prs, title, bullets, corpus, reqs, work_dir, output_dir,
                        position=None, donor_slide=None, lang="zh"):
    """Used by the editor for instruction-driven inserted pages."""
    theme = deckops.theme_info(prs)
    sw = deckops.inches(prs.slide_width)
    sh = deckops.inches(prs.slide_height)
    layout = deckops.choose_layout(prs, "content")
    slide = prs.slides.add_slide(layout)
    deckops.ensure_unique_partname(slide.part)
    if position is not None and position < len(prs.slides) - 1:
        deckops.move_slide(prs, len(prs.slides) - 1, position)
    if donor_slide is not None:
        deckops.copy_chrome(donor_slide, slide)
    else:
        deckops.copy_chrome(layout, slide)
    title_shape = deckops.title_shape(slide)
    if title_shape is None:
        title_shape = slide.shapes.add_textbox(Inches(0.6), Inches(0.4), Inches(sw - 1.2), Inches(0.8))
        title_shape.name = "Title (added)"
        deckops.set_paragraphs(title_shape.text_frame, [{"text": title, "size": 28, "bold": True}],
                               theme_font=theme.get("major_ea") or theme.get("major_latin"),
                               theme_ea=theme.get("major_ea"))
    else:
        deckops.set_shape_text(title_shape, title)
    deckops.fit_shape_text(title_shape, max_pt=30, min_pt=16, default_pt=26, force=True)
    body = deckops.body_shape(slide)
    top = max(1.15, deckops.shape_box(title_shape)["top"] + deckops.shape_box(title_shape)["height"] + 0.12)
    footer_y = sh - 0.7
    box = {"left": 0.55, "top": top, "width": sw - 1.1, "height": max(1.2, footer_y - top)}
    if body is None:
        body = slide.shapes.add_textbox(Inches(box["left"]), Inches(box["top"]),
                                        Inches(box["width"]), Inches(box["height"]))
        body.name = "Body (added)"
        custom = True
    else:
        body.left = Inches(box["left"])
        body.top = Inches(box["top"])
        body.width = Inches(box["width"])
        body.height = Inches(box["height"])
        custom = False
    blocks = []
    for b in bullets:
        if isinstance(b, dict):
            blocks.append(b)
        else:
            blocks.append({"text": str(b), "locator": "", "sentence": None})
    if not blocks:
        blocks = [{"text": ("材料中未找到与该页标题直接对应的内容，未作推断。" if lang == "zh"
                            else "No directly matching material was found; no inference was added."),
                   "locator": "", "sentence": None, "generated": True}]
    deckops.set_bullet_blocks(body.text_frame, blocks, bullet=custom,
                              theme_font=theme.get("minor_ea") or theme.get("minor_latin"),
                              theme_ea=theme.get("minor_ea"), locator_pt=8.0)
    fit = deckops.fit_shape_text(body, max_pt=20, min_pt=11, default_pt=18, force=True)
    # source footer
    tags = []
    for b in blocks:
        loc = b.get("locator") or ""
        if loc:
            tags.append(loc.strip("[]"))
    text = ("来源：%s" % "；".join(tags[:5])) if lang == "zh" else ("Sources: %s" % "; ".join(tags[:5]))
    if not tags:
        text = "来源：编辑指令 + 输入材料" if lang == "zh" else "Sources: edit instruction + inputs"
    box2 = slide.shapes.add_textbox(Inches(0.55), Inches(sh - 0.55), Inches(sw - 1.9), Inches(0.24))
    deckops.set_paragraphs(box2.text_frame, [{"text": text, "size": 8.5, "color": "666666"}],
                           theme_font=theme.get("minor_latin"), theme_ea=theme.get("minor_ea"))
    notes = ("插入页说明：本页由编辑指令新增。\n" + "\n".join(
        "· " + (b.get("text") or "") + ("（" + b.get("locator", "") + "）" if b.get("locator") else "")
        for b in blocks))
    deckops.set_notes_text(slide, notes)
    return slide, fit
