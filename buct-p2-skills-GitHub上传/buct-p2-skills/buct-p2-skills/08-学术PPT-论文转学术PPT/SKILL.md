---
name: paper-to-academic-deck
description: Turn a structured paper outline into an editable academic presentation - one claim per slide, page roles (question/method/result/limitation/conclusion), figures embedded only when the real file exists, per-slide source footnotes, speaker notes, template layouts when a template deck is supplied, plus slides plan / evidence map / previews and an integrity check. Use when a case asks to build an academic PPT from a paper or research material under audience/duration/slide-count constraints.
---

# Paper to Academic Deck

## Quick start (copy-paste)

> 以下命令在技能目录内执行（技能挂载在 `/skills/weekly-skill`）。若你的技能目录不同，把第一行 `cd` 换成实际路径。

```bash
cd /skills/weekly-skill
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/build_deck.py --outline /app/work/outline.json --out /app/output --template /input/template.pptx
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

Structure first, slides second: the outline is the contract, the deck is its deterministic rendering.

## Non-negotiable rules

1. **Read the paper yourself first** (the agent's reading is the source of truth). Then write `outline.json`: per slide `role`, `title`, `bullets`, optional `figure.path/caption/source`, `source` (section/figure/table/page), `notes`.
2. **One claim per slide.** Bullets are phrases, not paper paragraphs (the builder caps 6 bullets and splits continuations).
3. **Never invent numbers, figures or citations.** Figures are embedded only when the referenced file exists; otherwise the slide carries the text and the source footnote and the limitation is recorded in `result.json`.
4. **Every content slide gets a source footnote** (section/figure/page) so the evidence map is complete.
5. **Template wins when supplied**: use the template deck as the base so slide size, masters, layouts and theme are inherited; only the content is added.
6. **Speaker notes are mandatory** for every slide; write explain/transition notes, not a copy of the bullets.
7. **Verify and preview**: re-open the saved pptx (integrity), count slides vs the limit, check notes/source coverage, and render previews (real PDF via LibreOffice when available; otherwise clearly-labelled approximate PNGs).
8. **Contract first**: `result.json` carries the exact `case_id` and every `output_contract` field.
9. **Budget**: <=64 model requests, 900 s.

## Procedure

### Step 1 - Probe (1 request)
```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
```
Read `task.md` for audience, duration, slide-count limit, template and source-location requirements; read the paper.

### Step 2 - Write the outline
`outline.json` (see `config/outline.example.json`). Rules of thumb: cover + question + method + 1-3 result slides + limitation + conclusion; 1 slide ≈ 1-2 min.

### Step 3 - Build
```bash
python3 scripts/build_deck.py --outline /app/work/outline.json --out /app/output --template /input/template.pptx
```
(code drops `--template` when the case has none). Writes `presentation.pptx`, `slides_plan.json`, `evidence_map.json`, `speaker_notes.md`, previews and `result.json`.

### Step 4 - Check the verification block
- slide count <= limit; every slide has notes; every content slide has a source;
- evidence map slide numbers match the deck order;
- preview kind is `real_render` (LibreOffice) or explicitly `approximate_layout_preview`.

### Step 5 - Verify the contract
```bash
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

### Step 6 - Final self-check
- numbers on slides trace back to the paper sections listed in `source`;
- no placeholder/fabricated figure; text files only in the package; no credentials.

## Output shape

```json
{
  "case_id": "...",
  "status": "completed | partial | failed",
  "artifacts": [{"path": "presentation.pptx", "kind": "editable_deck", "format": "pptx"}],
  "deck": "presentation.pptx",
  "slides": [{"index": 0, "role": "question", "title": "...", "layout": "Title and Content", "source": "Sec. 1, p.2", "notes": "..."}],
  "evidence_map": [{"slide": 1, "role": "question", "claim": "...", "source": "Sec. 1"}],
  "previews": [{"path": "render/presentation.pdf", "kind": "real_render"}],
  "template_used": "template.pptx",
  "evidence": {"notes_coverage": true, "source_coverage": true, "preview_kind": "real_render"},
  "uncertainty": "...", "limitations": "...", "change_records": [],
  "contract_fields": {"<declared field>": "..."}
}
```

## Failure handling

| Situation | Action |
|---|---|
| Outline unreadable/empty | Exit honestly with `failed`; do not fabricate a deck. |
| python-pptx missing | Report it; no deck is produced rather than a fake file. |
| Figure file missing | Build the slide without the image, keep the caption/source, record it in `problems`. |
| Over slide limit | The builder reports it in `problems`; agent must re-cut the outline and rebuild. |
| No LibreOffice | Approximate layout previews are produced and labelled; say so in the summary. |
| Template layout mismatch | Falls back to a content layout; the layout actually used is recorded per slide. |

## Files

- `scripts/build_deck.py` - outline -> pptx + plan/evidence/notes/previews (`--self-test`).
- `scripts/pptx_utils.py` - deck IO, text fitting, previews, contract glue.
- `scripts/case_probe.py`, `scripts/verify_contract.py` - shared tools.
- `config/outline.example.json` - outline schema template.
- `examples/minimal_example.md` - synthetic outline example.
