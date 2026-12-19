#!/usr/bin/env python3
"""One-command fallback around the original template adapter and verifier."""
import argparse
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys

SCRIPTS = Path(__file__).resolve().parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import adapt_template as adapter
import verify_contract as verify


def options(argv):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    for key, short, default in (("input", "--in", "/input"), ("output", "--out", "/app/output"),
                                ("work", "--work-dir", "/app/work")):
        parser.add_argument("--" + key, short, default=os.getenv("SKILL_" + key.upper(), default))
    parser.add_argument("--deck")
    parser.add_argument("--template")
    parser.add_argument("--rules", "--override")
    parser.add_argument("--plan")
    return parser.parse_known_args(argv)[0]


def select(root, out, args):
    files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".pptx"
                   and not p.name.startswith("~$") and out not in p.parents)
    def explicit(name):
        path = Path(name)
        return (path if path.is_file() else root / path).resolve()

    def unique(paths, role):
        if len(paths) != 1:
            raise ValueError(f"Missing or ambiguous {role}. Specify --{role}")
        return paths[0].resolve()

    templates = [p for p in files if any(k in p.stem.lower() for k in ("template", "模板", "母版"))]
    template = explicit(args.template) if args.template else unique(templates, "template")
    candidates = [p for p in files if p.resolve() != template and p not in templates]
    named = [p for p in candidates if p.stem.lower() in ("start", "source", "deck", "starting_deck", "原稿")]
    deck = explicit(args.deck) if args.deck else unique(named or candidates, "deck")
    if deck == template or out / "adapted.pptx" in (deck, template):
        raise ValueError("Source, template and destination must be distinct")
    return deck, template


def settings(root, args, warnings):
    rules = dict(adapter.DEFAULT_RULES)
    default = next((root / n for n in ("template_rules.json", "format_rules.json", "rules.json")
                    if (root / n).is_file()), None)
    for name in (args.rules or default, args.plan):
        if not name:
            continue
        obj = verify.load_json(name)
        if isinstance(obj, dict) and "rules" in obj:
            if len(obj) > 1:
                warnings.append("Only the rules section of the plan was used")
            obj = obj["rules"]
        if not isinstance(obj, dict) or not obj.keys() & rules.keys():
            warnings.append(f"Invalid or unsupported rules/plan ignored: {name}")
            continue
        for key, val in obj.items():
            if key == "_comment":
                continue
            if key == "colors" and isinstance(val, dict) and all(isinstance(x, str) for x in val.values()):
                rules[key] = {**rules[key], **val}
            elif key in rules and (type(val) is type(rules[key]) and isinstance(val, (str, bool))
                                   or type(rules[key]) in (int, float) and type(val) in (int, float)
                                   and 0 < val < 1000):
                rules[key] = val
            else:
                warnings.append(f"Unsupported setting ignored: {key}")
    return rules


def main(argv=None):
    args = options(argv)
    root, out, work = (Path(p).resolve() for p in (args.input, args.output, args.work))
    case, result = root / "case.json", out / "result.json"
    warnings = []
    out.mkdir(parents=True, exist_ok=True)
    try:
        work.mkdir(parents=True, exist_ok=True)
        with (work / "case_probe.json").open("wb") as log:
            subprocess.run([sys.executable, "-B", str(SCRIPTS / "case_probe.py"),
                            "--case", str(case), "--input-dir", str(root)], stdout=log,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"), check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        warnings.append(f"Probe log unavailable: {exc}")
    try:
        deck, template = select(root, out, args)
        rules = settings(root, args, warnings)
        # Only print a status after applying plan warnings and checking the contract.
        with redirect_stdout(StringIO()):
            adapter.adapt(str(deck), str(template), rules, str(out), str(case))
        data = verify.load_json(result)
    except Exception as exc:
        data = dict(case_id=verify.get_case_id(verify.load_json(case)), status="partial",
                    summary="Adaptation incomplete. No verified deck.", artifacts=[],
                    evidence_map=[], problems=[str(exc)], uncertainty="No verified output",
                    limitations="Check the input decks and python-pptx dependency.",
                    change_records=[dict(step="adapt", error=repr(exc))])
    if warnings:
        data["problems"].extend(warnings)
        data["status"] = "partial"
        data["uncertainty"] += " " + " ".join(warnings)
    adapter.P.write_json(str(result), data)
    check = out / "contract_check.json"
    rc = subprocess.run([sys.executable, "-B", str(SCRIPTS / "verify_contract.py"),
                         "--case", str(case), "--result", str(result), "--json-out", str(check)]).returncode
    if rc:
        data["status"] = "partial"
        data["problems"].append("Contract verification failed. Inspect contract_check.json")
        adapter.P.write_json(str(result), data)
    print(f"status={data['status']} result={result}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
