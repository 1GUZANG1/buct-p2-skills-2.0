"""planner.py - turn natural-language / structured edit requests into a guarded plan.

The planner is intentionally conservative: an instruction that cannot be
resolved to a target slide, operation and (where needed) an old-value guard is
reported in `unresolved`, never guessed into a destructive edit.
"""

import json
import re
from pathlib import Path

from core import json_dumps, norm_text, one_line, sha256_text, stable_id, truncate
import deckops


CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}
MOVE_VERBS = r"(?:移到|移动到|移至|挪到|放到|调整到|移动至|move(?:d)?\s+(?:to|before|after))"



def cn_to_int(token):
    token = str(token).strip()
    if not token:
        return None
    if token.isdigit():
        return int(token)
    token = token.replace("页", "").replace("张", "")
    if token in ("最后", "末尾", "last", "end"):
        return -1
    if token in ("第一", "首", "first"):
        return 1
    if token == "十":
        return 10
    if "十" in token:
        parts = token.split("十")
        tens = CN_DIGITS.get(parts[0], 1) if parts[0] else 1
        ones = CN_DIGITS.get(parts[1], 0) if len(parts) > 1 and parts[1] else 0
        return tens * 10 + ones
    if len(token) == 1 and token in CN_DIGITS:
        return CN_DIGITS[token]
    return None


def _clean(text):
    text = str(text or "")
    # strip list markers ("-", "*", "1.", "1、") but never a bare value such as
    # "42" or "3.5" -- the old character-class approach deleted leading digits.
    text = re.sub(r"^\s*(?:[-*•]|\d{1,2}\s*[.、)）](?:\s+|(?=\D)))\s*", "", text)
    text = text.strip().strip("，,。;；")
    return text


def _strip_quotes(text):
    text = str(text or "").strip()
    if len(text) >= 2 and text[0] in "\"“「『'‘" and text[-1] in "\"”」』'’":
        text = text[1:-1]
    return text.strip()


SLIDE_REF_RE = re.compile(
    r"(?:第\s*([0-9一二三四五六七八九十百两]+)\s*(?:页|张|页幻灯片)|幻灯片\s*([0-9一二三四五六七八九十百两]+)|"
    r"slide\s*#?\s*(\d+)|page\s*(\d+))",
    re.I,
)


def extract_slide_ref(text):
    m = SLIDE_REF_RE.search(text)
    if not m:
        return None, text
    token = next((g for g in m.groups() if g), None)
    number = cn_to_int(token)
    rest = text[:m.start()] + " " + text[m.end():]
    return number, rest


def parse_english_instruction(text, ctx, input_root, source="task.md", line_no=None):
    """English edit grammar. Returns ([], []) when no clear pattern matches."""
    ops, unresolved = [], []
    if not re.search(r"[A-Za-z]", text):
        return ops, unresolved
    slide_no, _ = extract_slide_ref(text)

    def target_for(n):
        return _slide_by_number(ctx, n) if n else (ctx[0] if len(ctx) == 1 else None)

    m = re.search(r"(?:change|set|update|replace)\s+(?:the\s+)?(?:slide\s+)?title(?:\s+(?:of|for|on)\s+(?:slide|page)\s*(\d+))?\s+(?:to|with|:)\s*(.+)$", text, re.I)
    if m:
        n = int(m.group(1)) if m.group(1) else slide_no
        target = target_for(n)
        new = _strip_quotes(_clean(m.group(2)))
        if target and new:
            return ([{"op": "set_title", "slide": target["index"], "slide_id": target["slide_id"],
                      "new": new, "reason": text, "source": source}], [])
        return ([], [{"source": source, "line": line_no, "text": text,
                      "reason": "English title edit needs an existing slide and non-empty title"}])

    m = re.search(r"(?:change|set|update|replace)\s+(?:the\s+)?(?:speaker\s+|presenter\s+)?notes?(?:\s+(?:of|for|on)\s+(?:slide|page)\s*(\d+))?\s+(?:to|:)\s*(.+)$", text, re.I)
    if m:
        n = int(m.group(1)) if m.group(1) else slide_no
        target = target_for(n)
        new = _strip_quotes(_clean(m.group(2)))
        if target and new:
            return ([{"op": "set_notes", "slide": target["index"], "slide_id": target["slide_id"],
                      "new": new, "reason": text, "source": source}], [])
        return ([], [{"source": source, "line": line_no, "text": text,
                      "reason": "English notes edit needs an existing slide and non-empty notes"}])

    m = re.search(r"(?:replace|change)\s+[\"“「『'](.+?)[\"”」』']\s+(?:with|to)\s+[\"“「『'](.+?)[\"”」』']", text, re.I)
    if m:
        old, new = m.group(1), m.group(2)
        if re.search(r"(all\s+slides|entire\s+deck|deck[- ]wide|whole\s+deck|everywhere)", text, re.I):
            return ([{"op": "replace_text", "scope": "all", "old": old, "new": new,
                      "reason": text, "source": source}], [])
        target = target_for(slide_no)
        if target:
            return ([{"op": "replace_text", "slide": target["index"], "slide_id": target["slide_id"],
                      "old": old, "new": new, "scope": "slide", "reason": text, "source": source}], [])
        return ([], [{"source": source, "line": line_no, "text": text,
                      "reason": "English replacement needs a slide target or all-slides scope"}])

    m = re.search(r"(?:replace|change)\s+(?:the\s+)?(?:image|picture|figure)\s*(\d+)?(?:\s+(?:on|in)\s+(?:slide|page)\s*(\d+))?\s+(?:with|to)\s+[\"'“「『]?([^\s\"'“”「」『』,;:]+\.(?:png|jpe?g|gif|bmp|tiff?))", text, re.I)
    if m:
        idx = int(m.group(1)) if m.group(1) else None
        n = int(m.group(2)) if m.group(2) else slide_no
        target = target_for(n)
        path = _resolve_image_path(m.group(3), input_root)
        if target and path:
            return ([{"op": "replace_image", "slide": target["index"], "slide_id": target["slide_id"],
                      "path": path, "image_index": idx, "reason": text, "source": source}], [])
        return ([], [{"source": source, "line": line_no, "text": text,
                      "reason": "English image replacement needs a valid slide and existing image"}])

    return ops, unresolved


def _quoted_pairs(text):
    pairs = []
    pattern = re.compile(
        r"[\"“「『'](.+?)[\"”」』']\s*(?:替换为|替换成|改为|改成|换成|更新为|变更为|"
        r"replace(?:d)?\s+with|change(?:d)?\s+to|to|->|→)\s*[\"“「『'](.+?)[\"”」』']",
        re.I,
    )
    for m in pattern.finditer(text):
        pairs.append((m.group(1), m.group(2), m.span()))
    return pairs


def _action_tail(text, verbs):
    m = re.search(r"(?:%s)\s*[：:]?\s*(.+)$" % verbs, text, re.I)
    return _clean(m.group(1)) if m else None


def slide_context(prs):
    if prs is None:
        return []
    ctx = []
    for i, slide in enumerate(prs.slides, 1):
        try:
            notes = deckops.notes_text(slide)
        except Exception:  # noqa: BLE001
            notes = ""
        pics = []
        try:
            pics = [{"name": p.name, "sha256": deckops.sha256_bytes(p.image.blob)} for p in deckops.pictures(slide)]
        except Exception:  # noqa: BLE001
            pics = []
        tabs = []
        try:
            tabs = [deckops.table_values(t) for t in deckops.tables(slide)]
        except Exception:  # noqa: BLE001
            tabs = []
        ctx.append({
            "index": i,
            "slide_id": deckops.slide_id(slide),
            "title": deckops.title_text(slide),
            "layout": deckops.slide_layout_name(slide),
            "notes": notes,
            "pictures": pics,
            "tables": tabs,
            "semantic": deckops.slide_semantic(slide),
        })
    return ctx


def _slide_by_number(ctx, number):
    if number is None:
        return None
    if number == -1:
        return ctx[-1] if ctx else None
    if 1 <= number <= len(ctx):
        return ctx[number - 1]
    return None


def _resolve_data_path(token, input_root, task_dir=None):
    if not token:
        return ""
    token = _strip_quotes(token).replace("\\", "/")
    candidates = [Path(token)]
    if task_dir:
        candidates.append(Path(task_dir) / token)
    candidates.append(Path(input_root) / token)
    for c in candidates:
        if c.exists() and c.is_file():
            return str(c.resolve())
    # search by basename
    root = Path(input_root)
    name = Path(token).name
    for p in root.rglob(name):
        if p.is_file():
            return str(p.resolve())
    return ""


def _resolve_image_path(token, input_root):
    return _resolve_data_path(token, input_root)


def parse_instruction(line, ctx, input_root, source="task.md", line_no=None):
    """Return (operations, unresolved_dicts). One line may expand to many ops."""
    original = one_line(line)
    text = original
    ops, unresolved = [], []
    if not text or len(text) < 4:
        return ops, unresolved
    eng_ops, eng_unres = parse_english_instruction(original, ctx, input_root, source, line_no)
    if eng_ops:
        return eng_ops, eng_unres
    # ignore obvious headings / metadata / non-instruction prose
    if re.match(r"^\s*#{1,6}\s+", text):
        return ops, unresolved
    if re.match(r"^(受众|听众|时长|页数|语言|audience|duration|slides?|language)\s*[:：]", text, re.I):
        return ops, unresolved
    # Global constraints ("do not touch anything not listed", "based on the
    # starting deck, make the following changes") are rules, not edit ops.
    if not re.search(r"第\s*\d+\s*页|slide\s*\d+", text, re.I) and \
            re.search(r"(未提到|未提及|不要改动|不得改动|请勿改动|保持不变|其余.{0,6}不变|"
                      r"only the (?:listed|requested)|do not (?:change|touch))", text, re.I):
        return ops, unresolved
    if not re.search(r"(改|换|替换|删除|移除|去掉|新增|添加|插入|复制|克隆|移动|移|调整|更新|设置|改写|补充|重写|"
                     r"change|replace|delete|remove|add|insert|duplicate|clone|move|update|rewrite|set)", text, re.I):
        return ops, unresolved

    slide_no, rest = extract_slide_ref(text)
    lower = text.lower()
    batch_scope = bool(re.search(r"(所有页|全部页|全文|全篇|全稿|通篇|整篇|整册|整个演示|每页|各页|"
                                 r"all\s+slides|entire\s+deck|deck[- ]wide|whole\s+deck)", text, re.I))

    # 1a) delete a range ("delete every slide after page N") BEFORE the simple
    # page-list form, otherwise the simple regex swallows "第N页".
    m = re.search(r"(删除|删掉|移除|去掉|delete|remove)\s*第\s*([0-9一二三四五六七八九十两]+)\s*页\s*(之后|以后|后面|之前|以前|前面)\s*(?:的)?\s*(?:所有|全部)?\s*(?:页|幻灯片|slides?)",
                  text, re.I)
    if m:
        n = cn_to_int(m.group(2))
        after = m.group(3) in ("之后", "以后", "后面")
        if n and ctx:
            indices = list(range(n + 1, len(ctx) + 1)) if after else list(range(1, n))
            for idx in indices:
                target = _slide_by_number(ctx, idx)
                ops.append({"op": "delete_slide", "slide": idx, "slide_id": target["slide_id"],
                            "expected_slide_hash": target["semantic"]["hash"],
                            "expected_title": target["title"], "reason": original, "source": source})
            if not indices:
                unresolved.append({"source": source, "line": line_no, "text": original,
                                   "reason": "delete range is empty"})
            return ops, unresolved

    # 1b) delete explicit slides
    m = re.search(r"(删除|删掉|移除|去掉|delete|remove|drop)\s*(?:第\s*([0-9一二三四五六七八九十、，,和\s]+)\s*(?:页|张)|(?:slide|page)s?\s*([0-9,\s和]+))",
                  text, re.I)
    if m:
        nums = []
        for token in re.findall(r"[0-9]+|[一二三四五六七八九十两]+", m.group(2) or m.group(3) or ""):
            n = cn_to_int(token)
            if n:
                nums.append(n)
        for n in nums:
            target = _slide_by_number(ctx, n)
            if not target:
                unresolved.append({"source": source, "line": line_no, "text": original,
                                   "reason": "slide %s does not exist" % n})
                continue
            ops.append({"op": "delete_slide", "slide": n, "slide_id": target["slide_id"],
                        "expected_slide_hash": target["semantic"]["hash"],
                        "expected_title": target["title"],
                        "reason": original, "source": source})
        return ops, unresolved

    # 2) duplicate / clone
    m = re.search(r"(复制|克隆|duplicate|clone)\s*(?:第\s*([0-9一二三四五六七八九十两]+)\s*(?:页|张)|(?:slide|page)\s*(\d+))",
                  text, re.I)
    if m:
        n = cn_to_int(m.group(2) or m.group(3))
        target = _slide_by_number(ctx, n)
        if not target:
            unresolved.append({"source": source, "line": line_no, "text": original,
                               "reason": "slide to duplicate does not exist"})
        else:
            pos = None
            pm = re.search(r"(?:放到|移到|插入到|放在|after|before)\s*(?:第\s*([0-9一二三四五六七八九十两]+)\s*(?:页)?)?\s*(之后|后面|后|之前|前面|前)?",
                           text, re.I)
            if pm and pm.group(2):
                base = cn_to_int(pm.group(1)) if pm.group(1) else n
                if base and target:
                    pos = base if pm.group(2) in ("之后", "后面", "后", "after") else base - 1
            ops.append({"op": "duplicate_slide", "slide": n, "slide_id": target["slide_id"],
                        "expected_slide_hash": target["semantic"]["hash"],
                        "expected_title": target["title"], "position": pos,
                        "reason": original, "source": source})
        return ops, unresolved

    # 3) move slide
    m = re.search(r"(?:把|将)?\s*(?:第\s*([0-9一二三四五六七八九十两]+)\s*页|(?:slide|page)\s*(\d+))\s*" + MOVE_VERBS +
                  r"\s*(?:第\s*([0-9一二三四五六七八九十两]+)\s*页|(?:slide|page)\s*(\d+))?\s*(之前|前面|前|之后|后面|后|before|after|末尾|最后)?",
                  text, re.I)
    if m:
        src_n = cn_to_int(m.group(1) or m.group(2))
        dst_n = cn_to_int(m.group(3) or m.group(4)) if (m.group(3) or m.group(4)) else None
        where = (m.group(5) or "").lower()
        target = _slide_by_number(ctx, src_n)
        if not target:
            unresolved.append({"source": source, "line": line_no, "text": original,
                               "reason": "slide to move does not exist"})
        else:
            before_id = after_id = None
            final_pos = None
            if where in ("末尾", "最后") or re.search(r"(to the end|at the end)", lower):
                final_pos = len(ctx) - 1
            elif dst_n:
                dst = _slide_by_number(ctx, dst_n)
                if not dst:
                    unresolved.append({"source": source, "line": line_no, "text": original,
                                       "reason": "target position slide does not exist"})
                    return ops, unresolved
                if where in ("之前", "前面", "前", "before"):
                    before_id = dst["slide_id"]
                else:
                    after_id = dst["slide_id"]
            elif re.search(r"(最后一页|末尾|end)", lower):
                final_pos = len(ctx) - 1
            else:
                unresolved.append({"source": source, "line": line_no, "text": original,
                                   "reason": "move target position not understood"})
            if final_pos is not None or before_id or after_id:
                ops.append({"op": "move_slide", "slide": src_n, "slide_id": target["slide_id"],
                            "expected_slide_hash": target["semantic"]["hash"],
                            "final_index": final_pos, "before_slide_id": before_id,
                            "after_slide_id": after_id, "reason": original, "source": source})
        return ops, unresolved

    # 4) speaker notes
    if re.search(r"(讲稿|备注|演讲者备注|speaker\s*notes?|presenter\s*notes?|notes?)", text, re.I):
        pairs = _quoted_pairs(text)
        target = _slide_by_number(ctx, slide_no)
        if pairs and slide_no and target:
            old, new, _ = pairs[0]
            ops.append({"op": "replace_notes", "slide": slide_no, "slide_id": target["slide_id"],
                        "old": old, "new": new, "guard_source": "instruction",
                        "reason": original, "source": source})
            return ops, unresolved
        mnotes = re.search(r"(?:讲稿|备注|演讲者备注|speaker\s*notes?|presenter\s*notes?|notes?)\s*"
                           r"(?:改为|改成|更新为|补充为|设为|重写为|设置为|replace(?:d)?\s+with|change(?:d)?\s+to|to)\s*[：:]?\s*(.+)$",
                           text, re.I)
        if mnotes:
            new = _strip_quotes(_clean(mnotes.group(1)))
            if not slide_no:
                unresolved.append({"source": source, "line": line_no, "text": original,
                                   "reason": "notes edit has no slide target"})
            elif not target:
                unresolved.append({"source": source, "line": line_no, "text": original,
                                   "reason": "slide %s does not exist" % slide_no})
            elif not new:
                unresolved.append({"source": source, "line": line_no, "text": original,
                                   "reason": "empty notes text"})
            else:
                ops.append({"op": "set_notes", "slide": slide_no, "slide_id": target["slide_id"],
                            "new": new, "guard_mode": "identity_or_idempotent",
                            "reason": original, "source": source})
                return ops, unresolved

    # 5) image replacement
    if re.search(r"(图|图片|配图|figure|image|picture|graphic)", text, re.I) and \
            re.search(r"(替换为|替换成|换成|改为|更新为|replace(?:d)?\s+with|change(?:d)?\s+to)", text, re.I):
        mimg = re.search(r"(?:图|figure|fig\.?)\s*(\d+)|(?:图片|配图|image|picture)\s*(?:#|第)?\s*(\d+)?", text, re.I)
        path_m = re.search(r"[\"'“「『]?([^\s\"'“”「」『』，,。；;：:()（）]+\.(?:png|jpe?g|gif|bmp|tiff?|emf|wmf))", text, re.I)
        if path_m:
            path = _resolve_image_path(path_m.group(1), input_root)
            idx = None
            if mimg:
                idx = int(mimg.group(1) or mimg.group(2) or 0) or None
            target = _slide_by_number(ctx, slide_no)
            if not path:
                unresolved.append({"source": source, "line": line_no, "text": original,
                                   "reason": "image file not found: %s" % path_m.group(1)})
            elif slide_no and not target:
                unresolved.append({"source": source, "line": line_no, "text": original,
                                   "reason": "slide %s does not exist" % slide_no})
            else:
                op = {"op": "replace_image", "slide": slide_no, "path": path,
                      "image_index": idx, "reason": original, "source": source}
                if target:
                    op["slide_id"] = target["slide_id"]
                ops.append(op)
            return ops, unresolved

    # 6) table update
    if re.search(r"(表格|table)", text, re.I) and re.search(r"(改为|改成|更新为|设置为|填入|set\s+to|update)", text, re.I):
        pairs = _quoted_pairs(text)
        row_m = re.search(r"第\s*(\d+)\s*行", text)
        col_m = re.search(r"第\s*(\d+)\s*列", text)
        header_m = re.search(r"(?:表头|列名|header)\s*[：:]?\s*[\"'“「『]?([^，,。；;\"'”」』]{1,30})[\"'“「『]?\s*(?:列)?", text)
        value = None
        mv = re.search(r"(?:改为|改成|更新为|设置为|填入|set\s+to|update\s+to)\s*[：:]?\s*[\"'“「『]?(.+?)[\"'”」』]?\s*$", text, re.I)
        if mv:
            value = _clean(mv.group(1))
        old_value = None
        find_by_value = False
        if pairs:
            old_value, value, _ = pairs[0]
        target = _slide_by_number(ctx, slide_no) if slide_no else (ctx[0] if len(ctx) == 1 else None)
        if target is None:
            unresolved.append({"source": source, "line": line_no, "text": original,
                               "reason": "table edit has no unambiguous slide target"})
        elif value is None:
            unresolved.append({"source": source, "line": line_no, "text": original,
                               "reason": "table edit has no new value"})
        else:
            op = {"op": "update_table", "slide": target["index"], "slide_id": target["slide_id"],
                  "row": int(row_m.group(1)) if row_m else None,
                  "col": int(col_m.group(1)) if col_m else None,
                  "header": _strip_quotes(header_m.group(1)).strip() if header_m else None,
                  "new": value, "old_value": old_value, "find_by_value": find_by_value,
                  "reason": original, "source": source}
            ops.append(op)
        return ops, unresolved

    # 7) title (must run before generic replace)
    if re.search(r"(标题|title)", text, re.I) and re.search(r"(改为|改成|修改为|换成|设为|更新为|重命名为|title\s*[:：]|^title)", text, re.I):
        if re.search(r"副标题|subtitle", text, re.I):
            m = re.search(r"(?:副标题|subtitle)\s*(?:改为|改成|修改为|换成|设为|更新为|为|to|[:：])\s*[：:]?\s*(.+)$", text, re.I)
            if m and slide_no and _slide_by_number(ctx, slide_no):
                target = _slide_by_number(ctx, slide_no)
                ops.append({"op": "set_subtitle", "slide": slide_no, "slide_id": target["slide_id"],
                            "new": _strip_quotes(_clean(m.group(1))), "reason": original, "source": source})
            else:
                unresolved.append({"source": source, "line": line_no, "text": original,
                                   "reason": "subtitle edit needs an existing slide target"})
            return ops, unresolved
        m = re.search(r"(?:页面标题|幻灯片标题|标题|title)\s*(?:改为|改成|修改为|换成|设为|更新为|重命名为|修订为|"
                      r"replace(?:d)?\s+with|change(?:d)?\s+to|to|[:：])\s*[：:]?\s*(.+)$", text, re.I)
        if m:
            new = _strip_quotes(_clean(m.group(1)))
            target = _slide_by_number(ctx, slide_no)
            if not slide_no or not target:
                unresolved.append({"source": source, "line": line_no, "text": original,
                                   "reason": "title edit needs an existing slide target"})
            elif not new:
                unresolved.append({"source": source, "line": line_no, "text": original,
                                   "reason": "empty title"})
            else:
                ops.append({"op": "set_title", "slide": slide_no, "slide_id": target["slide_id"],
                            "new": new, "reason": original, "source": source})
            return ops, unresolved

    # 8) add / insert a slide
    if re.search(r"(新增|添加|插入|增加|add|insert)\s*(?:一页|1页|一张|一个|a\s+slide|a\s+new\s+slide|new\s+slide|one\s+slide)", text, re.I):
        after = before = None
        pm = re.search(r"第\s*([0-9一二三四五六七八九十两]+)\s*页\s*(之后|后面|后|之前|前面|前)", text, re.I)
        if pm:
            base = cn_to_int(pm.group(1))
            if pm.group(2) in ("之后", "后面", "后"):
                after = base
            else:
                before = base
        m = re.search(r"(?:新增|添加|插入|增加|add|insert)\s*(?:一页|1页|一张|一个|a\s+slide|a\s+new\s+slide|new\s+slide)\s*[：:，,]?\s*(.*)$", text, re.I)
        tail = _clean(m.group(1)) if m else ""
        if not tail:
            unresolved.append({"source": source, "line": line_no, "text": original,
                               "reason": "new slide has no title/content"})
            return ops, unresolved
        title = tail
        body = []
        mm = re.search(r"(?:标题为|标题是|title\s*[:：]?)\s*[\"'“「『]?([^\"'“”「」『』，,；;]+)", tail, re.I)
        if mm:
            title = _strip_quotes(_clean(mm.group(1)))
            rest = tail[mm.end():]
        else:
            rest = tail
        body_m = re.search(r"(?:内容|正文|要点|bullets?|body)\s*(?:为|是|[:：])\s*(.+)$", rest, re.I)
        if body_m:
            body_text = _strip_quotes(_clean(body_m.group(1)))
            body = [b.strip(" -•\t") for b in re.split(r"[；;]", body_text) if b.strip()]
        else:
            for q in re.findall(r"[\"“「『](.+?)[\"”」』]", rest):
                if q != title:
                    body.append(q)
        if not title or title in ("，", ",", "。"):
            unresolved.append({"source": source, "line": line_no, "text": original,
                               "reason": "new slide title is empty or ambiguous"})
            return ops, unresolved
        ops.append({"op": "insert_slide", "title": title or tail, "body": body,
                    "after": after, "before": before, "fill_from_sources": not body,
                    "reason": original, "source": source})
        return ops, unresolved

    # 9) generic quoted replacements (deck-wide or slide-scoped)
    pairs = _quoted_pairs(text)
    if pairs:
        old, new, _ = pairs[0]
        if batch_scope:
            ops.append({"op": "replace_text", "scope": "all", "slide": None,
                        "old": old, "new": new, "reason": original, "source": source})
        else:
            target = _slide_by_number(ctx, slide_no) if slide_no else (ctx[0] if len(ctx) == 1 else None)
            if target is None:
                unresolved.append({"source": source, "line": line_no, "text": original,
                                   "reason": "replace text needs a slide target or an explicit all-slides scope"})
            else:
                ops.append({"op": "replace_text", "slide": target["index"], "slide_id": target["slide_id"],
                            "old": old, "new": new, "scope": "slide",
                            "reason": original, "source": source})
        return ops, unresolved

    # 10) unquoted short "A改为B" with slide ref
    m = re.search(r"(?:把|将)?\s*(?:第\s*[0-9一二三四五六七八九十两]+\s*页)?\s*(?:中的|里的|上的)?\s*"
                  r"([^，,。；;：:]{2,80}?)\s*(?:替换为|替换成|改为|改成|换成|更新为)\s*([^，,。；;：:]{1,160})$", text)
    if m and not batch_scope:
        old, new = _strip_quotes(m.group(1)), _strip_quotes(m.group(2))
        target = _slide_by_number(ctx, slide_no) if slide_no else (ctx[0] if len(ctx) == 1 else None)
        if target and old and new and not re.search(r"(标题|title|表格|table|图|image|讲稿|备注|notes)", old, re.I):
            ops.append({"op": "replace_text", "slide": target["index"], "slide_id": target["slide_id"],
                        "old": old, "new": new, "scope": "slide",
                        "reason": original, "source": source})
            return ops, unresolved

    # Nothing matched but the line looked like an imperative instruction.
    if re.search(r"(第\s*\d+\s*页|slide\s*\d+|页|幻灯片)", text, re.I):
        unresolved.append({"source": source, "line": line_no, "text": original,
                           "reason": "instruction pattern not recognised"})
    return ops, unresolved


def parse_markdown_instruction_table(text):
    """Parse markdown tables whose header includes slide/operation columns."""
    rows = []
    lines = str(text or "").split("\n")
    i = 0
    while i < len(lines) - 1:
        line = lines[i].strip()
        sep = lines[i + 1].strip()
        if "|" in line and re.match(r"^\|?\s*:?-{2,}", sep):
            headers = [h.strip().lower() for h in line.strip("|").split("|")]
            if any(h in ("slide", "page", "幻灯片", "页") for h in headers) or \
               any(h in ("operation", "op", "action", "操作") for h in headers):
                j = i + 2
                while j < len(lines) and "|" in lines[j] and lines[j].strip():
                    cells = [c.strip() for c in lines[j].strip().strip("|").split("|")]
                    row = dict(zip(headers, cells))
                    rows.append(row)
                    j += 1
                i = j
                continue
        i += 1
    return rows


def structured_item_to_ops(item, ctx, input_root, source="case.json"):
    if isinstance(item, str):
        return parse_instruction(item, ctx, input_root, source=source)
    if not isinstance(item, dict):
        return [], [{"source": source, "text": str(item), "reason": "edit item is not an object/string"}]

    # unwrap nested edit description
    payload = item.get("edit") if isinstance(item.get("edit"), dict) else item

    op = str(payload.get("op") or payload.get("operation") or payload.get("action") or
             payload.get("type") or payload.get("kind") or "").strip().lower()
    op = {
        "title": "set_title", "change_title": "set_title", "update_title": "set_title",
        "set_title": "set_title", "heading": "set_title",
        "text": "replace_text", "replace": "replace_text", "find_replace": "replace_text",
        "replace_text": "replace_text", "rewrite_text": "replace_text",
        "set_text": "set_text", "rewrite": "set_text",
        "notes": "set_notes", "speaker_notes": "set_notes", "set_notes": "set_notes",
        "replace_notes": "replace_notes",
        "image": "replace_image", "picture": "replace_image", "replace_image": "replace_image",
        "delete": "delete_slide", "delete_slide": "delete_slide", "remove": "delete_slide",
        "remove_slide": "delete_slide", "drop": "delete_slide",
        "duplicate": "duplicate_slide", "clone": "duplicate_slide", "duplicate_slide": "duplicate_slide",
        "move": "move_slide", "reorder": "move_slide", "move_slide": "move_slide",
        "insert": "insert_slide", "add": "insert_slide", "add_slide": "insert_slide",
        "insert_slide": "insert_slide", "new_slide": "insert_slide",
        "table": "update_table", "update_table": "update_table", "table_cell": "update_table",
        "set_cell": "update_table", "append_rows": "append_table_rows",
        "append_table_rows": "append_table_rows", "bulk_replace": "replace_text",
        "batch_replace": "replace_text",
        # Chinese operation names
        "标题": "set_title", "改标题": "set_title", "修改标题": "set_title",
        "副标题": "set_subtitle", "正文": "set_text", "文本": "set_text",
        "替换": "replace_text", "替换文本": "replace_text", "查找替换": "replace_text",
        "批量替换": "replace_text", "全文替换": "replace_text",
        "删除": "delete_slide", "删页": "delete_slide", "移除": "delete_slide",
        "复制": "duplicate_slide", "克隆": "duplicate_slide",
        "移动": "move_slide", "调整顺序": "move_slide", "排序": "move_slide",
        "新增": "insert_slide", "添加": "insert_slide", "插入": "insert_slide",
        "新增页": "insert_slide", "添加页": "insert_slide",
        "备注": "set_notes", "讲稿": "set_notes", "演讲者备注": "set_notes",
        "换图": "replace_image", "替换图片": "replace_image", "图片": "replace_image",
        "表格": "update_table", "更新表格": "update_table", "修改表格": "update_table",
        "追加行": "append_table_rows", "增加行": "append_table_rows",
    }.get(op, op)

    slide = None
    for key in ("slide", "slide_number", "slideNumber", "page", "page_number", "target_slide", "target"):
        v = payload.get(key)
        if isinstance(v, (int, float)):
            slide = int(v)
            break
        if isinstance(v, str) and v.strip():
            n, _ = extract_slide_ref(v)
            if n:
                slide = n
                break
            if v.strip().isdigit():
                slide = int(v.strip())
                break
    target = _slide_by_number(ctx, slide) if slide else None

    old = payload.get("old", payload.get("old_text", payload.get("expected", payload.get("before", payload.get("find", payload.get("from"))))))
    new = payload.get("new", payload.get("new_text", payload.get("value", payload.get("after", payload.get("to", payload.get("text"))))))
    if isinstance(old, (int, float)):
        old = str(old)
    if isinstance(new, (int, float)):
        new = str(new)
    reason = payload.get("reason") or payload.get("rationale") or payload.get("why") or ""
    selector = payload.get("shape_id", payload.get("shape", payload.get("shape_name")))
    source_ref = payload.get("source") or payload.get("evidence") or payload.get("locator") or source

    # GPT-style edit descriptors: {"page": 3, "expect": {"<shape_id>": "old"}, "replace": {"<shape_id>": "new"},
    # "notes": "..."} (as used in some case.json edit payloads).  Convert each
    # shape-id guard/replacement into a guarded replace_text op and, when a new
    # notes string is supplied, a set_notes op.  Unknown/empty entries remain
    # unresolved instead of being applied blindly.
    if not op and target is not None and isinstance(payload.get("replace"), dict):
        rep = payload.get("replace") or {}
        exp = payload.get("expect") if isinstance(payload.get("expect"), dict) else {}
        ops, unresolved = [], []
        for key, value in rep.items():
            old_value = exp.get(key) if isinstance(exp, dict) else None
            if old_value is None or str(value) == "":
                unresolved.append({"source": source, "item": item,
                                   "reason": "replace without expect guard for %s" % key})
                continue
            ops.append({"op": "set_text", "slide": slide, "slide_id": target["slide_id"],
                        "old": str(old_value), "new": str(value), "scope": "slide",
                        "shape": key,
                        "reason": reason, "source": source_ref})
        if payload.get("notes") is not None and str(payload.get("notes")).strip():
            ops.append({"op": "set_notes", "slide": slide, "slide_id": target["slide_id"],
                        "old": None, "new": str(payload["notes"]),
                        "guard_source": "deck", "reason": reason, "source": source_ref})
        return ops, unresolved

    if not op:
        if payload.get("delete") or payload.get("remove"):
            op = "delete_slide"
        elif payload.get("notes") or payload.get("speaker_notes"):
            op = "set_notes"
        elif payload.get("title") is not None and target is not None:
            op = "set_title"
            new = payload.get("title")
        elif payload.get("image") or payload.get("image_path") or payload.get("path"):
            op = "replace_image"
        elif payload.get("row") is not None or payload.get("cells") is not None:
            op = "update_table"
        elif old is not None and new is not None:
            op = "replace_text"
        elif payload.get("bullets") or payload.get("body"):
            op = "insert_slide"

    if op == "set_title":
        if target is None:
            return [], [{"source": source, "item": item, "reason": "set_title without valid slide"}]
        if new is None:
            return [], [{"source": source, "item": item, "reason": "set_title without new title"}]
        return ([{"op": op, "slide": slide, "slide_id": target["slide_id"], "new": str(new),
                  "old": str(old) if old is not None else None,
                  "guard_source": "instruction" if old is not None else "deck",
                  "reason": reason, "source": source_ref}], [])

    if op in ("set_notes", "replace_notes"):
        if new is None:
            new = payload.get("notes", payload.get("speaker_notes"))
        if target is None:
            return [], [{"source": source, "item": item, "reason": "%s without valid slide" % op}]
        if new is None:
            return [], [{"source": source, "item": item, "reason": "%s without new text" % op}]
        return ([{"op": op, "slide": slide, "slide_id": target["slide_id"], "new": str(new),
                  "old": str(old) if old is not None else None,
                  "guard_source": "instruction" if old is not None else "deck",
                  "reason": reason, "source": source_ref}], [])

    if op in ("replace_text", "set_text"):
        if not new:
            return [], [{"source": source, "item": item, "reason": "%s without new value" % op}]
        scope = "all" if str(payload.get("scope", "")).lower() in ("all", "deck", "document", "全文") else "slide"
        if target is None and scope != "all":
            return [], [{"source": source, "item": item, "reason": "%s without valid slide" % op}]
        op_dict = {"op": op, "slide": slide if target else None,
                   "slide_id": target["slide_id"] if target else None,
                   "old": str(old) if old is not None else None, "new": str(new),
                   "scope": scope, "shape": selector,
                   "reason": reason, "source": source_ref}
        if op == "replace_text" and not old:
            return [], [{"source": source, "item": item, "reason": "replace_text without old/find guard"}]
        return [op_dict], []

    if op == "replace_image":
        if target is None:
            return [], [{"source": source, "item": item, "reason": "replace_image without valid slide"}]
        path = payload.get("path") or payload.get("image_path") or payload.get("image") or payload.get("file") or new
        if not isinstance(path, str) or not path:
            return [], [{"source": source, "item": item, "reason": "replace_image without image path"}]
        resolved = _resolve_image_path(path, input_root)
        if not resolved:
            return [], [{"source": source, "item": item, "reason": "image not found: %s" % path}]
        idx = payload.get("image_index", payload.get("index", payload.get("figure")))
        try:
            idx = int(idx) if idx is not None else None
        except Exception:  # noqa: BLE001
            return [], [{"source": source, "item": item, "reason": "invalid image index"}]
        return ([{"op": op, "slide": slide, "slide_id": target["slide_id"], "path": resolved,
                  "shape": selector, "image_index": idx, "mode": payload.get("mode", "fit"),
                  "old_sha256": payload.get("old_sha256", old if isinstance(old, str) and len(old) == 64 else None),
                  "reason": reason, "source": source_ref}], [])

    if op in ("delete_slide", "duplicate_slide", "move_slide"):
        if target is None:
            return [], [{"source": source, "item": item, "reason": "%s without valid slide" % op}]
        op_dict = {"op": op, "slide": slide, "slide_id": target["slide_id"],
                   "expected_slide_hash": target["semantic"]["hash"],
                   "expected_title": target["title"], "reason": reason, "source": source_ref}
        if op == "duplicate_slide":
            op_dict["position"] = payload.get("position") or payload.get("target_index")
        if op == "move_slide":
            op_dict["final_index"] = payload.get("position", payload.get("final_index", payload.get("to_index")))
            op_dict["before_slide_id"] = payload.get("before_slide_id")
            op_dict["after_slide_id"] = payload.get("after_slide_id")
        return [op_dict], []

    if op == "insert_slide":
        title = payload.get("title") or payload.get("heading") or new
        body = payload.get("body") or payload.get("bullets") or payload.get("content") or []
        if isinstance(body, str):
            body = [b.strip(" -•\t") for b in re.split(r"[；;\n]", body) if b.strip()]
        if not title:
            return [], [{"source": source, "item": item, "reason": "insert_slide without title"}]
        pos = payload.get("position", payload.get("index"))
        return ([{"op": op, "title": str(title), "body": [str(b) for b in body],
                  "position": int(pos) - 1 if isinstance(pos, (int, float)) and int(pos) > 0 else None,
                  "after": payload.get("after"), "before": payload.get("before"),
                  "fill_from_sources": bool(payload.get("fill_from_sources", not body)),
                  "reason": reason, "source": source_ref}], [])

    if op == "update_table":
        if target is None:
            return [], [{"source": source, "item": item, "reason": "update_table without valid slide"}]
        if new is None:
            return [], [{"source": source, "item": item, "reason": "update_table without new value"}]
        return ([{"op": op, "slide": slide, "slide_id": target["slide_id"],
                  "shape": selector, "table_index": int(payload.get("table_index", payload.get("table", 0)) or 0),
                  "row": payload.get("row"), "col": payload.get("col"),
                  "header": payload.get("header") or payload.get("column"),
                  "old_value": payload.get("old_value", old), "new": str(new),
                  "find_by_value": bool(payload.get("find_by_value", False)),
                  "reason": reason, "source": source_ref}], [])

    if op == "append_table_rows":
        if target is None:
            return [], [{"source": source, "item": item, "reason": "append_table_rows without valid slide"}]
        rows = payload.get("rows") or payload.get("data") or []
        if not isinstance(rows, list) or not rows:
            return [], [{"source": source, "item": item, "reason": "append_table_rows without rows"}]
        return ([{"op": op, "slide": slide, "slide_id": target["slide_id"],
                  "shape": selector, "table_index": int(payload.get("table_index", 0) or 0),
                  "rows": rows, "reason": reason, "source": source_ref}], [])

    return [], [{"source": source, "item": item, "reason": "unsupported operation: %s" % op}]


def _capture_guards(op, ctx, prs):
    """Fill expected-old values from the actual deck at plan time."""
    if op.get("slide_id") is None and op.get("slide") is not None:
        target = _slide_by_number(ctx, op["slide"])
        if target:
            op["slide_id"] = target["slide_id"]
    target = None
    if op.get("slide_id") is not None:
        target = next((c for c in ctx if c["slide_id"] == op["slide_id"]), None)
    if not target:
        return op
    slide = None
    for i, s in enumerate(prs.slides, 1):
        if deckops.slide_id(s) == op["slide_id"]:
            slide = s
            break
    if slide is None:
        return op
    opname = op.get("op")
    try:
        chosen = deckops.selected_shape(slide, op)
        if chosen is not None:
            op["shape_id"] = chosen.shape_id
            if opname == "replace_image":
                op["image_index"] = deckops.pictures(slide).index(chosen) + 1
            if opname in ("update_table", "append_table_rows"):
                op["table_index"] = deckops.tables(slide).index(chosen)
    except ValueError as exc:
        op["invalid_reason"] = str(exc)
        return op
    if opname == "set_title":
        current = deckops.title_text(slide)
        op.setdefault("current_title", current)
        if op.get("old") is None:
            op["old"] = current
            op["guard_source"] = "deck"
    elif opname == "set_subtitle":
        current = ""
        for shape in slide.shapes:
            info = deckops.ph_info(shape)
            if info and info["type"] == "SUBTITLE":
                current = shape.text_frame.text
                break
        op["old"] = current
    elif opname == "set_text":
        shape = chosen if chosen is not None else deckops.body_shape(slide)
        if op.get("old") is None:
            op["old"] = deckops.shape_text(shape) if shape is not None else ""
        op["shape_name"] = shape.name if shape is not None else None
    elif opname == "set_notes":
        if op.get("old") is None:
            op["old"] = deckops.notes_text(slide)
    elif opname == "replace_notes":
        op.setdefault("guard_source", "instruction")
    elif opname == "replace_text":
        old = op.get("old")
        if old:
            scope_slides = [slide] if op.get("scope") != "all" else list(prs.slides)
            found = any(old in deckops.visible_text(s) for s in scope_slides)
            already = any(str(op.get("new")) in deckops.visible_text(s) for s in scope_slides)
            op["old_found"] = bool(found)
            op["already_has_new"] = bool(already)
            if not found and not already:
                op["invalid_reason"] = "old text not found in target scope"
    elif opname == "replace_image":
        pics = deckops.pictures(slide)
        idx = op.get("image_index")
        chosen = None
        if idx and 1 <= int(idx) <= len(pics):
            chosen = pics[int(idx) - 1]
        elif idx is None and len(pics) == 1:
            chosen = pics[0]
        if chosen is not None:
            op["old_sha256"] = op.get("old_sha256") or deckops.sha256_bytes(chosen.image.blob)
            op["old_name"] = chosen.name
            op["image_index"] = (pics.index(chosen) + 1)
        else:
            op["invalid_reason"] = "target picture not found (need explicit image index)"
    elif opname == "update_table":
        ts = deckops.tables(slide)
        ti = int(op.get("table_index") or 0)
        if ti < 0 or ti >= len(ts):
            op["invalid_reason"] = "table index out of range"
        else:
            values = deckops.table_values(ts[ti])
            row, col = op.get("row"), op.get("col")
            if op.get("header"):
                header_row = values[0] if values else []
                norm_header = norm_text(op["header"])
                for ci, h in enumerate(header_row):
                    if norm_text(h) == norm_header or norm_header in norm_text(h):
                        col = ci + 1
                        break
            if row is not None and col is not None:
                r, c = int(row) - 1, int(col) - 1
                if 0 <= r < len(values) and 0 <= c < len(values[r]):
                    op["old"] = op["old_value"] if op.get("old_value") is not None else values[r][c]
                    op["row"], op["col"] = int(row), int(col)
                else:
                    op["invalid_reason"] = "table row/column out of range"
            elif op.get("old_value") is not None:
                found = None
                for r, rowvals in enumerate(values):
                    for c, cell in enumerate(rowvals):
                        if norm_text(cell) == norm_text(op["old_value"]):
                            found = (r + 1, c + 1)
                            break
                    if found:
                        break
                if found:
                    op["row"], op["col"] = found
                    op["old"] = op["old_value"]
                else:
                    op["invalid_reason"] = "old table value not found"
            else:
                op["invalid_reason"] = "table cell needs row/col, header or old value"
    elif opname in ("delete_slide", "duplicate_slide", "move_slide"):
        op.setdefault("expected_slide_hash", target["semantic"]["hash"])
        op.setdefault("expected_title", target["title"])
    elif opname == "insert_slide":
        for key in ("after", "before"):
            n = op.get(key)
            if isinstance(n, int):
                anchor = _slide_by_number(ctx, n)
                if anchor:
                    op[key + "_slide_id"] = anchor["slide_id"]
                    op[key + "_slide_hash"] = anchor["semantic"]["hash"]
    return op



def build_plan(discovery, prs, input_root, work_dir):
    ctx = slide_context(prs) if prs is not None else []
    ops, unresolved, parse_warnings = [], [], []
    payload = discovery.get("edit_payload")
    payload_key = discovery.get("edit_payload_key") or ""

    if payload is not None:
        items = payload if isinstance(payload, list) else (
            payload.get("edits") or payload.get("operations") or payload.get("changes") or payload.get("instructions") or payload
        )
        if isinstance(items, dict):
            items = [items]
        if isinstance(items, list):
            for item in items:
                o, u = structured_item_to_ops(item, ctx, input_root, source="case.json:%s" % payload_key)
                ops.extend(o)
                unresolved.extend(u)

    task_text = discovery.get("task_text") or ""
    # JSON instruction blocks embedded in task.md
    for block in _json_blocks(task_text):
        candidate = block
        if isinstance(block, dict):
            for key in ("edits", "operations", "changes", "instructions", "slide_edits"):
                if isinstance(block.get(key), list):
                    candidate = block[key]
                    break
        if isinstance(candidate, list) and candidate and all(isinstance(x, (dict, str)) for x in candidate):
            if any(isinstance(x, dict) and any(k in x for k in ("op", "operation", "action", "new", "old", "slide")) for x in candidate):
                for item in candidate:
                    o, u = structured_item_to_ops(item, ctx, input_root, source="task.md:json")
                    ops.extend(o)
                    unresolved.extend(u)

    # markdown instruction tables
    for row in parse_markdown_instruction_table(task_text):
        o, u = structured_item_to_ops(row, ctx, input_root, source="task.md:table")
        ops.extend(o)
        unresolved.extend(u)

    # natural-language lines
    seen_lines = set()
    for line_no, line in enumerate(task_text.split("\n"), 1):
        raw = line.strip()
        if not raw or raw in seen_lines:
            continue
        seen_lines.add(raw)
        if len(raw) > 600:
            raw = raw[:600]
        o, u = parse_instruction(raw, ctx, input_root, source="task.md", line_no=line_no)
        for item in o:
            item.setdefault("instruction", line.strip())
        ops.extend(o)
        unresolved.extend(u)

    # de-duplicate identical parsed ops (task text often repeats case fields)
    dedup, seen_ops = [], set()
    for op in ops:
        key = json_dumps({k: v for k, v in op.items() if k not in ("reason", "instruction", "source")})
        if key in seen_ops:
            continue
        seen_ops.add(key)
        dedup.append(op)
    ops = dedup

    for op in ops:
        if prs is not None:
            _capture_guards(op, ctx, prs)
        if op.get("invalid_reason"):
            unresolved.append({"source": op.get("source", ""), "op": op.get("op"),
                               "slide": op.get("slide"), "text": op.get("reason", ""),
                               "reason": op["invalid_reason"]})
    valid = [op for op in ops if not op.get("invalid_reason")]

    plan = {
        "schema": "academic-slides/edit-plan/1.0",
        "source_deck": (discovery.get("starting_deck") or {}).get("rel", ""),
        "slide_count_before": len(ctx),
        "deck_context": [{k: v for k, v in c.items() if k != "semantic"} for c in ctx],
        "slide_hashes_before": {str(c["slide_id"]): c["semantic"]["hash"] for c in ctx},
        "edits": valid,
        "unresolved": unresolved,
        "warnings": parse_warnings,
    }
    plan["plan_hash"] = sha256_text(json_dumps({k: v for k, v in plan.items() if k != "plan_hash"}))
    ensure = Path(work_dir)
    ensure.mkdir(parents=True, exist_ok=True)
    (ensure / "edits.json").write_text(json_dumps(plan) + "\n", encoding="utf-8", newline="\n")
    (ensure / "edit_plan.md").write_text(plan_markdown(plan), encoding="utf-8", newline="\n")
    return plan


def _json_blocks(text):
    blocks = []
    for m in re.finditer(r"```(?:json|JSON)?\s*\n(.*?)```", str(text), re.S):
        try:
            blocks.append(json.loads(m.group(1)))
        except Exception:  # noqa: BLE001
            continue
    return blocks


def plan_markdown(plan):
    lines = ["# 编辑计划 / Edit plan", "",
             "- 源文件 / source deck: `%s`" % plan.get("source_deck", ""),
             "- 原页数 / slides before: %s" % plan.get("slide_count_before", 0),
             "- 计划哈希 / plan hash: `%s`" % plan.get("plan_hash", ""), ""]
    lines.append("## 可执行编辑 / Applicable edits")
    if not plan.get("edits"):
        lines.append("_None._")
    for i, op in enumerate(plan.get("edits", []), 1):
        lines.append("### E%d `%s`" % (i, op.get("op")))
        for key in ("slide", "slide_id", "shape_id", "shape_name", "old", "new", "row", "col", "header", "path",
                    "image_index", "position", "final_index", "title", "body",
                    "reason", "source", "guard_source"):
            if op.get(key) not in (None, "", []):
                value = op[key]
                if isinstance(value, str) and len(value) > 220:
                    value = truncate(value, 220)
                lines.append("- **%s**: %s" % (key, value))
        lines.append("")
    lines.append("## 未解析 / Unresolved")
    if not plan.get("unresolved"):
        lines.append("_None._")
    for u in plan.get("unresolved", []):
        lines.append("- %s (slide %s): %s" % (u.get("source", ""), u.get("slide", "?"), u.get("reason", "")))
    return "\n".join(lines) + "\n"
