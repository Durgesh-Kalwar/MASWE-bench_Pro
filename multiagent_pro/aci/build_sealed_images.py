#!/usr/bin/env python
"""Build solver images whose git history ends at the instance's base commit.

The Pro images ship a full clone of the upstream repo, so the commit that fixes the issue is one
`git log --all` away (upstream_fix_leak.md). This derives a local image from each one in which
/app's repository, and every submodule's, holds only HEAD and its ancestors: no other refs, no
reflog, and no unreferenced objects that a known hash could still read.

`gen_solver_config.py --seal-upstream` points the solvers at these images and cuts the network.
Grading keeps the original images.

    python build_sealed_images.py --output ../multiagent_pro_bench34_noreq
    python build_sealed_images.py --output <root> --instances <id> ... --force

The history is stripped in place, so config, hooks, index and submodule wiring survive. The build
fails unless `git status` is the same before and after. Every derived image carries the version
of the script that made it; a stale one is rebuilt, and refused at config time.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
SEALED_REPO = "maswe-pro-sealed"
LABEL = "maswe.upstream_seal"
MIN_FREE_GB = 12

STRIP_SCRIPT = r'''
set -euo pipefail
export GIT_OPTIONAL_LOCKS=0

strip_repo() {   # $1 = git dir, then extra commits to keep
  local g="$1"; shift
  local head keep=() c s
  head=$(git --git-dir="$g" rev-parse HEAD)
  for c in "$@"; do git --git-dir="$g" cat-file -e "$c^{commit}" 2>/dev/null && keep+=("$c"); done
  rm -rf /tmp/seal_pack; mkdir -p /tmp/seal_pack/pack /tmp/seal_pack/info
  # --indexed-objects: staged content not yet in any commit must survive too.
  git --git-dir="$g" rev-list --objects --indexed-objects "$head" ${keep[@]+"${keep[@]}"} \
    | cut -d' ' -f1 | git --git-dir="$g" pack-objects -q --delta-base-offset /tmp/seal_pack/pack/pack >/dev/null
  rm -rf "$g/objects" "$g/refs" "$g/logs" "$g/packed-refs" "$g/ORIG_HEAD" "$g/FETCH_HEAD" \
         "$g/MERGE_HEAD" "$g/CHERRY_PICK_HEAD" "$g/shallow" "$g/worktrees" "$g/info/refs"
  mv /tmp/seal_pack "$g/objects"; mkdir -p "$g/refs/heads" "$g/refs/tags"
  echo "$head" > "$g/HEAD"
  for s in $(git config -f "$g/config" --name-only --get-regexp '^(remote|branch)\.' 2>/dev/null \
             | sed 's/\.[^.]*$//' | sort -u); do
    git config -f "$g/config" --remove-section "$s" || true
  done
}

cd /app
git status --porcelain | sort > /tmp/seal_before
links=$(git ls-tree -r HEAD | awk '$2=="commit"{print $3}')
if [ -d .git/modules ]; then
  while read -r h; do strip_repo "$(dirname "$h")" $links; done \
    < <(find .git/modules -name HEAD -not -path '*/logs/*' -not -path '*/refs/*')
fi
strip_repo .git
git status --porcelain | sort > /tmp/seal_after
cmp /tmp/seal_before /tmp/seal_after || { echo "git status changed"; diff /tmp/seal_before /tmp/seal_after; exit 1; }
git fsck --connectivity-only >/tmp/seal_fsck 2>&1 || { cat /tmp/seal_fsck; exit 1; }
rm -f /tmp/seal_before /tmp/seal_after /tmp/seal_fsck
'''

# Run inside a container. Prints key=value lines; `judge` decides.
CHECK_SCRIPT = r'''
cd /app
echo "fix=$(git cat-file -t __FIX__ 2>/dev/null || echo absent)"
echo "head=$(git rev-parse HEAD)"
echo "refs=$(git for-each-ref | wc -l)"
echo "remotes=$(git remote | wc -l)"
echo "later_commits=$(git rev-list --count --all --not HEAD)"
echo "stray_commits=$(( $(git cat-file --batch-check='%(objecttype)' --batch-all-objects | grep -c '^commit$') - $(git rev-list --count HEAD) ))"
echo "network=$(timeout 4 bash -c '</dev/tcp/1.1.1.1/443' 2>/dev/null && echo reachable || echo blocked)"
'''


def strip_version() -> str:
    return hashlib.sha256(STRIP_SCRIPT.encode()).hexdigest()[:12]


def fix_commit(instance_id: str) -> str:
    """The upstream commit that resolves the instance; Pro embeds it in the id."""
    m = re.search(r"-([0-9a-f]{40})(?:-|$)", instance_id)
    if not m:
        raise ValueError(f"no commit hash in instance id {instance_id}")
    return m.group(1)


def sealed_image(image: str) -> str:
    return f"{SEALED_REPO}:{image.rsplit(':', 1)[1]}"


def image_label(ref: str) -> str | None:
    """The seal version a local image was built with; None if absent or not one of ours."""
    p = subprocess.run(["docker", "image", "inspect", ref, "--format",
                        '{{index .Config.Labels "%s"}}' % LABEL], capture_output=True, text=True)
    return p.stdout.strip() or None if p.returncode == 0 else None


def require_sealed(image: str) -> str:
    """The sealed counterpart of `image`, or exit. Never falls back to the original."""
    ref = sealed_image(image)
    got = image_label(ref)
    if got != strip_version():
        raise SystemExit(f"--seal-upstream: {ref} is "
                         + ("missing" if got is None else f"stale ({got})")
                         + ". Build it with aci/build_sealed_images.py first.")
    return ref


def check_command(instance_id: str) -> str:
    return CHECK_SCRIPT.replace("__FIX__", fix_commit(instance_id))


def judge(output: str, base_commit: str) -> dict:
    """Parse CHECK_SCRIPT output into {values..., problems: [...]}; no problems means sealed."""
    got = dict(l.split("=", 1) for l in output.splitlines() if "=" in l)
    want = {"fix": "absent", "head": base_commit, "refs": "0", "remotes": "0",
            "later_commits": "0", "stray_commits": "0", "network": "blocked"}
    got["problems"] = [f"{k}: expected {v}, got {got.get(k, 'nothing')}"
                       for k, v in want.items() if got.get(k) != v]
    return got


def check_image(ref: str, instance_id: str, base_commit: str) -> dict:
    p = subprocess.run(["docker", "run", "--rm", "--network", "none", "--entrypoint", "bash", ref,
                        "-c", check_command(instance_id)],
                       capture_output=True, text=True, timeout=300)
    return judge(p.stdout, base_commit)


def build(image: str) -> str:
    ref = sealed_image(image)
    blob = base64.b64encode(STRIP_SCRIPT.encode()).decode()
    dockerfile = (f"FROM {image}\nUSER root\n"
                  f"RUN [\"bash\", \"-c\", \"echo {blob} | base64 -d | bash\"]\n"
                  f"LABEL {LABEL}={strip_version()}\n")
    p = subprocess.run(["docker", "build", "--network", "none", "-t", ref, "-"],
                       input=dockerfile, capture_output=True, text=True, timeout=1800)
    if p.returncode:
        raise RuntimeError(f"build failed for {image}:\n{p.stdout[-1500:]}\n{p.stderr[-3000:]}")
    return ref


def docker_free_gb() -> float:
    root = subprocess.run(["docker", "info", "--format", "{{.DockerRootDir}}"],
                          capture_output=True, text=True).stdout.strip()
    try:
        return shutil.disk_usage(root).free / 1e9
    except OSError:                       # the docker root is often not readable by users
        return shutil.disk_usage("/").free / 1e9


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--output", required=True, help="Root containing <id>/spec.json")
    ap.add_argument("--instances", nargs="*", help="Restrict to these instance ids")
    ap.add_argument("--dockerhub_username", default="jefzda")
    ap.add_argument("--force", action="store_true", help="Rebuild images that are up to date")
    args = ap.parse_args()
    sys.path.insert(0, str(REPO_DIR / "helper_code"))
    from image_uri import get_dockerhub_image_uri

    root = Path(args.output)
    dirs = ([root / i for i in args.instances] if args.instances
            else sorted(p for p in root.iterdir() if (p / "spec.json").exists()))
    bad = 0
    for d in dirs:
        spec = json.loads((d / "spec.json").read_text())
        iid = spec["instance_id"]
        image = get_dockerhub_image_uri(iid, args.dockerhub_username, spec["repo"])
        ref = sealed_image(image)
        state = "up to date"
        try:
            if args.force or image_label(ref) != strip_version():
                free = docker_free_gb()
                if free < MIN_FREE_GB:
                    raise SystemExit(f"only {free:.0f} GB free on the docker disk; stopping")
                build(image)
                state = "built"
            problems = check_image(ref, iid, spec["base_commit"])["problems"]
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            state, problems = "FAILED", [str(e)]
        bad += bool(problems)
        print(f"{'OK  ' if not problems else 'FAIL'} {state:<10} {iid[9:60]}"
              + "".join(f"\n       {p}" for p in problems), flush=True)
    print(f"{len(dirs) - bad} of {len(dirs)} sealed and checked; {docker_free_gb():.0f} GB free")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
