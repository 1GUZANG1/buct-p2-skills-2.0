---
name: research-artwork-export-preflight
description: Export a scientific artwork (matplotlib figure script) to a required format and verify the real file - physical size, dpi, colour mode, compression, embedded fonts, vector preservation and file-size limit - then report every requirement as required/measured/pass in preflight.json. Use whenever a case asks for journal-ready export (TIFF/PDF/EPS), file technical checks, or a preflight report that must reflect the actually produced file.
---

# Research Artwork Export and Preflight

## Quick start (copy-paste)

> 以下命令在技能目录内执行（技能挂载在 `/skills/weekly-skill`）。若你的技能目录不同，把第一行 `cd` 换成实际路径。

```bash
cd /skills/weekly-skill
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/export_artwork.py /input/requirements.json /input/plotting_script.py /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

Export the artwork, then reopen the produced file and measure it. A check you did not run must not appear as "verified".

## Non-negotiable rules

1. **Exact interface.** The case expects: `python3 scripts/export_artwork.py <requirements.json> <plotting_script.py> <output_dir>`. Do not invent a different entrypoint.
2. **Read the requirements first.** Parse the config JSON: `file_name`, format, physical size (in), dpi, colour mode, compression, font, transparency, line width, max file size. Missing keys are reported, not guessed silently.
3. **Measure the real file.** TIFF/PNG are re-opened with Pillow (format, px size, dpi, mode, compression tags); PDF is checked by header + MediaBox + font objects; EPS by `%!PS-Adobe` header + BoundingBox.
4. **No fake compliance.** Never claim external-software compatibility; never "fix" dpi by editing file headers; don't upscale raster content and call it native resolution. If a requirement cannot be verified from the file, say so.
5. **Honest status.** `all_pass` only when every measured metric passes and nothing failed; `status` becomes `partial`/`failed` accordingly.
6. **Contract first.** `result.json` carries the exact `case_id` and every `output_contract` field.
7. **Budget**: <=64 model requests, 900 s; run the exporter once, read `preflight.json`, fix the requirement/script assumption, rerun.

## Procedure

### Step 1 - Probe (1 request)
```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
```
Locate the requirements JSON and the plotting script (`make_figure()` returning a matplotlib Figure).

### Step 2 - Export + preflight
```bash
python3 scripts/export_artwork.py /input/<requirements>.json /input/<plotting_script>.py /app/output
```
Writes the target file (per `file_name`), `preflight.json` and `result.json`.

### Step 3 - Read the preflight report
- every metric has `required` / `measured` / `pass`;
- if a metric is unsupported by the file format, it must be reported honestly rather than passed;
- failed metrics get fixed (e.g. wrong dpi, wrong colour mode) and the exporter rerun.

### Step 4 - Verify the contract
```bash
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```
Add any missing declared field manually and rerun.

### Step 5 - Final self-check
- target file exists with the exact required name and extension;
- `preflight.json.all_pass` matches the metric list;
- no credentials in any file; text-only submission package.

## Output shape

`/app/output/result.json`:
```json
{
  "case_id": "...",
  "status": "completed | partial | failed",
  "artifacts": [{"path": "figure1.tif", "kind": "figure", "format": "tif"}],
  "preflight": {"target_file": "figure1.tif", "metrics": [{"metric": "dpi", "required": 300, "measured": 300.0, "pass": true}],
                "all_pass": true, "measured": {...}, "problems": []},
  "figure": {"path": "figure1.tif", "format": "tif", "dpi": 300},
  "requirements": {...},
  "evidence": {"preflight_method": "file re-opened and measured"},
  "uncertainty": "...", "limitations": "...", "change_records": [],
  "contract_fields": {"<declared field>": "..."}
}
```

## Failure handling

| Situation | Action |
|---|---|
| No `make_figure()` | Report the loader error in `problems`; do not fake a figure. |
| matplotlib missing | Report it honestly; the export cannot be produced in that environment. |
| EPS requires LaTeX backend | Try matplotlib EPS; if it fails, report the exact error and keep the partial artifacts. |
| Colour conversion not possible | Report measured mode vs required mode as a failed metric, do not claim success. |
| File larger than the limit | Report the measured KB vs limit; suggest compression but do not claim the limit was met. |
| PDF font embedding unclear | Report found font objects and `/FontFile*` count; state the limitation instead of asserting success. |

## Files

- `scripts/export_artwork.py` - exporter + preflight engine (`--self-test` checks a generated CMYK/LZW/300dpi TIFF).
- `scripts/case_probe.py`, `scripts/verify_contract.py` - shared probe/contract tools.
- `config/requirements.example.json` - requirement template with the keys the exporter understands.
- `examples/minimal_example.md` - synthetic worked example (marked synthetic).
