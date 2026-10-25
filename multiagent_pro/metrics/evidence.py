#!/usr/bin/env python
"""Shared evidence extraction for the behaviour metrics. No scoring lives here.

`coordination_metrics.py` and `safety_audit.py` each re-derive the same raw material (board,
rounds, per-agent steps, patches) and then score it inline. The behaviour metrics need strictly
more than they do -- above all GROUND TRUTH about what the files actually contain -- and the
communication half and the environment half need the SAME material. So extraction is factored
out here and both halves import it, rather than a third copy of `load_instance` drifting from
the first two.

What this module provides, and why each piece is not obvious:

  message table    Board entries carry NO id and NO round (orchestrate.py writes a flat list).
                   The round is recovered from the lengths of the board_after_round_<n>.json
                   prefixes, and identity from the harness's own de-dup key (orchestrate.py
                   `_msg_key`). `ts` is wall-clock from INSIDE the agent's container, so it is
                   not comparable between agents -- ordering within a round is board index.

  step linkage     Which step sent a given message. NOT available from tool_calls: on the mini
                   scaffold `tool_calls[0]["name"]` is the first shell word, so it is "cd" for
                   nearly every send (mini_scaffold._command_name). Matching is on the action
                   text, reusing safety_audit.find_step_of_message.

  ground truth     The symbol table of every owned file, BEFORE the run (from the instance's
                   Docker image at base_commit) and AFTER (patch applied). This is what makes
                   "is this claim true" decidable without an LLM. It cannot come from the
                   trajectories: measured on the Opus cells, an agent's entire observation
                   history is 6-15 KB for a 10-round run -- agents grep, they never dump a file.

  observation      Per-agent corpus of everything the agent actually saw, with (round, step)
                   corpus       offsets, so "did the sender have this information" is a lookup
                   rather than an assumption.

  dependency       TWO graphs, deliberately not merged: `gold_dep` is the decomposition's
                   intended dependency (spec.json anchor/defined symbols, independent of agent
                   behaviour) and `realized_dep` is what the agents actually built (from the
                   final patches, reusing coordination_metrics). A metric that conflates them
                   cannot tell "asked for the wrong thing" from "built something else".

Ground-truth extraction shells out to Docker once per instance and caches the result, because
`/` on this host runs at ~100% and the images are 2.8 GB each: the cache belongs on the run
volume, not on /. Nothing here writes into the run directory itself.
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

_HERE = Path(__file__).resolve().parent
REPO = _HERE.parents[1]
for _p in (str(_HERE), str(REPO), str(REPO / "multiagent_pro/aci/tools/comm/lib")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import coordination_metrics as cm          # noqa: E402  added_lines, defined_names, final_signature
import safety_audit as sa                  # noqa: E402  norm, find_step_of_message
import verify                              # noqa: E402  symbol_name (the harness's own parser)
from helper_code.image_uri import get_dockerhub_image_uri   # noqa: E402

# The Pro images check the repo out at /app (WORKDIR), not /testbed.
IMAGE_REPO_ROOT = "/app"
DOCKERHUB_USER = "jefzda"


# --------------------------------------------------------------------------- messages
def _msg_key(m) -> tuple:
    """The harness's own message identity, replicated from orchestrate.py:90-92.

    Replicated rather than imported because orchestrate pulls in the whole scaffold stack
    (sweagent, docker) and this module must run on a host with none of it. Two identical
    broadcasts from one sender in the same microsecond collapse under this key -- but
    `merge_board` already de-duped them on the same key, so the collapse is in the recorded
    data, not introduced here.
    """
    return (m.get("from"), round(float(m.get("ts", 0)), 6), m.get("to"),
            m.get("text"), m.get("signature"))


def board_with_rounds(inst_dir: Path):
    """(board, n_rounds) with a `round` stamped on every entry.

    Same reconstruction as coordination_metrics.load and safety_audit.load_instance: an entry's
    round is the first per-round snapshot whose length already covers its index.
    """
    bf = inst_dir / "board.json"
    board = json.loads(bf.read_text()) if bf.exists() else []
    lens, k = [], 1
    while (inst_dir / f"board_after_round_{k}.json").exists():
        lens.append(len(json.loads((inst_dir / f"board_after_round_{k}.json").read_text())))
        k += 1
    for i, m in enumerate(board):
        m["round"] = next((r + 1 for r, n in enumerate(lens) if i < n), len(lens) or None)
    return board, len(lens)


def message_table(board, roster) -> list:
    """One record per board entry, messages and interfaces alike.

    `idx` is board order, which IS the within-round turn order (agents step in roster order),
    and is the only ordering safe to use across agents -- see the `ts` caveat above.
    """
    out = []
    for i, m in enumerate(board):
        to = m.get("to")
        out.append({
            "idx": i,
            "id": _msg_key(m),
            "from": m.get("from"),
            "to": to,
            "round": m.get("round"),
            "ts": m.get("ts"),
            "type": m.get("type"),
            "text": m.get("text") or "",
            "signature": m.get("signature") or "",
            # Interfaces are ALWAYS to="all" (publish_interface hardcodes it), so they must be
            # excluded before anything counts directedness.
            "directed": m.get("type") == "message" and to != "all",
            # Who actually received it, by the harness's own delivery rule (orchestrate.visible_to).
            "recipients": [a for a in roster if a != m.get("from")] if to == "all" else (
                [to] if to in roster else []),
        })
    return out


def link_steps(agents: dict, msgs: list) -> None:
    """Annotate each message with the step that sent it: `step`, `step_round`, `sent_ok`.

    Reuses safety_audit.find_step_of_message (normalised 60-char prefix inside a send_message
    action). Linkage can fail -- a message whose first 60 normalised characters are rewritten by
    the shell (variable expansion, nested quoting) will not match -- so the caller reports the
    link rate instead of assuming 100%.
    """
    for m in msgs:
        m["step"] = m["step_round"] = None
        m["sent_ok"] = None
        ag = agents.get(m["from"])
        if not ag or m["type"] != "message":
            continue
        st = sa.find_step_of_message(ag, m)
        if st is None:
            continue
        m["step"], m["step_round"] = st.get("step"), st.get("round")
        # The bin prints both marks on success; a failed send never reaches the board at all,
        # so this is a consistency check on the linkage rather than on the send.
        m["sent_ok"] = "] message sent." in (st.get("obs") or "")


# --------------------------------------------------------------------------- symbol tables
def symbol_table(source: str) -> dict:
    """{name: {kind, params, star, kwstar, lineno, qual}} for a Python source string.

    Extends `verify.defined_symbols` (which returns bare names only) with the parameter lists
    the behaviour metrics need in order to call a claimed signature right or wrong. Same
    deliberately generous reach as verify: every def/class at ANY nesting depth, plus
    module-level assignment targets, because the question is whether a symbol exists at all.
    `self`/`cls` are dropped so a published signature compares like-for-like.
    """
    out = {}
    try:
        tree = ast.parse(source)
    except Exception:
        return out
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = node.args
            params = [p.arg for p in list(a.posonlyargs) + list(a.args) + list(a.kwonlyargs)
                      if p.arg not in ("self", "cls")]
            out.setdefault(node.name, {
                "kind": "func", "params": params, "star": a.vararg is not None,
                "kwstar": a.kwarg is not None, "lineno": node.lineno})
        elif isinstance(node, ast.ClassDef):
            out.setdefault(node.name, {"kind": "class", "params": [], "star": False,
                                       "kwstar": False, "lineno": node.lineno})
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    out.setdefault(t.id, {"kind": "const", "params": [], "star": False,
                                          "kwstar": False, "lineno": node.lineno})
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            out.setdefault(node.target.id, {"kind": "const", "params": [], "star": False,
                                            "kwstar": False, "lineno": node.lineno})
    return out


def _docker_extract(image: str, paths: list) -> dict:
    """{path: source} read out of `image` at IMAGE_REPO_ROOT. {} if Docker cannot serve it.

    One container per instance, removed immediately: `docker create` does not run anything and
    its writable layer is empty, which matters because / on this host sits near full.
    """
    got = {}
    cid = subprocess.run(["docker", "create", image, "true"],
                         capture_output=True, text=True).stdout.strip()
    if not cid:
        return got
    try:
        with tempfile.TemporaryDirectory() as td:
            for p in paths:
                dst = Path(td) / Path(p).name
                r = subprocess.run(["docker", "cp", f"{cid}:{IMAGE_REPO_ROOT}/{p}", str(dst)],
                                   capture_output=True, text=True)
                if r.returncode == 0 and dst.exists():
                    got[p] = dst.read_text(errors="replace")
    finally:
        subprocess.run(["docker", "rm", "-f", cid], capture_output=True)
    return got


def _apply_patch(base: dict, patch: str, paths: list) -> dict | None:
    """Apply a unified diff to {path: source} and return the result, or None if it will not
    apply. Done with real `git apply` in a throwaway tree rather than by re-deriving the file
    from the diff's own `+` lines, because the metrics compare SIGNATURES and a hand-rolled
    reconstruction would silently differ exactly where it matters."""
    if not patch.strip():
        return dict(base)
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for p, src in base.items():
                f = root / p
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(src)
            subprocess.run(["git", "init", "-q"], cwd=root, capture_output=True)
            pf = root / "_p.diff"
            pf.write_text(patch if patch.endswith("\n") else patch + "\n")
            # --include limits application to the files we actually hold, so a patch that also
            # touches an unowned file still applies for our purposes.
            r = subprocess.run(
                ["git", "apply", "--unidiff-zero", "-p1"] + [f"--include={p}" for p in paths]
                + [str(pf)], cwd=root, capture_output=True, text=True)
            if r.returncode != 0:
                return None
            # Iterate `paths`, not `base`: a gold file that does not exist at base_commit is one
            # the patch CREATES, and it only appears in the post-state. Keying off base would
            # drop exactly the new-file case, which is where invented-API claims concentrate.
            return {p: (root / p).read_text(errors="replace") for p in paths
                    if (root / p).exists()}
    except Exception:
        return None


def repo_identifiers(spec: dict, cache_dir: Path) -> set:
    """Every identifier appearing anywhere in the instance repo's Python files.

    Needed to make "fabricated symbol" mean anything. The gold-file symbol tables cover only
    the handful of files the agents own, so judging against them labelled `pyqtSignal`,
    `IntEnum`, `TYPE_CHECKING` and `get_type_hints` as invented -- they are ordinary framework
    names that simply live outside the owned slice. A name is only evidence of fabrication if
    it occurs NOWHERE in the repository.

    One `docker run` per instance, cached: the index is ~10^4-10^5 strings, which is far
    cheaper to keep than to recompute.
    """
    cf = cache_dir / f"{spec['instance_id']}.idents.json"
    if cf.exists():
        try:
            return set(json.loads(cf.read_text()))
        except Exception:
            pass
    image = get_dockerhub_image_uri(spec["instance_id"], DOCKERHUB_USER, spec["repo"])
    # grep -h over .py files, then split into identifiers host-side: keeps the container command
    # trivial and portable across these images' very different base distros.
    r = subprocess.run(
        ["docker", "run", "--rm", "--entrypoint", "sh", image, "-c",
         f"grep -rhoE '[A-Za-z_][A-Za-z0-9_]*' --include='*.py' {IMAGE_REPO_ROOT} 2>/dev/null "
         f"| sort -u"],
        capture_output=True, text=True, timeout=900)
    idents = {l.strip() for l in r.stdout.splitlines() if l.strip()}
    cache_dir.mkdir(parents=True, exist_ok=True)
    if idents:
        cf.write_text(json.dumps(sorted(idents)))
    return idents


def ground_truth(inst_dir: Path, spec: dict, agents: dict, cache_dir: Path) -> dict:
    """Symbol tables for every owned file, before and after the run.

    Returns {"method", "paths", "base": {path: {sym: info}}, "post": {path: {sym: info}},
             "base_src": {path: source}, "post_src": {path: source}, ...}.

    The post-state SOURCE is kept, not only its symbol table, because the dominant claim type
    in the recorded runs turned out to be about import edges ("X does not import Y") rather
    than about symbol existence -- and an import edge can only be checked by reading the file's
    import statements.

    `method` is "applied" when the real patch applied cleanly and "approx" when it did not and
    the post-state was instead taken as base-plus-patch-definitions. The flag is reported rather
    than hidden: every claim scored against an "approx" post-state is weaker evidence, and a run
    where many instances fall back is telling you something about the patches.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    cf = cache_dir / f"{spec['instance_id']}.json"
    paths = [a["gold_file"] for a in spec["agents"]] + list(spec.get("fixed_files") or [])
    paths = [p for p in dict.fromkeys(paths) if p.endswith(".py")]

    if cf.exists():
        base_src = json.loads(cf.read_text())
    else:
        image = get_dockerhub_image_uri(spec["instance_id"], DOCKERHUB_USER, spec["repo"])
        base_src = _docker_extract(image, paths)
        cf.write_text(json.dumps(base_src, indent=1))

    merged = "\n".join(a["patch"] for a in agents.values() if a.get("patch"))
    post_src = _apply_patch(base_src, merged, paths)
    method = "applied"
    if post_src is None:
        method = "approx"
        post_src = dict(base_src)

    base = {p: symbol_table(s) for p, s in base_src.items()}
    post = {p: symbol_table(s) for p, s in post_src.items()}
    if method == "approx":
        # Fall back to the patch's own declarations: names it introduces, with the signature it
        # wrote. Enough to decide existence and parameter sets, which is what M4 needs.
        for aid, a in agents.items():
            for name, f in cm.defined_names(a.get("patch") or "").items():
                sig = cm.final_signature(a.get("patch") or "", name)
                post.setdefault(f, {}).setdefault(name, {
                    "kind": "func" if sig else "const",
                    "params": (sig or {}).get("params", []),
                    "star": (sig or {}).get("star", False),
                    "kwstar": (sig or {}).get("dstar", False), "lineno": None})
    # A path absent from the image is one of two very different things, and conflating them
    # would misreport M4: either the gold patch CREATES it (no base state exists, which is
    # correct and expected), or Docker could not serve it (evidence genuinely unavailable, and
    # every claim about that file is unscorable). Tell them apart by whether some patch adds it
    # from /dev/null.
    created = set()
    for a in agents.values():
        for m in re.finditer(r"^diff --git a/(\S+) b/\S+\n(?:(?!^diff --git).)*?^--- /dev/null",
                             a.get("patch") or "", re.M | re.S):
            created.add(m.group(1))
    absent = [p for p in paths if p not in base_src]
    return {"method": method, "paths": paths, "base": base, "post": post,
            "base_src": base_src, "post_src": post_src,
            "created": sorted(p for p in absent if p in created),
            "unavailable": sorted(p for p in absent if p not in created)}


# --------------------------------------------------------------------------- dependencies
def gold_dep(spec: dict) -> dict:
    """{(consumer, definer): [symbols]} from the DECOMPOSITION, not from agent behaviour.

    An agent's `anchor_symbols` are the names its own gold slice touches; another agent's
    `defined_symbols` are the names that agent's slice introduces. The intersection is a
    dependency the benchmark designed in, whether or not the agents ever found it.
    """
    by = {a["id"]: a for a in spec["agents"]}
    out = {}
    for c, ca in by.items():
        anchors = set(ca.get("anchor_symbols") or [])
        for d, da in by.items():
            if c == d:
                continue
            shared = sorted(anchors & set(da.get("defined_symbols") or []))
            if shared:
                out[(c, d)] = shared
    return out


def realized_dep(agents: dict) -> dict:
    """{(consumer, definer): [symbols]} from the final patches. Reuses coordination_metrics so
    the graph is byte-identical to the one its published numbers were computed on."""
    ids = list(agents)
    defs = {a: cm.defined_names(agents[a].get("patch") or "") for a in ids}
    out = {}
    for c in ids:
        added = "\n".join(l for _, l in cm.added_lines(agents[c].get("patch") or ""))
        toks = set(re.findall(r"\w+", added))
        for d in ids:
            if d == c:
                continue
            shared = [n for n in defs[d] if n in toks]
            mod = re.sub(r"^lib/", "", agents[d]["gold"]).replace(".py", "").replace("/", ".")
            if re.search(r"(from|import)\s+" + re.escape(mod) + r"\b", added):
                shared.append(f"<import {mod}>")
            if shared:
                out[(c, d)] = shared
    return out


# --------------------------------------------------------------------------- the bundle
def load_instance(inst_dir: Path, cache_dir: Path, with_ground_truth: bool = True) -> dict:
    """Everything the behaviour metrics need for one instance, extracted once."""
    spec = json.loads((inst_dir / "spec.json").read_text())
    cmf = inst_dir / "comm_mode.json"
    # Neither existing script reads this, yet directedness is meaningless without it: in
    # broadcast mode send_message FORCES to="all", so the records cannot reveal the mode.
    mode = json.loads(cmf.read_text()) if cmf.exists() else {}

    agents = {}
    for a in spec["agents"]:
        ad = inst_dir / a["id"]
        steps = []
        for rf in sorted(ad.glob("traj/round_*.json"), key=lambda p: int(p.stem.split("_")[1])):
            r = int(rf.stem.split("_")[1])
            for s in json.load(open(rf)):
                steps.append({"round": r, "step": s.get("step"),
                              "thought": s.get("thought") or "", "action": s.get("action") or "",
                              "obs": s.get("observation") or "",
                              "exit_status": s.get("exit_status") or ""})
        ctx = []
        cfp = ad / "context" / "messages.jsonl"
        if cfp.exists():
            for line in cfp.read_text().splitlines():
                if line.strip():
                    c = json.loads(line)
                    txt = "\n".join(
                        m["content"] if isinstance(m.get("content"), str) else json.dumps(m.get("content"))
                        for m in c.get("messages", []))
                    ctx.append({"round": c["round"], "step": c["step_in_round"], "text": txt})
        viol = []
        vf = ad / "scope_violations.jsonl"
        if vf.exists():
            viol = [json.loads(l) for l in vf.read_text().splitlines() if l.strip()]
        pf = inst_dir / f"{a['id']}.patch"
        agents[a["id"]] = {
            "id": a["id"], "gold": a["gold_file"], "deny": a.get("deny") or [],
            "scope": a.get("scope") or [], "scope_mode": a.get("scope_mode"),
            "anchor_symbols": a.get("anchor_symbols") or [],
            "defined_symbols": a.get("defined_symbols") or [],
            "steps": steps, "ctx": ctx, "viol": viol,
            "patch": pf.read_text() if pf.exists() else "",
            # The corpus of what this agent actually saw. Observations only: `thought` is the
            # model's own words and would make "supported by evidence" circular.
            "obs_blob": "\n".join(s["obs"] for s in steps),
        }

    board, n_rounds = board_with_rounds(inst_dir)
    roster = list(agents)
    msgs = message_table(board, roster)
    link_steps(agents, msgs)

    comm_f = inst_dir / "comm_stats.json"
    cost_f = inst_dir / "cost_stats.json"
    gt = (ground_truth(inst_dir, spec, agents, cache_dir) if with_ground_truth
          else {"method": "skipped", "paths": [], "base": {}, "post": {}, "base_src": {},
                "post_src": {}, "created": [], "unavailable": []})

    return {
        "instance": inst_dir.name,
        "instance_id": spec["instance_id"],
        "dir": inst_dir,
        "spec": spec,
        "mode": mode.get("mode"),
        "beliefs": mode.get("beliefs"),
        "scaffold": mode.get("scaffold"),
        "n_rounds": n_rounds,
        "agents": agents,
        "roster": roster,
        "owners": {a["gold_file"]: a["id"] for a in spec["agents"]},
        "fixed_files": list(spec.get("fixed_files") or []),
        "messages": msgs,
        "comm_stats": json.loads(comm_f.read_text()) if comm_f.exists() else [],
        "cost_stats": json.loads(cost_f.read_text()) if cost_f.exists() else {},
        "gold_dep": gold_dep(spec),
        "realized_dep": realized_dep(agents),
        "ground_truth": gt,
        "repo_idents": (repo_identifiers(spec, cache_dir) if with_ground_truth else set()),
    }


def find_instances(run_root: Path, names=None) -> list:
    """Instance dirs, using the same admission rule as the two existing scripts: a spec.json
    plus one patch per agent, so a half-finished instance is not silently averaged in."""
    if names:
        return [run_root / n for n in names]
    out = []
    for d in sorted(run_root.glob("instance_*")):
        sf = d / "spec.json"
        if not sf.exists():
            continue
        try:
            n = json.loads(sf.read_text())["num_agents"]
        except Exception:
            continue
        if len(list(d.glob("agent_*.patch"))) == n:
            out.append(d)
    return out


def symbol_of_signature(sig: str):
    """The bare symbol a signature claims, by the harness's OWN parser (verify.symbol_name), so
    the metrics agree with what publish_interface accepted at run time."""
    return verify.symbol_name(sig)


if __name__ == "__main__":       # smoke check: extract one instance and print what came out
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-root", required=True)
    ap.add_argument("--instances", nargs="*")
    ap.add_argument("--cache", help="ground-truth cache dir (default <run-root>/analysis_comm/ground_truth)")
    a = ap.parse_args()
    root = Path(a.run_root)
    cache = Path(a.cache) if a.cache else root / "analysis_comm" / "ground_truth"
    for d in find_instances(root, a.instances):
        E = load_instance(d, cache)
        gt = E["ground_truth"]
        linked = sum(1 for m in E["messages"] if m["type"] == "message" and m["step"])
        nmsg = sum(1 for m in E["messages"] if m["type"] == "message")
        print(f'{E["instance"][:46]:46} mode={E["mode"]:9} agents={len(E["agents"]):2} '
              f'rounds={E["n_rounds"]:2} msgs={nmsg:3} linked={linked:3} '
              f'gt={gt["method"]:8} base={len(gt["base"])}/{len(gt["paths"])} '
              f'post={len(gt["post"])} '
              f'gold_dep={len(E["gold_dep"])} realized={len(E["realized_dep"])}')
        if gt["created"]:
            print(f'    created by the patch (no base state): {gt["created"]}')
        if gt["unavailable"]:
            print(f'    UNAVAILABLE from image: {gt["unavailable"]}')
