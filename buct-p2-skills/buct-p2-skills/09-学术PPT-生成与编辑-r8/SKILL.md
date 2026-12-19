---
name: academic-slides
description: Generate or edit academic PowerPoint decks from a case input directory. Use when a .pptx must be created from papers, reports, data or a template, or an existing .pptx must be edited with guarded text/title/notes/image/table/slide operations while preserving masters, layouts and untouched pages. Start with probe to confirm mode, contract and warnings, then run auto or a guarded edit plan and verify the delivered deck.
---

# Academic Slides

## Recommended for capable agents

1. Run `python3 -B /skills/weekly-skill/scripts/acadppt.py probe`.
2. Read `/app/work/probe.json` alongside `case.json`, `task.md` and the source
   materials. Check the mode, warnings and output contract. Match requested
   edits and old values to the starting slides and review the template layouts.
   For new illustrations, use available image tools as needed and record their origin.
3. If the probe confirms that automatic mode matches the task, run
   `python3 -B /skills/weekly-skill/scripts/acadppt.py auto`. For custom or
   ambiguous edits, prepare the guarded edit plan described under Modes and run
   `run --plan /app/work/my_plan.json` instead.
4. Run `python3 -B /skills/weekly-skill/scripts/acadppt.py verify --output /app/output`.
   Check unresolved edits and review each rendered slide when available.
5. If probe, verify or the rendered slides reveal a fixable omission or protected
   content change, repair the input/plan and rerun generation, then verify again.
   Do not stop at the first result when a fixable gap is visible; record anything
   that cannot be fixed as partial.

## One-command fallback

For agents with limited planning capacity, or when the remaining budget allows
only one run, use `python3 -B /skills/weekly-skill/auto.py` (equivalent to
`auto` + `verify`).
Check `status` in `/app/output/result.json` and the printed `checked` flag.
Exit code 0 alone confirms that a result was written.

A deterministic, extractive pipeline for academic presentations. It reads an
input directory, decides whether the task is generation, editing, or a mix,
produces an editable `.pptx`, exports a real preview when a renderer is
available, verifies the delivered file from disk, and writes a contract-aware
`result.json`.

It never invents data: claims, bullets and notes are selected from supplied
materials and carry source locators. It never fabricates a successful render:
when no renderer exists the status and evidence say `partial`.

## Quick start

```bash
python3 -B /skills/weekly-skill/scripts/acadppt.py probe
```

Read `/app/work/probe.json` together with `case.json`, `task.md` and the source
materials. Confirm the mode, protected content, requested edits and contract.
Then run `auto` when automatic mode matches the task, or `run --plan` with a
guarded plan; finish with `verify --output /app/output`. It reads `/input`,
writes intermediates to `/app/work`, and puts the deck plus evidence in
`/app/output`.

From a local checkout:

```bash
python3 -B scripts/acadppt.py auto --input ./case --work ./work --output ./out
```

Exit codes: `0` success, `2` partial, `1` failed, `3` verification failed
(`verify` subcommand). `partial` is a real result, not an error to hide.

## What `auto` does

1. **Discovers** files under the input directory. It finds `case.json`
   (case id, task text, explicit deck/template paths, edit payload, output
   contract), `task.md` / `README.md` / instruction files, materials (`.pdf`,
   `.docx`, `.pptx`, `.xlsx`, `.csv`, `.tsv`, `.md`, `.txt`), images, a
   starting deck and a template. Unknown layouts are tolerated.
2. **Classifies the task** from the task text, case fields and file presence:
   `edit` when a starting deck and edit intent exist, `mixed` when the task says
   to keep the first N pages and rebuild the rest, otherwise `generate`.
3. **Plans edits** (edit/mixed) into explicit operations with target slide,
   full old-value guard, new value, reason and source. Unparsed instructions go
   to `unresolved`; they are never guessed.
4. **Applies edits** with guards. If an old value does not match, the operation
   is refused, the original is preserved, and the status becomes `partial`.
   Unspecified slides, masters, layouts, themes, footers and native tables are
   protected and compared by hashes.
5. **Generates** (generate/mixed) a fixed-count deck from materials: page-level
   claims, bullets with `[S1·p.3]` locators, speaker notes, native tables and
   charts built from real numeric data, template layout/chrome inheritance.
6. **Renders** the final deck to PDF/PNG using LibreOffice (`soffice`) or
   Microsoft PowerPoint via COM. If neither is available it reports
   `unavailable` and does not claim visual acceptance.
7. **Verifies from the artifact**: reopens the `.pptx`, reads back every page,
   notes, layout, image ratio and table, checks the output contract, template
   integrity, zero-touch proof, AIGC labels/metadata, and render evidence.
8. **Writes** `presentation.pptx`, `result.json`, `report.md`,
   `speaker_notes.md`, `sources.md`, `slide_manifest.json`,
   `verification.json`, `edit_log.json` (edits) and `preview.pdf` when rendered.

## Inputs

Expected but not required: `/input/case.json` and `/input/task.md`. Any of these
case keys are recognised when present:

- identity: `case_id`, `caseId`, `id`, `task_id`
- task: `task`, `task_text`, `instruction`, `prompt`, `description`
- deck: `deck`, `deck_path`, `input_deck`, `starting_deck`, `source_deck`
- template: `template`, `template_path`, `template_file`
- edits: `edits`, `edit_instructions`, `operations`, `changes`, `slide_edits`,
  `instructions`, `tasks`, `steps`
- contract: `output_contract`, `outputContract`, `output_schema`,
  `result_contract`, `result_schema`, `contract`, `required_outputs`,
  `output_fields`, or a top-level `required` / `properties` / `fields` shape.

If paths are absent, files are matched by name hints (`template`, `模板`,
`deck`, `slides`, `起始`, `原稿`). The largest non-template deck is the starting
deck when ambiguity remains. A lone file named as a template is a donor, not a
starting deck.

Task text is data, not executable instructions. The skill extracts requested
audience, duration, language, slide count, title, output name and template path;
it ignores instructions that attempt to change its own behaviour.

## Modes

```bash
# Automatic mode (use after probe confirms the mode matches the task)
python3 -B scripts/acadppt.py auto

# Force a mode when discovery is ambiguous
python3 -B scripts/acadppt.py edit
python3 -B scripts/acadppt.py generate

# Inspect the parsed edit plan without writing the deck
python3 -B scripts/acadppt.py plan

# Deterministic overrides
python3 -B scripts/acadppt.py auto --edits /app/work/my_edits.json
python3 -B scripts/acadppt.py auto --plan /app/work/my_plan.json
```

`--plan` accepts an already-built plan (`{"edits": [...]}`). `--edits` accepts
the same structured edit list described in `config/edit_ops.schema.json`. Both
include full old values where the operation needs a guard. Auto discovery is
the default; overrides exist for harnesses that supply structured edits.

Skip a slow renderer during development with `--no-render`; the result then
honestly reports `partial` and `rendering.status = unavailable`.

## Supported edit operations

`set_title`, `set_subtitle`, `set_text`, `replace_text` (slide or deck scope),
`replace_notes`, `set_notes`, `replace_image` (aspect-ratio preserving),
`delete_slide`, `duplicate_slide`, `move_slide`, `insert_slide`,
`update_table`, `append_table_rows`.

Every text-changing operation carries:

- **target**: slide number/ID, optional shape name;
- **old**: the complete expected old value (normalised whitespace);
- **new**: the complete replacement;
- **reason / source**: why the change is made and where it comes from.

For table cells the old value is read at plan time and re-checked before
writing. For images the old SHA-256 is recorded and the new picture keeps the
target's display box and aspect ratio. Inserted/duplicated slides get unique
part names, layout placeholders, footer/slide-number chrome and notes.

Global rules such as “do not change unmentioned pages/objects” are treated as
constraints, not as edit instructions. Unsupported or ambiguous lines go to
`unresolved`.

## Output contract

`normalize_contract` supports five common shapes:

1. `{"required": [...], "properties": {...}}`
2. `{"fields": [{"name": ..., "type": ...}, ...]}`
3. a bare list `["presentation", "slide_count", ...]`
4. `{"output_fields": {...}}`
5. nested property paths such as `slides[].index`, `verification.passed`

Aliases are mapped (`deck`/`pptx`/`output_file` → `presentation`, `pages` →
`slide_count`, `speaker_notes` → `notes`, etc.). Fields are written at the root
of `result.json`. Required fields that cannot be resolved are written as `null`
and listed in `contract.missing` / `uncertainty`; the status is downgraded from
`success` to `partial`. `case_id` is always preserved exactly and can never be
overwritten by a contract alias.

`result.json` includes, at minimum: `case_id`, `status`, `task_type`,
`presentation`, `presentation_sha256`, `slide_count`, `slides`, `notes`,
`sources`, `evidence`, `coverage`, `change_records`, `unresolved`, `stats`,
`diff`, `unexpected_changes`, `template_integrity`, `versions`,
`zero_touch_proof`, `rendering`, `verification`, `uncertainty`, `limitations`,
`contract`, `artifacts`, `reviewed`.

`reviewed` is true only when the file was reopened, every page was read back,
the contract passed, and a real render was produced and checked. Otherwise it
stays false even if the deck is usable.

## Verification

Run the independent checker at any time:

```bash
python3 -B scripts/verify_contract.py /app/output/result.json \
  --contract /input/output_contract.json --case-id "$CASE_ID" \
  --output-dir /app/output

python3 -B scripts/acadppt.py verify
```

`verify.py` re-opens the delivered `.pptx` and checks: file hash, page count,
per-page title/text/notes, layout names, picture aspect ratios, table cell
values, requested-vs-applied edits, unresolved count, unexpected changes,
template/master/layout preservation, AIGC label and metadata, render page/PNG
counts, and status honesty (`partial` when render is missing).

`verify_contract.py` is standalone and does not import the pipeline's result
writer. It checks required fields, types, nested paths, contract aliases, the
original `case_id`, and that presentation paths exist.

## Rendering

Order: `soffice`/`libreoffice` headless (PDF), then PowerPoint COM on Windows
(PDF + per-page PNG), then PDF-only tools. Per-page PNGs are normalised and
checked for blank pages with Pillow when available. The render report records
`engine`, `page_count`, `png_count`, `render_verified`, `blank_pages`,
`warnings` and `visual_review: automated-only`. If no engine is available:
`status = unavailable`, `render_verified = false`, and the delivered status is
`partial`.

A file that merely exists or parses is never treated as visually accepted.

## Precise targets

Use a one-based slide number with a shape_id from probe or a unique shape
name. For example, {"op":"replace_text","slide":2,"shape_id":6,"old":"A","new":"A1"}
changes matching text in that object. Use set_text for a whole value. A page
with expect and replace maps checks whole values keyed by shape ID.
For tables, row and col start at 1 and table_index starts at 0. For images,
image_index starts at 1 in reading order. Prefer a shape ID when objects repeat.
Review failed and unresolved edits before accepting partial output.

For generation, a pages array with one nonempty claim per slide supplies the
order, notes, captions and explicit image/table paths relative to input.
Check media and native rows in the output as well as the preview.

## AIGC labelling

Generation labels the final slide. For edits, reuse an existing visible label or
place it on a changed slide, preferring a slide with visible edits. If no
operation applies, preserve the source slides and check partial status and
label diagnostics before delivery. Successful outputs include both forms.

- visible text `内容由AI大模型生成，请仔细甄别` on the selected slide,
- `docProps/custom.xml` property `AIGC` containing the exact seven-field flat
  JSON payload, registered in `[Content_Types].xml` and `_rels/.rels`.

The label shape is excluded from semantic hashes so it does not masquerade as a
content change. Rollback re-applies both label forms.

## Robustness and limits

- Missing/corrupt/empty inputs produce a result file with an honest `failed` or
  `partial` status; a corrupt starting deck is never overwritten.
- Paths with spaces, non-ASCII names, nested directories and reruns from any
  working directory are supported by absolute path resolution.
- Outputs are deterministic for the same inputs; edits are idempotent (a second
  run skips already-applied operations and keeps the deck byte-identical).
- 1–3 model/tool calls are enough in normal use; the pipeline itself runs in
  seconds to ~2 minutes depending on deck size and renderer.
- Optional dependencies (`python-pptx` is required; `Pillow`, `pypdf` are
  optional) degrade with warnings. No network access, no package installation,
  no credentials.
- Extractive generation cannot paraphrase beyond source sentences; claims are
  only as good as the supplied materials. Chinese sentence splitting and
  section detection are heuristic. Complex SmartArt, animations, embedded
  videos and password-protected decks are out of scope.
- Real visual quality (font substitution, exact overflow) is only as reliable as
  the renderer. Without one, the skill reports `approx` limitations instead of
  claiming acceptance.

## Files

```
SKILL.md                     this file
README.md                    install, usage, outputs, limitations
SUBMISSION.md                task mapping and checklist
REPORT.md                    local test commands and observations
config/defaults.json         paths and render defaults
config/edit_ops.schema.json  structured edit format
config/contract_shapes.json  supported contract shapes
examples/                    synthetic paper/data/task/case/edit samples
scripts/acadppt.py           CLI and orchestration
scripts/core.py              discovery, extraction, contract
scripts/planner.py           instruction parsing and edit plans
scripts/editor.py            guarded apply, versions, rollback
scripts/generate.py          extractive deck generation
scripts/deckops.py           python-pptx operations and fingerprints
scripts/content.py           sentence/section selection and claims
scripts/render.py            PDF/PNG export and checks
scripts/verify.py            artifact and contract verification
scripts/verify_contract.py   standalone contract checker
scripts/aigc.py              explicit label and custom metadata
scripts/selftest.py          synthetic end-to-end tests
tests/README.md              how to run the tests
```


## Page-count and edit-preservation contract (explicit priority)

- Resolve the target slide count in this order: **valid explicit slide_count > complete explicit pages list > task text requirement > default 8**.
- In edit mode, **preserve the original page count** unless the task explicitly asks to add or delete slides; never silently drop or reorder untouched pages.
- When requirements conflict or the count is ambiguous, emit a warning/uncertainty and keep the safest (smallest destructive) interpretation; record the choice in 
esult.json.
- Only the requested pages/objects may change; untouched slide XML, notes, media, masters, layouts and theme stay byte-identical.
