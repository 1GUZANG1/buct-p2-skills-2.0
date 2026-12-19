# Round 8 local acceptance

Python 3.12.14 on Windows. Both the legacy command sequence and auto passed
3/3 lead cases and 2/2 regression cases. The checks used the same five input
directories for v1 and R8. Expectations came from the tasks, rules and raw rows.
Pass requires the expected rows, values, contract and honest status.

| Input | Original v1 result | R8 result on both paths |
|---|---|---|
| unit_bounds | 1200 mg stayed raw, 6 and -0.01 g stayed populated, output_fields null passed verification | completed, count 11. 1.200 g and 0.0012 g converted, 0 and 5 retained, two outside, one censored and two missing left blank |
| keys_dupes | 9 to 5, lost B1/S2 value 3, count and conflicts null | partial, 9 to 6, three repeats removed. B1/S2 retains 2 and 3 g, both quarantined, conflicts 2 |
| workorder_contract | Count and Summary absent, verifier exit 1 | completed, integer Count 6, string Summary agrees with CSV and report. One out of range |
| aggregate | seven data rows plus a dictionary row, raw units and null output_fields | completed, eight observations to seven, folded equivalent removed, count 7 excludes dictionary, 6 g and censored value blank |
| faults | dropped A=2, left B=9 without usable units | partial, all three retained. Both A observations flagged, B blank with original unknown unit preserved. Missing dictionary disclosed |

Zero regressions against the legacy tasks. Changed row counts reflect recovered conflicts
and exclusion of reference data. Partial indicates open scientific decisions.
All five R8 contract checks passed on both paths. No platform or model score measured.

## Implementation and rollback

Kept the v1 CLI, probe, discovery, readers, inference and CSV writer. clean_tables.py
dispatches declared measurements to measurements.py and assembles reports.
orders.py reads local workorders and maps case-insensitive bindings to exact contract
paths. verify_contract.py and review.py check typed leaves, CSV contents, ledgers,
quarantine and counts. auto.py accepts optional plans and records readback.
Restore OLD_BEST_V1 as a whole for the original CLI or BASELINE for the R5 wrapper.
Keep prior packages and output directories separate.

## Reproduction

Use each supplied input as I and a fresh directory as O. Run the first three commands
from each package. Run the fourth from R8 with a separate fresh destination.

```
python3 -B scripts/case_probe.py --case I/case.json --input-dir I
python3 -B scripts/clean_tables.py --case I/case.json --out O
python3 -B scripts/verify_contract.py --case I/case.json --result O/result.json --json-out O/check.json
python3 -B auto.py auto --input I --output OTHER --work WORK
```

Local checks passed for --self-test (7 to 6) and its contract, tests/smoke.py,
tests/round8.py and tests/examples.py. These include open bounds, case folding,
key-only pairs, bad plans, conflicting bindings, unknown units and deliberate
CSV and numeric type mutations. Bare auto.py passed from an unrelated directory
on an isolated drive with /input and /app/output using the workorder fixture.

## Limits

Use one declared value column per plan, multiplicative decimal conversions and
distinct table names. Verify unit case where scientific prefixes differ by case.
Rules must supply factors. Dictionary text alone cannot define conversions.
Legacy inference retains its original heuristics, including key-based first wins.
Use explicit measurement rules for conflict-sensitive tables. Nested properties
and typed leaves cover a subset of JSON Schema. Workbook support needs openpyxl.
The GitHub URL is configured locally. No upload, push or submission was performed.
