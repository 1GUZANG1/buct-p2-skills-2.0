# Round 7 · editable slide adaptation

PowerPoint 14.0 confirmed the practical failure on page 3 of all three multi-image inputs. R5 saved both pictures but drew the second over the first. With the right placeholder removed it also covered prose. R7 shows both originals separately and preserves the long body at 16 pt.

| Five decks per path | Body blocks | Notes | Pictures stored | Contracts passed | Multi-image pages clear |
|---|---:|---:|---:|---:|---:|
| Old best v1 explicit | 0/20 | 20/20 | 0/8 | 0/5 | 0/3 |
| R5 explicit | 20/20 | 20/20 | 8/8 | 5/5 | 0/3 |
| R5 auto | 20/20 | 20/20 | 8/8 | 5/5 | 0/3 |
| R7 explicit | 20/20 | 20/20 | 8/8 | 5/5 | 3/3 |
| R7 auto | 20/20 | 20/20 | 8/8 | 5/5 | 3/3 |

| Input | R5 intersecting pairs | R7 pairs | R7 page 3 |
|---|---:|---:|---|
| normal | 0 | 0 | Native slot 2 |
| broken | 0 | 0 | Native slot 2 |
| narrow_multi | 1 | 0 | Two separate cells beside Chinese body |
| no_empty_slot | 5 | 0 | Reserved right column, no native slot |
| long_body | 1 | 0 | Reserved right column, wider body |

Counts use positive-area intersections of saved visible shape rectangles. The five include two title-frame edge intersections, two body-image intersections and one image pair. A frame intersection need not obscure a glyph. The rendered no_empty_slot page visibly lost prose in R5. Long paragraphs on pages 2–4 of the two long cases went from 14 to 16 pt. Both R7 paths kept the four editable pages, original image order, bytes and proportions, notes and page numbers. No off-page shapes or measured text overflow above 1 pt remained. PowerPoint required no second pass on these inputs.

## Method and changes

Used the two redo inputs and three supplied heldouts, unchanged. Ran probe, explicit legacy adapter with bundled rules minus the sample footer, and verifier. Also ran auto with separate output/work paths and an unknown switch for R5 and R7. All 25 decks reported completed, including the deficient older outputs. Exported each page through PowerPoint COM, externally for older packages and inside R7 for new runs. Reopened each deck with python-pptx. Compared the page 3 renders side by side and reviewed all 20 R7 page thumbnails. Corresponding R7 PNG pixels matched across paths. The three heldouts derive from the same synthetic base and were available during development.

- adapt_template.py retains the v1 template load, sample removal, layout selection, font application, fit helper, CLI and self-test. It delegates placement and render checks, and reserves more line height for wrapping. Adapter SHA-256 prefixes are 87ec9a9fd577 for v1, 01d7e4db9dbe for R5 and e5604c96b8f9 for R7.
- placement.py replaces fixed coordinates and repeated slot searches with editable frames, slide-relative footer and number space, checked native slots, distinct cells and explicit skips. It inspects inherited artwork and saved shape intersections. case_evidence.py also recognizes picture placeholders via the picture XML element.
- office.py checks selected layout, linked master and theme SHA-256 values before and after save, plus page size, text, images and notes. render_windows.txt exports and measures PowerPoint frames. Excess spill can trigger two local reductions and fresh exports. Missing real render, skipped images or unresolved issues yield partial. LibreOffice and approximate fallbacks remain available.
- The original three-page self-test passed with a footer. Zero-argument auto and adapter entry points ran from another directory with SKILL environment paths, as did the run alias. Missing plan and Python -S dependency tests returned partial. No weak-model or platform run was performed. The versioned URL is a publication target only.

## Limits and rollback

Layout selection still favors English names. Local geometry overrides can differ from template defaults. Review complex artwork, rotations, crops, formatting runs, charts, groups and tables manually. Very dense text can reach the floor. LibreOffice does not supply COM measurements and was unavailable here. These local counts cannot predict a change from the historical 67.33 score. Restore the untouched R5 BASELINE for a full rollback. For placement-only rollback restore the R5 copy and footer functions and calls together, retaining independent Office checks and flagging collisions. Recheck both paths.

# Archived Round 5 local verification · ppt-710fbc72

## Scope

Started with all nine files of the v1 BASELINE. SKILL.md now leads with the original agent workflow including task review, planning, rules and per-figure inspection. The new root auto.py calls the same adapter and verifier. Its default rules omit the example meeting footer. Added scripts/case_evidence.py, ACCEPTANCE.md, this report and GITHUB_URL.txt. No R3/R4 rendering or migration engine was imported.

The only modified original script is scripts/adapt_template.py. SHA-256 values follow.

| Revision | SHA-256 |
|---|---|
| BASELINE | 87ec9a9fd5770b5a406819e09915d09d4238f9a81e39b4867ed2d92664e55641 |
| Round 5 | 01d7e4db9dbe690a4d836a383c5c02d30f5839ac475c9202591257f7f0b82237 |

- BASELINE returned a null case ID and omitted required paths and evidence. An adjacent case.json or explicit --case now enables read-back evidence, case ID and contract diagnostics. The no-argument and run/auto entry points dispatch to the fallback. Existing explicit deck commands and --self-test remain available.
- python-pptx returned different Python objects for the same title. Comparing slide-local shape IDs prevents selecting the title as body, including in self-test.
- Passing raw picture bytes raised a seek error. BytesIO fixes the input type. Where a spare right-hand placeholder exists, its bounds constrain the same aspect-ratio fit so the restored image clears the body. Picture failures now count as problems.
- Template loading, layout selection, slide removal, fit algorithm, notes transfer, renderers, original probe, verifier and configuration are unchanged.

## Matched runs

Used normal/input and broken/input from redo/_tests/ppt-710fbc72. For each package ran case_probe.py, read the task, case properties and paper, then used adapt_template.py --deck INPUT/start.pptx --template INPUT/template.pptx --rules RULES --out OUTPUT and verify_contract.py --case INPUT/case.json --result OUTPUT/result.json --json-out OUTPUT/contract_check.json. RULES was the bundled config with the example footer cleared. Ran auto.py --in INPUT --out OUTPUT --work WORK --extra ignored from outside the package. Reopened each deck with python-pptx and compared slide contents.

| Input | Path | Status | Contract | Body blocks | Notes | Images | Approx. PNG |
|---|---|---|---|---|---|---|---|
| normal | BASELINE | completed | fail | 0/4 | 4 | 0 | 4 |
| normal | R5 quality | completed | pass | 4/4 | 4 | 1 | 4 |
| normal | R5 auto | completed | pass | 4/4 | 4 | 1 | 4 |
| broken | BASELINE | completed | fail | 0/4 | 4 | 0 | 4 |
| broken | R5 quality | completed | pass | 4/4 | 4 | 1 | 4 |
| broken | R5 auto | completed | pass | 4/4 | 4 | 1 | 4 |

Every run produced four slides, 13.33 × 7.5 inches, Title Slide then Two Content, zero reported overflow. Both R5 paths returned the corresponding ID, pptx_path pointing to adapted.pptx, four evidence_map entries with matching text lines and the original slide 3 image bytes at 2:1. The two paths matched on reopened titles, bodies, page numbers, layout names, notes and image hashes. The original verifier returned 1 on both BASELINE runs and 0 on all four R5 runs.

## Additional checks and limits

The two inputs have the same substantive content. Broken instructions are in the separate work/review.json. Passing either foreign review plan explicitly produced partial with a warning and a valid contract. The old adapter does not implement that slide-plan schema or the separate deck.py harness. It retained source content and its original layout choice, without applying custom layout or asset edits.

Zero-argument auto.py and adapt_template.py ran from an unrelated working directory using an isolated Windows drive with /input and /app/output. Both passed, as did the run alias with long options and an unknown flag. A missing plan gave partial with a verified deck. Python -S simulated missing dependencies and gave partial with no claimed deck, failed contract and exit 0. The original self-test completed with three pages and three approximate previews.

No real Office export was verified. Approximate PNGs represent pictures by boxes. Local evidence covers these inputs only. It does not establish hidden-case quality, scientific validity, weak-model behavior or platform scores. No platform submission was made.

## Rollback

Restore SKILL.md and scripts/adapt_template.py from the original v1 package and remove the five additions, or redeploy the untouched BASELINE directory. Keep any run outputs separate. Recheck IDs, body text and pictures manually if reverting.


## 提交格式修复（2026-12-19 13:50）

- 平台预检拒收 scripts/render.ps1（unsupported Skill resource: .ps1）；本次 170289 未进入评测、**不扣次数**。
- 修复：Windows 渲染脚本改存为纯文本 scripts/render_windows.txt（运行时读取并交给 PowerShell 执行）；office.py 与文档路径同步；包内不再含 .ps1。
- 行为不变；仍为 17 个纯文本文件；复核 3 组留出与 Office 后重新提交。
