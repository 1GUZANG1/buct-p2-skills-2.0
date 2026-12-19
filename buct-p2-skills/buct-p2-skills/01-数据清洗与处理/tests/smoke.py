"""Synthetic fallback and readback tests. Uses only temporary files."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def test():
    with tempfile.TemporaryDirectory(prefix="clean test ") as tmp:
        work = Path(tmp)
        src, dest = work / "input", work / "output"
        src.mkdir()
        (src / "case.json").write_text(json.dumps({
            "case_id": "smoke", "output_contract": {"required": ["summary"]}
        }), encoding="utf-8")
        (src / "data.csv").write_text("sample_id,value\nA,1\nB,ND\nC,-999\n", encoding="utf-8")
        plan = work / "plan.json"
        plan.write_text('{"key_columns":["sample_id"]}', encoding="utf-8")

        def execute(*options):
            subprocess.run([sys.executable, "-B", str(ROOT / "auto.py"), "--in", str(src),
                            "--out", str(dest), "--unknown", "value", *options],
                           cwd=work, check=True)
            return json.loads((dest / "result.json").read_text(encoding="utf-8"))

        result = execute("run", "--plan", str(plan))
        assert result["case_id"] == "smoke" and result["status"] == "completed"
        assert result["verification"]["readback"]["rows"] == {"data": 3}
        with (dest / "cleaned_data.csv").open("a", encoding="utf-8") as f:
            f.write("D,5\n")
        check = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/review.py"),
                                "--input", str(src), "--output", str(dest)],
                               cwd=work, capture_output=True)
        assert check.returncode == 1 and json.loads(check.stdout)["errors"]
        plan.write_text("{", encoding="utf-8")
        bad = execute("auto", "--plan", str(plan))
        assert bad["status"] == "partial" and "Plan skipped" in bad["uncertainty"]
        (src / "unreadable.xlsx").write_bytes(b"invalid")
        skipped = execute()
        assert skipped["status"] == "partial" and "Workbook skipped" in skipped["uncertainty"]


if __name__ == "__main__":
    test()
    print("Smoke checks passed")
