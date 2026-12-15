---
name: academic-deck-editor
description: Apply instruction-driven edits to an existing academic presentation - replace/rewrite text, set titles and speaker notes, swap images, add/delete/duplicate/reorder slides - with every operation validated, applied, diffed and version-snapshotted so any edit can be traced or reverted. Use when a case asks to edit, iterate or revise a slides.pptx deck rather than build one from scratch.
---

# Academic Deck Editor

## Quick start (copy-paste)

> 以下命令在技能目录内执行（技能挂载在 `/skills/weekly-skill`）。若你的技能目录不同，把第一行 `cd` 换成实际路径。

```bash
cd /skills/weekly-skill
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/edit_deck.py --deck /input/deck.pptx --edits /app/work/edits.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

Edits are operations with before/after evidence, not free-form rewrites.

## Non-negotiable rules

1. **Read the deck and the edit instructions first.** Run `python3 scripts/case_probe.py`; inspect `task.md` and the starting deck.
2. **Turn instructions into `edits.json` operations** - do not hand-edit the pptx. Supported: `replace_text`, `set_title`, `set_bullets`, `set_notes`, `replace_image`, `add_slide`, `delete_slide`, `duplicate_slide`, `reorder`.
3. **Never invent content**: replacements come from the case's correct text; unsupported asks are reported, not improvised.
4. **Keep a version trail**: the original is snapshotted to `versions/v00_original.pptx`; the edited deck to `versions/v01_edited.pptx`; `slide_diff.json` lists what changed per slide.
5. **Every operation reports status** (`applied` / `no_match` / `failed` / `unsupported`); a missing match is an outcome, not a silent skip.
6. **Verify integrity**: re-open the saved deck, compare slide counts and inventories, and produce previews (real PDF via LibreOffice when available; otherwise clearly-labelled approximate PNGs).
7. **Contract first**: `result.json` has the exact `case_id` and every `output_contract` field.
8. **Budget**: <=64 model requests, 900 s.

## Procedure

### Step 1 - Probe (1 request)
```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
```
List the deck's slides/shapes/notes and read the edit requirements.

### Step 2 - Write the edit instructions
`edits.json` (see `config/edits.example.json`), e.g.:
```json
{"operations": [
  {"type": "replace_text", "old": "3.2%", "new": "3.4%", "slide": 2},
  {"type": "set_title", "slide": 3, "text": "Revised results"},
  {"type": "set_notes", "slide": 3, "text": "explain the change"},
  {"type": "reorder", "order": [0, 1, 3, 2]}
]}
```

### Step 3 - Apply
```bash
python3 scripts/edit_deck.py --deck /input/deck.pptx --edits /app/work/edits.json --out /app/output
```
Writes `edited.pptx`, `slide_diff.json`, `versions/`, previews and `result.json`.

### Step 4 - Check the operation log
- every intended operation `applied`;
- `no_match` items must be investigated (text may be split across runs / different punctuation);
- slide count matches the target after add/delete.

### Step 5 - Verify the contract
```bash
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

### Step 6 - Final self-check
- edit diff matches the instructions; nothing else changed;
- original version preserved; previews honest; text files only; no credentials.

## Output shape

```json
{
  "case_id": "...",
  "status": "completed | partial | failed",
  "artifacts": [{"path": "edited.pptx", "kind": "editable_deck", "format": "pptx"}],
  "deck": "edited.pptx",
  "operations": [{"op": "replace_text", "old": "3.2%", "new": "3.4%", "matches": 1, "status": "applied"}],
  "slide_diff": [{"slide": 2, "texts_changed": true}],
  "previews": [{"path": "preview/slide_01.png", "kind": "approximate_layout_preview"}],
  "evidence": {"versions": ["versions/v00_original.pptx", "versions/v01_edited.pptx"]},
  "uncertainty": "...", "limitations": "...", "change_records": [],
  "contract_fields": {"<declared field>": "..."}
}
```

## Failure handling

| Situation | Action |
|---|---|
| Deck unreadable | Exit with `failed`; do not fabricate an edited deck. |
| Text not found | Log `no_match`; inspect the actual text (runs/punctuation) and retry with the exact string. |
| Image file missing | Log `file_missing`, keep the old image, report it. |
| Invalid reorder permutation | Operation rejected with `invalid_permutation`; fix the order list. |
| python-pptx missing | Report it; no fake deck. |
| No LibreOffice | Approximate previews only, explicitly labelled. |

## Files

- `scripts/edit_deck.py` - operation engine + versions + diff + previews (`--self-test`).
- `scripts/pptx_utils.py` - deck IO, duplication/reorder, previews, contract glue.
- `scripts/case_probe.py`, `scripts/verify_contract.py` - shared tools.
- `config/edits.example.json` - operation schema template.
- `examples/minimal_example.md` - synthetic edit sequence.
