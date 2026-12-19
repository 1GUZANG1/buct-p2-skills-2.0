# How to verify an adaptation

Use a fresh output directory per run. Keep input files read-only. Python 3.8+ and python-pptx are required for deck production. The local checks used Python 3.12 and python-pptx 1.0.2. Pillow enables approximate geometry previews. LibreOffice enables real PDF export.

## Quality path

Run the commands in SKILL.md from the package root. Confirm the case ID, contract, input paths and template role against the actual materials. Compare the proposed rules with the task. The bundled footer is illustrative. Use an empty string for an unrequested footer. The synthetic smoke test writes under the current directory.

```sh
python3 -B scripts/adapt_template.py --self-test
```

For a real case, inspect these pairs after running the adapter.

| Files | Checks |
|---|---|
| Source and adapted.pptx | Reopen both, compare slide count, editable titles, body lines, speaker notes, figure labels, order and image proportions. |
| Template and adapted.pptx | Compare slide size, master, layout and placeholder relationships. Check that sample slides disappeared. Matching dimensions alone are insufficient. |
| adapt_report.json and result.json | Review each layout, text_fit, picture_errors, problems and evidence_map. Source and output image lists contain SHA-256 hashes. A title_match gives the first literal line in a top-level UTF-8 text file of at most 2 MB. Check the actual paper for support. |
| Render and editable file | Compare every slide at presentation scale. Check small text, cropping, overlap, substitution and missing graphics. PNG boxes are approximate. Record the absence of a real export when required. |
| case.json and contract_check.json | Verify exact ID, requested paths, field types, contents and file existence. The original verifier only looks for names and ID. Add justified case-specific fields and rerun verification. |

The adapter reflows nonempty top-level text blocks into editable placeholders or text boxes. Check the reading order, especially with several blocks. The first slide uses the original cover heuristic. Content layout selection still uses English names first. A native slot needs clear bounds and an empty text frame. If there are too few slots, review the new grid in the reserved right column or bottom strip. A null slot means a new cell. Image errors, missing content, unsupported charts, tables or groups, geometric conflicts and unresolved overflow require review.

On Windows with desktop PowerPoint, scripts/office.py calls render_windows.txt through Windows PowerShell using a read-only COM presentation. Inspect the final PNGs and office_bounds. Positive spill_pt above 1 point triggers up to two size reductions followed by re-export. Check corrections for final sizes. LibreOffice produces a real PDF without COM measurements. With neither renderer the adapter returns partial and the direct CLI exits 1. Inspect rendering.errors. Run --self-test with Office for a complete pass.

## Fallback checks

```sh
python3 -B /skills/weekly-skill/auto.py --in /input --out /app/output --work /app/work
```

- No arguments uses those paths. Long options are `--input`, `--output`, `--work`. Environment defaults are SKILL_INPUT, SKILL_OUTPUT and SKILL_WORK. The wrapper tolerates unknown arguments. Omitted command, `auto` and `run` use the same path.
- Use `--deck` and `--template` with absolute paths if automatic PPTX selection is ambiguous. The fallback looks for template, 模板 or 母版 in the template filename and a unique remaining or conventionally named source. It cannot infer scientific intent from filenames.
- The fallback reads template_rules.json, format_rules.json or rules.json in that order under input. Override with `--rules` or `--override`. A final `--plan` may supply a rules object such as `{"rules":{"body_size":18,"footer_text":""}}`. Use absolute paths. Unsupported slide plans and unreadable plans produce warnings and partial status. Preserve the source for agent review.
- Check case_probe.json in work and result.json plus contract_check.json in output. Exit 0 indicates a result was written. With missing python-pptx or an ambiguous source expect partial, no claimed deck and possibly a failed contract. Never reuse unlisted files from an earlier run.
- For a repeatable comparison, run both paths on the same input with equivalent rules and distinct output folders. Compare reopened content, layouts, per-page hashes, notes and verifier reports. ZIP timestamps can differ.
