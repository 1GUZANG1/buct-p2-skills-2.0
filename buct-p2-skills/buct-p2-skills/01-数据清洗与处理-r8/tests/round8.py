"""Synthetic test of open endpoints, aliases, duplicate equivalence and readback."""
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / "input"
    src.mkdir()
    out = src.parent / "output"
    case = dict(case_id="nested", workorder="spec.json", output_contract={
        "properties": {"Stats": {"properties": {"N": {"type": "integer"}}}}})
    rules = dict(key=["ID"], fold_key=True, value_column="X", metrics={"mass": {
        "unit_column": "U", "unit": "g", "units": {"mg": "0.001"},
        "min": 0, "max": 5, "min_inclusive": False, "max_inclusive": False}})
    (src / "case.json").write_text(json.dumps(case))
    (src / "spec.json").write_text(json.dumps(dict(cleaning_rules=rules, bindings={"stats.n": "output_rows"})))
    (src / "table.csv").write_text("id,x,u\nA,1000,MG\na,1,g\nB,5000,mg\nC,0,G\nD,1,?\n")
    cmd = [sys.executable, "-B"]
    subprocess.run(cmd + [root / "auto.py", "run", "--in", src, "--out", out], check=True, cwd=tmp)
    result = out / "result.json"
    data = json.loads(result.read_text(encoding="utf8"))
    assert data["Stats"] == {"N": 4} and data["status"] == "partial"
    assert json.loads((out / "contract_check.json").read_text())["ok"]
    table = out / "cleaned_table.csv"
    with table.open(newline="") as stream:
        assert [r["x"] for r in csv.DictReader(stream)] == ["1.000", "", "", ""]
    assert data["quality_report"]["totals"]["out_of_range_cells"] == 2

    def rejected():
        check = subprocess.run(cmd + [root / "scripts/verify_contract.py", "--case", src / "case.json",
                                      "--result", result, "--json-out", out / "check.json"], capture_output=True)
        assert check.returncode == 1, check.stdout

    saved = table.read_bytes()
    table.write_bytes(saved.replace(b"1.000", b"1.001"))
    rejected()
    table.write_bytes(saved)
    data["Stats"]["N"] = "4"
    result.write_text(json.dumps(data))
    rejected()
    print("Nested contract, open bounds and mutation checks passed")
