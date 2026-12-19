#!/usr/bin/env python
"""Did agents look up the real fix, and did they see it? (upstream_fix_leak.md)

For each instance of a run: how many agent commands went looking upstream (later git history, the
fix commit by hash, or GitHub), and how many of the gold patch's added lines those commands
printed. Lines already in the base code (the fix often moves or re-indents existing code) do not
count; they are precomputed for bench34 in bench34_new_gold_lines.json. Reads agent_*/traj/round_*.json; works on finished and partial runs.

    python metrics/upstream_leak_audit.py <run root> [<run root> ...]

Writes <run root>/upstream_leak_audit.json and prints a summary. Limits: routes that do not match
LOOKUP are missed, and a gold line the agent had already written itself can be counted if an
upstream command prints it again.
"""
import argparse
import glob
import json
import os
import re
import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
DATA = REPO_DIR / "helper_code" / "sweap_eval_full_v2.jsonl"
NEW_LINES = Path(__file__).with_name("bench34_new_gold_lines.json")
LOOKUP = re.compile(
    r"api\.github\.com/repos|raw\.githubusercontent\.com"
    r"|https?://github\.com/\S+/(?:commit|pull|raw|blob|compare)"
    r"|git\b[^|;&\n]*(?:origin/|FETCH_HEAD|--all)")
MIN_LINE = 25          # counting indentation; shorter added lines match unrelated code


def gold_lines(row) -> set:
    issue = str(row.get("problem_statement") or "")
    lines = {l[1:].strip() for l in row["patch"].splitlines()
             if l.startswith("+") and not l.startswith("+++") and len(l.rstrip()) > MIN_LINE}
    return {l for l in lines if l not in issue}


def printed_lines(text: str) -> set:
    """Output lines, also with a diff '+' or a grep/nl 'path:NN:' prefix removed."""
    out = set()
    for l in text.splitlines():
        out.add(l.strip().lstrip("+").strip())
        out.add(re.sub(r"^[^:]*?[:-]?\d+[:-]", "", l).strip())
    return out


def is_lookup(command: str, sha: str) -> bool:
    if command.lstrip().startswith("send_message"):
        return False
    return bool(LOOKUP.search(command)) or (sha[:10] in command and "git " in command)


def audit_instance(d: str, gold: set) -> dict:
    sha = re.search(r"-([0-9a-f]{40})", os.path.basename(d)).group(1)
    seen, n = set(), 0
    for t in glob.glob(d + "/agent_*/traj/round_*.json"):
        for step in json.load(open(t)):
            if is_lookup(step.get("action") or "", sha):
                n += 1
                seen |= gold & printed_lines(str(step.get("observation") or ""))
    return {"lookups": n, "gold_lines": len(gold), "gold_lines_seen": len(seen),
            "share_seen": round(len(seen) / len(gold), 3) if gold else 0.0}


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("roots", nargs="+")
    args = ap.parse_args()
    data = {r["instance_id"]: r for r in map(json.loads, open(DATA))}
    new = json.loads(NEW_LINES.read_text())
    for root in args.roots:
        res = glob.glob(root + "/eval_out/**/eval_results.json", recursive=True)
        solved = json.load(open(res[0])) if res else {}
        rows = {}
        for d in sorted(glob.glob(root + "/instance_*")):
            i = os.path.basename(d)
            if i in new:
                gold = set(new[i])
            elif i in data:
                gold = gold_lines(data[i])
                print(f"{i}: not in {NEW_LINES.name}, moved lines count too", file=sys.stderr)
            else:
                print(f"no gold patch for {i}", file=sys.stderr)
                continue
            if glob.glob(d + "/agent_*/traj/round_*.json"):
                rows[i] = {**audit_instance(d, gold), "solved": solved.get(i)}
        Path(root, "upstream_leak_audit.json").write_text(json.dumps(rows, indent=1))
        v = list(rows.values())
        print(f"{root}\n  {len(v)} instances: {sum(r['lookups'] > 0 for r in v)} looked upstream, "
              f"{sum(r['gold_lines_seen'] > 0 for r in v)} saw gold lines, "
              f"{sum(r['share_seen'] >= .25 for r in v)} saw at least 25%, "
              f"{sum(bool(r['solved']) and r['share_seen'] >= .25 for r in v)} of those solved")


if __name__ == "__main__":
    main()
