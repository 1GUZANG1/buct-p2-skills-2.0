"""Fallback entry point. Read the result status separately from the exit code."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--input", "--in", default=os.getenv("ACADPPT_INPUT") or "/input")
    parser.add_argument("--output", "--out", default=os.getenv("ACADPPT_OUTPUT") or "/app/output")
    parser.add_argument("--work", default=os.getenv("ACADPPT_WORK") or "/app/work")
    parser.add_argument("--no-render", action="store_true")
    for key in ("plan", "edits", "mode"):
        parser.add_argument("--" + key, default="")
    args, unknown = parser.parse_known_args()
    if unknown and unknown[0] in ("run", "auto"):
        unknown = unknown[1:]
    if unknown:
        print("Ignoring unrecognized fallback arguments", file=sys.stderr)
    result_path = Path(args.output) / "result.json"
    try:
        import acadppt
        if args.mode not in ("", "generate", "edit", "mixed"):
            raise ValueError("Unsupported mode")
        if args.plan:
            plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
            edits = plan.get("edits") if isinstance(plan, dict) else plan
            if not isinstance(edits, list) or any(
                    not isinstance(e, dict) or not e.get("op") for e in edits):
                raise ValueError("Expected a built edit plan with an edits array")
        result = acadppt.run_auto(args)
    except Exception as exc:
        # A missing dependency or invalid override must never reuse an older result.
        case_id = ""
        try:
            case = json.loads((Path(args.input) / "case.json").read_text(encoding="utf-8-sig"))
            case_id = next((case[k] for k in ("case_id", "caseId", "caseID", "id",
                                              "task_id", "taskId") if k in case), "")
        except (OSError, ValueError, TypeError):
            pass
        result = dict(case_id=case_id, status="failed", reviewed=False, presentation=None,
                      error=str(exc), uncertainty=[str(exc)], limitations=[str(exc)],
                      sources=[], change_records=[], verification={"passed": False})
        result_path.parent.mkdir(parents=True, exist_ok=True)
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    result = json.loads(result_path.read_text(encoding="utf-8"))
    checked = False
    if result.get("presentation"):
        try:
            report = acadppt.verify.verify_files(result_path, args.output, work_dir=args.work)
            checked = report["passed"]
            acadppt.core.write_json(Path(args.work) / "fallback_check.json", report)
        except Exception as exc:
            print("Read-back error: %s" % exc, file=sys.stderr)
        if not checked:
            print("Check failed. Inspect the output before delivery.", file=sys.stderr)
    print(json.dumps(dict(status=result["status"], result=str(result_path), checked=checked,
                          slides=result.get("slide_count"), presentation=result.get("presentation"))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
