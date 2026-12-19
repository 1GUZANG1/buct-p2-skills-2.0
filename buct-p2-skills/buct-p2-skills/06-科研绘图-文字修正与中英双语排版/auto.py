#!/usr/bin/env python3
"""Canary auto wrapper: probe -> run -> check for scientific-label-proof (f263).

Keeps the old 100-point labels.py core unchanged. Accepts the common
--input/--in and --output/--out aliases used by other rounds.
"""
from __future__ import annotations
import argparse, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", "--in", dest="inp", default="/input")
    ap.add_argument("--output", "--out", dest="out", default="/app/output")
    ap.add_argument("--plan", default=None)
    args, _ = ap.parse_known_args(argv)
    inp = Path(args.inp).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    cmds = []
    for sub in ("probe", "run", "check"):
        cmd = [sys.executable, "-B", str(ROOT / "scripts" / "labels.py"), sub, "--input", str(inp), "--out", str(out)]
        cmds.append(cmd)
    for cmd in cmds:
        r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        if r.returncode != 0:
            print(f"auto: {cmd[3]} failed rc={r.returncode}", flush=True)
            return r.returncode
    print("auto: probe/run/check completed", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
