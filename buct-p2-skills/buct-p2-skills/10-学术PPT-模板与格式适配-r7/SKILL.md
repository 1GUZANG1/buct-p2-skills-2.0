---
name: academic-deck-template-adapter
description: Adapt an existing academic deck to a target template with real master/layout inheritance - open the template as the base deck (slide size, masters, layouts, theme), rebuild every source slide on a chosen template layout, apply font/size/colour/footer/page-number rules, shrink overflowing text with a floor, and report per-slide layout usage and overflow. Use when a case asks to apply a template, unify formatting across a deck, fix font/colour/layout consistency or re-layout slides into a required template.
---

# Academic Deck Template Adapter

## Recommended for capable agents / 强 Agent 走此路径

**case_probe → read → plan / override → run → check**. Start in `/skills/weekly-skill`.

1. Run `python3 -B scripts/case_probe.py --case /input/case.json --input-dir /input`. Read the inventory, task.md, case.json and actual materials. Inspect contract properties even if the probe lists no fields. Identify the starting deck and target by opening both.
2. Plan each slide against the source, audience, time, required layout and protected content. Keep a working copy of the rules in `/app/work/rules.json` and remove the example footer unless requested. Inspect code and adjust rules as needed.
3. Run `python3 -B scripts/adapt_template.py --case /input/case.json --deck /input/start.pptx --template /input/template.pptx --rules /app/work/rules.json --out /app/output` with the discovered paths.
4. Reopen the PPTX, compare every slide, figure and note with its source, inspect previews and evidence, then run `python3 -B scripts/verify_contract.py --case /input/case.json --result /app/output/result.json --json-out /app/output/contract_check.json`. Resolve omissions, rerun and recheck. See the detailed procedure below.

**Assets / 生图与素材**. Prefer original figures. Check labels, axes, legends, image hashes and aspect ratios. If the task explicitly permits a new illustration, use an available image tool or deterministic composition from supplied assets in the working copy. Record the source, method, edits and page, label illustrations clearly and verify them individually. Never generate scientific findings or substitute an illustration for missing data.

## Weak-model fallback / 弱模型 fallback

若你只想一条命令/无法规划：`python3 -B /skills/weekly-skill/auto.py`（弱模型 fallback，等价 auto + check）。

Defaults are `/input`, `/app/work`, `/app/output`. Inspect `result.json` status, problems and `contract_check.json` even on exit 0. Ambiguous files, unhandled plans or missing dependencies need review. See [ACCEPTANCE.md](ACCEPTANCE.md) for flags and limits.

Real template adoption means the deck is built FROM the template, not recoloured to look like it.

## Non-negotiable rules

1. **Read the deck, template, and formatting rules first.** Run `python3 scripts/case_probe.py`; inspect `task.md` for target template, font/colour/size hierarchy, footer and export requirements.
2. **Template is the base deck.** The script opens the template file, keeps its masters/layouts/theme/slide size, removes only its sample slides, and creates every new slide from `template.slide_layouts`. Inheritance is then genuinely present in the file.
3. **Content comes from the source deck only.** No invented text, numbers or images; unmatched objects are reported, not re-created.
4. **Fit within the content area**: text is shrunk (floor from rules) before it is allowed to overflow; unresolved overflow is listed in `problems`.
5. **Pictures keep aspect ratio** inside the content area; they are never stretched to fill.
6. **Consistency pass**: same fonts/sizes/colours/footer/page-number rules applied to every slide; the layout actually used per slide is recorded.
7. **Verify**: re-open the output, compare slide counts, check the layout usage map, render previews (PowerPoint PNGs with measured bounds, LibreOffice PDF or approximate PNGs with partial status).
8. **Contract first**: `result.json` contains the exact `case_id` and every `output_contract` field.
9. **Budget**: <=64 model requests, 900 s.

## Procedure

### Step 1 - Probe (1 request)
```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
```
Locate source deck, template deck, formatting rules (fonts/sizes/colours/footer/page size).
Compare the source and target masters, layouts and placeholders. Record page number, claim, source section or figure, speaker cue, seconds and intended layout in the working plan. Flag any mismatch between task and deck before adapting.

### Step 2 - Encode the rules
Use the supplied configuration as a starting point. Pass the edited copy with `--rules`. This is the original adapter's override interface. A slide-by-slide plan guides agent decisions and review.
`config/template_rules.json`:
```json
{"font_family": "Arial", "title_size": 28, "body_size": 16, "caption_size": 10, "min_size": 9,
 "colors": {"primary": "0072B2", "text": "1a1a1a", "footer": "808080"},
 "content_margin_in": 0.55, "footer_text": "Group meeting 2026", "page_numbers": true}
```

### Step 3 - Adapt
```bash
python3 scripts/adapt_template.py --deck /input/source.pptx --template /input/template.pptx \
  --rules config/template_rules.json --out /app/output
```
Writes `adapted.pptx`, `adapt_report.json` (per-slide template layout / text-fit / pictures / notes), previews and `result.json`.
The adapter discovers case.json beside the source deck. Pass `--case /input/case.json` explicitly for nested decks.

### Step 4 - Check the report
- every slide names a template layout from the template's layout list;
- check size_in and inheritance_match for the selected layout, master and theme;
- overflow frames = 0 or explicitly listed;
- pictures placed with preserved aspect ratio.
- compare `evidence_map` against the paper and the saved file. Add verified section/page/figure references required by the case. A matching title alone cannot establish a claim.
- inspect every page for overlaps, off-slide footers, clipped captions and missing or extra content. Correct the working copy or record unresolved issues as partial. Approximate PNGs show picture boxes and cannot confirm font or image fidelity.

### Step 5 - Verify the contract
```bash
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

### Step 6 - Final self-check
- slide count preserved; no content invented;
- fonts/sizes within the rule hierarchy (or floor reported);
- text files only; no credentials.

## Output shape

```json
{
  "case_id": "...",
  "status": "completed | partial | failed",
  "artifacts": [{"path": "adapted.pptx", "kind": "editable_deck", "format": "pptx"}],
  "template": {"size_in": [13.333, 7.5], "layouts": ["Title Slide", "Title and Content"], "masters": ["Office Theme"]},
  "layouts_used": ["Title Slide", "Title and Content"],
  "slides": [{"source_slide": 1, "template_layout": "Title Slide", "text_fit": [], "pictures": 0, "notes": true}],
  "previews": [{"path": "render/slide_01.png", "kind": "real_render"}],
  "evidence": {"inheritance": "every slide was created from template_prs.slide_layouts"},
  "uncertainty": "...", "limitations": "...", "change_records": [],
  "contract_fields": {"<declared field>": "..."}
}
```

## Failure handling

| Situation | Action |
|---|---|
| Template missing/unreadable | Exit with `failed`; do not approximate a template. |
| Template has only a cover layout | Content slides fall back to the first multi-placeholder non-cover layout; the choice is recorded. |
| Source slide has tables/charts as objects | They are skipped and reported (not re-created); text/pictures still copied. |
| Text still overflows at floor | Kept at the floor, listed in `problems`, and named in `uncertainty`. |
| Picture aspect ratio unclear | Uses the image's own size; never stretches. |
| No PowerPoint or LibreOffice | Approximate previews only. Keep partial status. |

Review frames, placements, used_slots and geometry on each slide. Each picture uses a distinct cell. Check office_bounds and corrections against the final export. Inspect master artwork, dense type, source crops and any skipped shapes. See ACCEPTANCE.md.

## Files

- `scripts/adapt_template.py` - template-based rebuild + fitting + report (`--self-test`).
- `scripts/pptx_utils.py` - deck IO, fitting, previews, contract glue.
- `scripts/case_probe.py`, `scripts/verify_contract.py` - shared tools.
- `config/template_rules.json` - formatting rules template.
- `examples/minimal_example.md` - synthetic source+template example.
