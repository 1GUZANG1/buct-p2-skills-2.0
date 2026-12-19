"""Run synthetic fixtures. Keep expected answers outside the input tree."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
for fixture in sorted((root / "tests/fixtures").iterdir()):
    expected = json.loads((fixture / "expected.json").read_bytes())
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "input"
        dst = Path(tmp) / "out"
        shutil.copytree(fixture, src, ignore=shutil.ignore_patterns("expected.json"))
        subprocess.run([sys.executable, "-B", root / "auto.py", "--in", src, "--out", dst],
                       cwd=tmp, check=True)
        result = json.loads((dst / "result.json").read_bytes())
        check = json.loads((dst / "contract_check.json").read_bytes())
        assert check["required_fields_missing"] == expected.get("unresolved", [])
        assert check["ok"] == ("unresolved" not in expected), check
        assert result["status"] == expected["status"], result["uncertainty"]
        assert not result["verification"]["readback"]["errors"]
        with (dst / "cleaned_data.csv").open(encoding="utf-8-sig", newline="") as f:
            assert [r[expected["field"]] for r in csv.DictReader(f)] == expected["values"]
        for key, value in expected["totals"].items():
            assert result["quality_report"]["totals"][key] == value
        for key, value in expected["contract"].items():
            assert result[key] == value
        if fixture.name == "job":
            assert result["Report"] == {"Total": 3, "Summary": result["summary"]}
        print(fixture.name, "passed")
