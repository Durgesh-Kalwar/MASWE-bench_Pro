# Checkpoint — multi-agent full-access mode + coordination findings

**Started:** 2026-08-07 · **Last updated:** 2026-10-14 · **Branch:** `comm-harness-50`

> ## ▶ START HERE (2026-10-14): read **§15** (newest), then §14 (the solo baseline it filters
> from), §13 (mini scaffold) and §12 (the `--route-interface` split the sets are built on).
>
> **One-line status:** the multi-agent set is BUILT and the mini prompt is REWRITTEN.
> `multiagent_pro_bench34_noreq/` holds the 34 instances §14 found solvable without the
> `requirements` spec (180 agents, 14 `fixed.patch`), and `MINI_SYSTEM` v2 clears the Opus 5.5
> classifier that was turning every step into a `format_error`. A 2-instance smoke run was in
> flight when §15 was written. Live fix list: **`multiagent_pro/things_to_fix.md`**; every arm's
> rendered prompt: **`multiagent_pro/prompt_templates.md`** (generated — run
> `gen_prompt_templates.py`, do not hand-edit).
>
> **Two traps worth reading before you touch anything:** build the multi-agent set from
> `sampled_pro_pruned`, never `sampled_pro` (§15.1 — the latter silently gives 201 agents instead
> of 180 and no `fixed.patch`); and pre-flight the prompt against the model with one live call
> asserting a non-empty completion (§15.6 — an empty completion is indistinguishable from a bad
> agent in the aggregate score).
>
> **Read §14.4 before swapping models:** Opus 5.5's `reasoning_extraction` classifier makes it
> return EMPTY completions on the paper's prompt, with no error — every step becomes a
> `format_error` and the run looks like an ordinary bad agent. Pre-flight any new model.
>
> §§1-11 are historical and partly superseded: §§1-5 full-access mode, §6-7 the
> `--partition-issue` split (replaced by §12), §8 lockstep rounds (pull-based comms, replaced by
> §10's push), §9 the defect classes that still stand, §10-11 the three communication harnesses
> and the 20-instance sweep. **§12 renumbering clash with `main` still unresolved — see §12's
> own note.**

This file is the resume anchor: where the work stands, what was learned, and what to pick up
next. Feature docs live in `README.md` (§scope) and `multiagent_aci.md` (§2.5); this file is
the experiment log + next-step plan.

---

## 1. What was implemented this session (done + verified)

### A. `--distractors -1` full-access mode (the feature)
Selects a per-agent **denylist** instead of the default allowlist: each agent may read/write
the **entire repo EXCEPT the gold files owned by other agents** (its own gold file stays
editable). Contrasts the scoped "localization-under-decoys" setting with an unrestricted
baseline. Touch points:
- `build_multiagent_pro.py` — `-1` ⇒ per-agent `scope_mode="full"`, `deny = other agents' gold
  files`, written into `spec.json`.
- `aci/gen_solver_config.py` — injects env `SCOPE_MODE` + `SCOPE_DENY`; swaps to
  `FULL_SYSTEM_TEMPLATE` (tells the agent it may edit anything except peers' files).
- `aci/tools/scoped_fs/lib/scoped.py` — denylist branch in `in_scope`/`require_scope`
  (`_within_repo(p) and str(p) not in _denied()`); all edit tools inherit it via `require_scope`.
- `bin/scoped_list` / `bin/scoped_search` — full-mode UX (list shows primary+deny; search walks
  the whole repo skipping `.git`+denied). `bin/scoped_submit` — unscoped whole-repo diff in full mode.
- `aci/orchestrate.py` — **critical**: full mode collects an UNSCOPED whole-repo `git diff`
  (the agent's `scope` is no longer the edit boundary), else non-gold edits would be dropped.
- Overlap policy (user-chosen): agents may edit the same non-gold file; `merge_instance` warns
  on duplicate `diff --git` paths and the patch may fail `git apply` — surfaced, not reconciled.
- Default `--distractors 3` path is unchanged (`scope_mode="allow"`).

### B. Runtime-image ENTRYPOINT fix (`aci/build_runtime_image.py`)
Some Pro bases set `ENTRYPOINT ["/bin/bash"]` (e.g. `395e5e20`), which broke swe-rex's
`docker run <img> /bin/sh -c '...'` launch → `/bin/sh: cannot execute binary file`. Fix: derived
Dockerfile appends `ENTRYPOINT []` + `CMD ["bash"]`. Also folded `_DOCKERFILE` into
`derived_runtime_tag`'s hash so recipe changes force a rebuild (else the broken cached image is
reused). **Consequence:** all derived tags changed → `gen_solver_config.py` must be RE-RUN before
relaunching any instance (it bakes the tag into `solver.yaml`).

### C. CreateAI / GPT-4o-mini access (a 2nd OpenAI-compatible endpoint)
Registered `openai/gpt4o_mini` pricing; verified end-to-end. Details in memory
`anthropic-key-noninteractive-bashrc` (env-var names, model id, key wiring).

---

## 2. Run results (all real local-docker grades)

| Instance | Agents | Model | Mode | Grade | Note |
|---|---|---|---|---|---|
| `f327e65d` | 2 | qwen3-coder-30b | `-1` full | **PASS 100%** | first-ever pass; whole-repo diff captured a non-gold file agent_1 created at repo root |
| `395e5e20` | 4 | qwen3-coder-30b | `-1` full | **FAIL 0%** | agent_2 deleted public `class HostState` → ImportError → 0 tests collected |
| `395e5e20` | 4 | **gpt-4o-mini** (CreateAI) | `-1` full | **PASS 100%** | 8/8 tests; agent_2 preserved `HostState`; all 4 files engaged |

**Coordination finding (both models):** ZERO actual `send_message`/`read_messages`/
`publish_interface`/`list_agents` calls; board empty every round. (Grepping raw logs for these
names counts the tool DOCS in each prompt — false inflation; only `[agent_N] step K: <tool>`
lines are real calls.) So unused comm tools are **model-agnostic**, not a weak-model artifact.

---

## 3. The open decision *(HISTORICAL — resolved on 2026-08-08; see §6. Current state is §8.)*

**Insight (user, confirmed on `395e5e20`):** cooperation is **not required** in the current
setup, because the coordinating information is pre-loaded into every agent:
- "limited info = file scope, not issue text" ⇒ every agent gets the FULL `problem_statement`.
- `--include-interface` emits `shared/coordination.md` with the EXACT cross-file signatures
  (`IteratingStates`/`FailedStates`/`MetaPlayIterator`, names+paths+base classes, "one defines,
  others call"). Verified: agent_4 (a *consumer*, owns `linear.py`) already had
  `IteratingStates`/`FailedStates`/`HostState` named in its own `local_issue.md`.

So each agent implements its slice from a spec everyone already holds → the message board is
redundant → the benchmark currently measures **parallel decomposition + localization under
file-scope**, NOT coordination. A submit-gate forcing function would force tool *usage* but the
agents would have nothing genuinely new to exchange.

**The fork — depends on the research question:**
- **(a) Studying decomposition/localization under scope** → current design is fine. Do NOT add
  the comm forcing-function. Next step: run more instances × models to measure pass rate.
- **(b) Studying genuine coordination/negotiation** → the lever is **information partitioning**,
  not a submit-gate: (i) drop `--include-interface`, and more importantly (ii) route only a
  *slice* of the issue text per agent (revive the superseded symbol-routed partition) so a caller
  genuinely doesn't know the definer's chosen names → must `read_messages`/`publish_interface` or
  fail. THEN a submit-gate (gate `scoped_submit` on having read the board; require
  `publish_interface` on public-symbol delete/rename) becomes meaningful.

**Decision needed before more building:** which of (a) / (b) is the goal.

---

## 4. How to reproduce / continue (commands)

```bash
# key sourcing (bashrc has a non-interactive guard — source explicitly)
eval "$(grep -m1 '^export OPENAI_API_KEY=' ~/.bashrc)"; export OPENAI_API_KEY      # ASU RC / qwen
# for gpt-4o-mini via CreateAI, instead point OPENAI_API_KEY at the CreateAI key:
eval "$(grep -m1 '^export CREATEAI_API_KEY=' ~/.bashrc)"; export OPENAI_API_KEY="$CREATEAI_API_KEY"
eval "$(grep -m1 '^export CREATAI_BASE_URL=' ~/.bashrc)"

INST=<instance_id>
# 1) build (full mode)
python multiagent_pro/build_multiagent_pro.py --mode build --distractors -1 \
    --instances $INST --output multiagent_pro_out --include-requirements --include-interface
# 2) generate configs  (RE-RUN whenever build_runtime_image.py changed — tag is baked in).
#    The COMMUNICATION HARNESS is chosen HERE, not at run time: --comm-mode {broadcast,p2p}
#    [--beliefs] decides which comm tools exist in the generated <id>/_comm_bundle/ and what
#    the system prompt says, so switching cells REQUIRES regenerating solver.yaml. Omitting it
#    gives p2p without beliefs. Full per-cell recipe: README 2.1; design: §10.
python multiagent_pro/aci/gen_solver_config.py --output multiagent_pro_out --instances $INST \
    --model openai/gpt4o_mini --api-base "$CREATAI_BASE_URL" \
    --price-per-million-tokens 0.375 --context-window 128000 --per-instance-cost-limit 1.5 \
    --comm-mode p2p
# 3) clear stale grade for this instance (see gotcha), then run + grade
rm -rf multiagent_pro_out/eval_out/$INST
python multiagent_pro/aci/orchestrate.py --mode agents --instances $INST \
    --output multiagent_pro_out --rounds 2 --steps-per-round 25 --grade
```

**Gotchas:**
- **One `--output` root per harness cell.** Every per-run artifact (`solver.yaml`,
  `_comm_bundle/`, `board.json`, `comm_stats.json`, the agent patches, `eval_out/`) lives under
  `<root>/<instance_id>/`, so running two cells into one root overwrites the first and you end
  up grading whichever ran last. Use `out_broadcast/`, `out_p2p/`, `out_p2p_belief/`.
- **Stale grade:** `orchestrate --grade` runs the evaluator WITHOUT `--redo`; it SKIPS any
  instance whose `eval_out/<inst>/<prefix>_output.json` exists and re-reports the OLD result.
  Always `rm -rf multiagent_pro_out/eval_out/<inst>` before a re-run, or re-grade with `--redo`.
- **Config regen after runtime-image change:** `solver.yaml` bakes the derived image tag; re-run
  gen_solver_config after any `build_runtime_image.py` edit.
- **CreateAI model id** is `openai/gpt4o_mini` (underscore); env vars are `CREATAI_BASE_URL`
  (no E) and `CREATEAI_API_KEY` (with E).

## 5. Git state
Uncommitted on `main` (base `da9a301`). Changed (feature): `build_multiagent_pro.py`,
`aci/build_runtime_image.py`, `aci/gen_solver_config.py`, `aci/orchestrate.py`,
`aci/tools/scoped_fs/lib/scoped.py`, `bin/{scoped_list,scoped_search,scoped_submit}`,
`aci/tools/scoped_fs/config.yaml`, `aci/custom_model_pricing.json`, `README.md`,
`multiagent_aci.md`. Nothing committed yet — commit is a pending choice for the resume session.

---

## 6. 2026-08-08 — genuine-coordination mode implemented (decision (b))

**User's clarified requirements:** (i) partition the issue text per agent so callers don't
know definers' chosen names; (ii) the submit-gate must be a REFUSAL only (never the harness
calling comm tools for the agent) and must be OFF by default behind its own flag — the
default experiment measures unprompted comm usage under partitioning alone.

**Implemented:**
- **`--partition-issue`** (build_multiagent_pro.py): exclusive unit assignment via
  `partition_units` — symbol-overlap scoring + **definer priority** (+100 per mention of a
  symbol the agent's gold diff *introduces*: added `def`/`class`/UPPERCASE-const lines →
  `defined_symbols()`); symbol-free units shared to all; empty-slice rescue that never moves
  a unit naming another agent's defined symbols (leak-guard). No full issue text, no "Key
  symbols" hint. Incompatible with `--include-interface` (SystemExit). Requirements routed
  through the same partition under `--include-requirements`. `spec.json` gains
  `partition_issue`, per-agent `local_units` + `defined_symbols`.
- **`--submit-gate`** (gen_solver_config.py → env `SUBMIT_GATE`): `scoped_submit` runs
  `scoped_fs/lib/submit_gate.py` first; refuses (exit 0, NO markers, NO /root/model.patch →
  episode continues) until (1) read-gate: `read_messages` wrote a canonical content-hash
  marker (`/root/comm/.read_<AGENT_ID>`) matching the current board (content hash because
  the host truncate-rewrites the board each turn — mtime is meaningless — and host/agent
  JSON formatting differs); (2) publish-check: every public def/class deleted (HEAD vs
  worktree, ast) is named in one of the agent's own board messages. Fails OPEN on internal
  errors. `read_messages` now calls `board.mark_read()` unconditionally (harmless gate-off).

**Verified offline (2026-08-08):**
- Partition on `395e5e20` (4 agents): units 2/16/3/2; ONLY agent_2 (definer) sees
  `IteratingStates`/`FailedStates`/`MetaPlayIterator`/members; consumers see zero defined
  names; no-flag rebuild byte-identical to pre-change output. Found+fixed two leaks along
  the way: consumer-wins-argmax (fixed by definer priority) and rescue-pulls-contract-unit
  (fixed by the leak-guard).
- Gate in the real py3.9 container (swerex-runtime:da5951963937328f): refuse-before-read /
  pass-after-read / stale-after-host-rewrite / re-read-pass; HostState deletion blocked
  naming HostState+copy+get_current_block, passes after one announcing message + fresh
  read; gate-off path byte-identical (markers emitted, patch written).

**EXPERIMENT RUN (2026-08-08, gpt-4o-mini, `395e5e20`, partition, full scope, NO gate):**
- **First-ever real comm usage:** agent_4 (consumer, linear.py) hit the engineered knowledge
  gap and asked over the board — `send_message` to agent_3 requesting "the definition of the
  HostState enum and the deprecated constants mapping", then 3× `read_messages` waiting for a
  reply. Zero comm calls in ALL unpartitioned runs → partitioning demonstrably induces
  coordination attempts.
- **But coordination did not complete:** agent_4 misaddressed the ask (agent_3, not the real
  definer agent_2), and agent_3 NEVER called read_messages (0 reads) so the question was
  never seen or answered. agent_4 then invented wrong names (`HostState.FAILED` mapping —
  HostState isn't even an enum); agent_3 burned 50 steps on scoped_search/view and submitted
  an EMPTY patch; agent_2 (definer) implemented `IteratingStates`/`FailedStates` correctly
  but never published them.
- **True grade: FAIL 0%** (8 tests: 3 PASS, 5 FAIL — deprecation class-attrs + iterator
  behavior; the unfinished consumer/compat work). Unpartitioned baseline was PASS 100% with
  zero comm — so partitioning made the task genuinely coordination-bound, and the model
  failed at coordination. This run is exactly the motivation for the `--submit-gate`
  ablation (its read-gate would have forced agent_3 to see the question).
- **Infra bug found + fixed during grading:** the whole-repo diff collection via
  `env.communicate` (pty) CRLF-mangles and can TRUNCATE trailing blank-context lines —
  agent_4's hunk came back 2 lines short of its @@ header count → `git apply: corrupt patch`
  → the merged patch silently graded as no-op (first grade printed 0% with `tests: []`).
  Fixed in `orchestrate.py`: pipe the diff through `base64 -w0` and decode host-side
  (byte-exact through the pty). This run's agent_4.patch was hand-repaired (recounted @@
  header) to obtain the true grade above.

**`--submit-gate` ABLATION RESULT (2026-08-08, same setup + `--submit-gate`):**
- **Gate worked exactly as designed:** 8 refusals converted into real coordination. Comm
  calls jumped from 1 (agent_4 only, ungated) to **10 across 3 agents**, including the FIRST
  EVER `publish_interface` calls (4 of them: agent_1 x2, agent_2 x2). agent_1 tried its usual
  3-step submit, got refused, immediately `read_messages` -> `publish_interface` -- the
  refusal-to-action pattern the gate is designed to produce.
- **New failure mode surfaced: a naming COLLISION.** agent_1 and agent_2 (the actual definer)
  both published interfaces for the same concept under DIFFERENT names: agent_1 published
  `enum PlayIteratorRunState`/`PlayIteratorFailureState`; agent_2 published
  `class IteratingStates(IntFlag)`/`FailedStates(IntFlag)` (the names it actually wrote in
  code). agent_4 used NEITHER name (0 matches). Nothing in the comm protocol marks which
  agent's publish is authoritative for a file it doesn't own, and no one asked to resolve
  the conflict.
- **Grade: still FAIL 0%, but from an UNRELATED cause** (`tests: []`, real, base64 fix
  confirmed working -- `git apply --check` passes cleanly). agent_2's own edit (in the file
  IT owns) has a genuine structural bug: it dedented `from enum import ...` + two new
  `IntFlag` classes to column 0 mid-`class PlayIterator:`, but the ORIGINAL trailing class
  body (`FAILED_NONE = 0`, `__init__`, all methods) stayed at 4-space indent -- which now
  nests it inside the new `class FailedStates(IntFlag)` instead of back inside
  `PlayIterator`. Verified via `ast.walk`: `PlayIterator` ends up with ZERO methods;
  `FailedStates` inherits `__init__(play, play_context, variable_manager, all_vars)`, so
  Python's Enum metaclass TypeErrors constructing `NONE = 0` at import time. Syntactically
  valid Python (`compile()` succeeds) -- the syntax linter correctly did NOT catch this, as
  documented (it catches SyntaxError, not structural/semantic corruption). This bug is
  ORTHOGONAL to coordination -- it would have happened in the unpartitioned/no-gate runs
  too, on the same file, if agent_2 made the same edit.

**Bottom line across all three runs:** partitioning induces the *need* to coordinate;
the gate reliably converts that need into actual comm-tool usage. The remaining gaps are
(1) no interface-collision resolution when two agents publish conflicting names for the same
concept, and (2) the edit tools' syntax check doesn't catch structurally-corrupting-but-valid
indentation changes. Neither gap is specific to full-access/partition mode -- both are
general robustness issues in the comm protocol and the scoped edit tools respectively.

**NEXT STEP (not started):** candidates, in rough priority: (a) publish-collision handling
(e.g. `publish_interface` on a symbol another agent already published triggers a required
reconciliation message, or the gate could flag divergent signatures for the same concept);
(b) a stronger structural check beyond `compile()` -- e.g. re-parse and diff the AST's
top-level class/def boundaries before/after an edit to catch "content moved into the wrong
enclosing scope" corruption; (c) run more instances to see how often the indentation-bug
class of failure recurs independent of coordination.

---

## 7. 2026-08-08 (cont'd) — round-retirement gap, parallel-feasibility research, resumable-done risk catalog

### 7.1 Two new findings while inspecting agent_1's round-1 trajectory (`agent_1/traj/round_1.json`)

**Finding A — the submit-gate's read-marker self-invalidates on the agent's OWN writes.**
Traced the exact step sequence from the `--submit-gate` ablation run (see §6's ablation
result). `submit_gate.py`'s `check_read_gate()` hashes the ENTIRE current board and compares
to what the agent's marker recorded at its last `read_messages` call. But `publish_interface`/
`send_message` both call `board.append()` (`comm/lib/board.py`), which mutates the same
`board.json` the hash is computed over — so **an agent invalidates its own read-marker every
time it writes to the board**, indistinguishable from a peer posting something new. Real trace
(agent_1, round 1):

| Step | Action | Board after | Marker | Gate |
|---|---|---|---|---|
| 3 | `scoped_submit` | `[]` | none | BLOCKED (never read) |
| 4 | `read_messages` | `[]` | `hash([])` | — |
| 5 | `publish_interface` | `[msg1]` | stale (`hash([])`) | — |
| 6 | `scoped_submit` | `[msg1]` | stale | **BLOCKED** |
| 7 | `scoped_submit` (retried) | `[msg1]` | stale | **BLOCKED** |
| 8 | `read_messages` | `[msg1]` | `hash([msg1])` | — |
| 9 | `publish_interface` | `[msg1,msg2]` | stale | — |
| 11 | `scoped_submit` | `[msg1,msg2]` | stale | **BLOCKED** |
| 12 | `read_messages` | `[msg1,msg2]` | `hash([msg1,msg2])` | — |
| 13 | `scoped_submit` | `[msg1,msg2]` | matches | **PASSES** |

Not a fatal bug (agent_1 completed in 13 steps regardless), but it's an unintended side effect,
not the designed intent ("make sure you've seen the board," not "penalize you for writing to
it"). **Fix identified, not yet applied:** either (a) have `send_message`/`publish_interface`
call `mark_read()` themselves right after appending (their own write already reflects "current
state"), or (b) hash only `messages from other agents` (`m["from"] != me`) in the gate check —
option (b) is closer to the actual intent.

**Finding B — a successful `scoped_submit` PERMANENTLY retires an agent from the whole run.**
Re-read `orchestrate.py`'s round loop (`~168-199`) to confirm precisely:
```python
for r in range(rounds):
    for a in spec["agents"]:
        aid = a["id"]
        if done[aid]:
            continue                    # <-- skipped entirely, agent.step() never called again
        env.write_file(COMM_BOARD_IN_IMAGE, json.dumps(board))   # board sync IN
        for _ in range(steps_per_round):
            out = agent.step()
            if getattr(out, "done", False):
                done[aid] = True        # <-- PERMANENT, never reset
                break
```
Once `done[aid] = True`, every later round's `if done[aid]: continue` skips that agent
forever — `agent.step()` is never invoked again, the board is never synced into its container
again, it can never read a new message, never answer a question, never revise its patch, even
if a peer's question arrives one step later in the SAME round. Agents run in a fixed order
(`agent_1 → agent_2 → agent_3 → agent_4` every round), so an agent that finishes at the START
of round 1 is deaf to everything any peer posts for the rest of the run.

**This directly explains the coordination failures already logged in §6**: even a
perfectly-targeted, perfectly-timed question from agent_4 to agent_2 would go unanswered if
agent_2 had already submitted, independent of the gate or model quality. The submit-gate makes
an agent more likely to check the board *before* submitting; it does nothing for messages that
arrive *after*.

### 7.2 Two candidate fixes discussed: "final catch-up round" vs. "resumable done"

**Final catch-up round** (smaller, additive): after the normal round loop ends, do ONE extra
pass — any `done` agent whose board grew since it went silent (tracked via a new
`done_at_len[aid] = len(board)` snapshot at the moment `done[aid]` becomes `True`) gets a
small fixed budget (e.g. 5 steps) to react. **Limitation: only closes ONE hop.** If the asker
(e.g. agent_4) is *also* already done by the time the definer's late answer lands, it never
sees the answer — a single end-of-run pass can't chain.

**Resumable `done`** (bigger, more complete): the round-loop skip condition becomes
`if done[aid] and not has_new_relevant_messages(aid): continue` — re-evaluated EVERY round, not
just once at the end. A `done` agent with new messages addressed to it gets re-activated with a
fresh turn. Naturally closes multi-hop chains (ask → answer → revise) as long as `--rounds` is
generous enough, though how many rounds a given chain needs depends on agent iteration order
relative to who's asking whom (gist: if the answerer's fixed turn-order slot falls before the
asker's in the same round, the chain can close within that round; if after, it needs one more
round).

**User's stated lean: resumable `done`**, but wanted the full risk surface understood first
(§7.4) and wanted **parallel execution investigated first** as a possible alternative framing
(§7.3) before committing.

### 7.3 Parallel-execution feasibility research (read-only investigation, two Explore agents)

**Question asked:** instead of "rounds" at all, could all N agents run their step loops
truly CONCURRENTLY, using one large step budget instead of round barriers?

**Verdict: technically feasible, evidenced concretely, not speculative.** SWE-agent's own
`sweagent/run/run_batch.py` already does exactly this pattern for batch-solving many
instances: a `concurrent.futures.ThreadPoolExecutor` drives separate `Agent`/`SWEEnv` pairs
concurrently, one thread per agent/instance (`run_batch.py:268-289`, `main_multi_worker()`).
Confirmed safe building blocks:
- Separate `Agent`/`SWEEnv` instances have no hidden shared state — both explicitly
  deep-copy their configs ("Always copy config to avoid shared state between different
  instances" — `SWE-agent/sweagent/agent/models.py:563-564`, `swe_env.py:90-91`).
- The one genuinely shared, mutable, process-global state (`GLOBAL_STATS`, cost-limit
  tracking) is already lock-protected by SWE-agent itself
  (`GLOBAL_STATS_LOCK`, `models.py:265-271,608-610`).
- Container isolation (one Docker container per agent, no shared filesystem/volume) means
  filesystem/git-index races between agents are NOT possible regardless of scheduling model —
  confirmed by reading `scoped_fs/lib/scoped.py`'s full-mode denylist logic and
  `scoped_submit`'s git operations; "the same file" edited by two agents is always two
  physically distinct on-disk copies in two distinct containers.
- **Why asyncio is the WRONG primitive** (would actively break things): `SWEEnv`'s I/O methods
  (`communicate`/`read_file`/`write_file`) each call a **fresh `asyncio.run()`** per operation
  (`swe_env.py:183,220,247,254`), and `swerex`'s "async" deployment/runtime methods are
  actually backed by blocking `requests`/`subprocess` calls under the hood
  (`swerex/runtime/remote.py:157-164`, `swerex/deployment/docker.py:256`) — scheduling
  multiple agents as `asyncio.Task`s on one shared event loop would crash the instant any
  agent's tool call nested another `asyncio.run()` inside the already-running loop
  (`RuntimeError: asyncio.run() cannot be called from a running event loop`), and would gain
  nothing anyway since there's no genuine async I/O underneath to interleave.
- **Why multiprocessing is unnecessary**: no CPU-bound work in the hot path (LLM calls +
  container HTTP calls are both I/O-bound, release the GIL) — multiprocessing would just add
  IPC/pickling overhead and fragment `GLOBAL_STATS` cost-limit tracking across processes.
- **Threading is the right primitive**, matching SWE-agent's own proven pattern.

**But four pieces of NEW synchronization infrastructure would be required — none of which
exist anywhere in this codebase today** (confirmed via exhaustive grep across `multiagent_pro/`
for `threading`/`Lock`/`asyncio`/`Semaphore`/`ThreadPoolExecutor`/`filelock`/`fcntl`/`flock`:
**zero hits**):

1. **A lock around the host-side `board` Python list.** `merge_board(board, ...)` →
   `board = new_board` (`orchestrate.py:189-195`) is a pure function over a snapshot, safe
   only because it's sequential today. Concurrent calls are a **confirmed lost-update race**:
   thread A and B both read `board` at state S0; A computes and assigns S1; B (unaware of A's
   write) computes from its stale S0 snapshot and assigns S2, silently discarding everything A
   appended.
2. **An entirely new board-propagation mechanism.** The design's ONLY sync point today is the
   round barrier (`orchestrate.py:11-12`'s own comment: "messages propagate at the round
   barrier"; IN at line 176, OUT at 189-195). Remove rounds and this vanishes completely — no
   other propagation path exists. Would need a background polling/push loop per agent
   container, built from scratch, with a genuine latency-vs-container-I/O-overhead tradeoff
   (poll interval × N containers).
3. **Atomic writes for `board.json`, both host- and container-side.** `save_board`
   (`comm/lib/board.py`) is a plain non-atomic read-modify-write (no temp-file-plus-rename);
   safe today only because the host's `env.write_file` and the in-container `append()` never
   overlap in time (turn boundaries guarantee this). Without turn boundaries, they could
   interleave.
4. **Atomic + locked writes for `custom_model_pricing.json`.** `model_pricing.py`'s
   `_save_registry()` is a full-file overwrite, not atomic. Two threads registering different
   NEW custom models at the same instant risk either a **lost update** (second writer's save
   clobbers the first's) or genuine **byte-level file corruption** (interleaved writes producing
   invalid JSON that crashes the next read). Only bites when new (not-yet-registered) models
   are registered concurrently at startup — the common re-run case is read-only and safe.

**Pre-existing risk that parallelism does NOT introduce, but does make more consequential:**
full-mode semantic file conflicts (two agents both editing a shared non-gold file, breaking
`merge_instance`'s naive concatenation — already explicitly warned about in
`build_multiagent_pro.py`) already exist in the current sequential design (nothing about
round-based turns prevents two agents editing the same file in different rounds). Parallelism
removes the weak, incidental protection round barriers currently provide (an agent at least has
a *chance* to see a peer's board post from an earlier round before its own turn) — making
silent, simultaneous collisions more likely, not introducing a new failure class.

**The key structural insight for the decision:** **parallel execution and resumable-`done` are
orthogonal — they solve different axes of the problem.** Parallel changes WHEN agents run
relative to each other (concurrent vs. turn-based) and could reduce wall-clock latency /
remove turn-order fairness bias. It does **NOT**, by itself, solve "an agent that already
finished can't hear a later message" — that's independent of scheduling model. Even under full
parallelism, once an agent's `agent.step()` loop naturally ends (it decided it's done), nothing
restarts it unless something explicitly revives it — you'd need a resumable-done-equivalent
mechanism regardless of whether execution is sequential or parallel.

**Decision (user, this session):** defer parallel execution to a **separate branch**, if/when
pursued — it is not a substitute for resumable-`done`, and the new-infrastructure cost above is
substantial. Proceed with evaluating resumable-`done` as the near-term fix on `main`.

### 7.4 Resumable-`done` — full risk catalog (before implementation)

| # | Risk | Mechanism | Severity |
|---|---|---|---|
| 1 | **Cost/step budget blowout via re-trigger cascades** | Each revival costs up to a full step budget; the only backstops are SWE-agent's `per_instance_cost_limit`/`per_instance_call_limit`, both cumulative over the agent's WHOLE life, not per-revival. A chatty exchange could burn real $ / calls on communication instead of code-editing. | High |
| 2 | **Live-lock / oscillation between two agents** | ask → answer → follow-up question → answer → ... Bounded only by `--rounds` and cost limits, nothing detects "going in circles." Could consume the whole run on chat with zero code progress. | High |
| 3 | **False-positive revivals from broadcast noise** | Nearly all observed comm traffic uses `to: "all"` (`publish_interface` hardcodes this). A naive "revive if board grew" check wakes EVERY done agent on EVERY broadcast, even irrelevant ones — compounds risk #1 even without a genuine multi-hop chain. | Medium-High |
| 4 | **Compounds with `--submit-gate`'s self-invalidating marker (§7.1 Finding A)** | A revived agent that posts a reply immediately re-gates itself under the current (unfixed) marker logic, needing yet another `read_messages` inside its already-small revival budget. Should fix together if both features are ever enabled at once. | Medium (only if both features on) |
| 5 | **`done_at_len` snapshot timing must be exact** | Same bug CLASS as Finding A — if "board length I last saw" is snapshotted at the wrong moment, get the same "invalidated by my own action" pattern. Needs care; we now have a concrete precedent bug to test against. | Medium (implementation-correctness) |
| 6 | **Doesn't fully close the loop for silent file edits, only messages** | If a peer revises code in a later round after another agent went `done` and was NOT revived (e.g. filtered out as irrelevant), that agent never learns of the change unless it was ALSO announced via `publish_interface`. Ties into the still-open interface-collision gap from §6. | Medium |
| 7 | **Reduced determinism/reproducibility** | Total run length and exact call sequence become sensitive to precise message timing/content — harder to reason about/reproduce for benchmark write-up than the current fixed `rounds × steps_per_round` structure. | Low-Medium (a cost, not a bug) |
| 8 | **No filtering policy is simultaneously precise and complete** | Directed-only revival (`to == aid`) misses relevant broadcasts (e.g. a corrected interface signature); any-growth revival triggers #1/#3. This is a genuine design tension requiring an explicit choice, not something to solve away. | Design decision |

**Checked and confirmed NOT risks** (so these aren't re-litigated next session):
- **Final diff collection is safe regardless of revival count** — runs strictly after the
  entire round loop, reads whatever's on disk at that moment.
- **Agent conversation continuity across a revival gap already works** — `agent.trajectory` is
  cumulative, step numbering just continues; being paused across several rounds then revived is
  structurally identical to how a normal not-yet-done agent is already paused between its own
  turns today (existing mechanism, no new plumbing needed).
- **`history_processors: last_n_observations n=5`** means a long-dormant revived agent may have
  "forgotten" earlier context — pre-existing behavior for ANY multi-round agent, not something
  revival introduces. (Superseded in part: N is now the `--last-n-observations` flag, and the
  elision is *not* harmless for `read_messages` output — see §9.4.)

### 7.5 Open sub-decisions before implementing (unresolved, pick up next session)

1. **Revival-bound strategy** — max-revivals-per-agent cap, directed-only filtering, or both
   together (tradeoffs: cap is simple but doesn't reduce noise; directed-only avoids noise but
   provably misses relevant broadcasts like a corrected interface signature — see risk #8).
   A middle-ground floated but not evaluated: let broadcasts arrive passively into an agent's
   NEXT natural turn (if it has one) without forcing a revival, reserving forced revival for
   directed messages only.
2. **Whether to fix the self-invalidating read-marker (Finding A) alongside**, since risk #4/#5
   share the same root cause class.
3. **Exact `done_at_len` snapshot semantics** — must snapshot `len(board)` at the moment
   `done[aid]` becomes `True` (i.e., AFTER that agent's own end-of-turn board merge, so its own
   just-posted messages don't count as "missed"), verified conceptually correct in the
   worked examples but not yet implemented/tested.

### 7.6 Session status: STOP HERE

**No implementation started.** User is inclined toward resumable-`done` but wants §7.4/§7.5
weighed carefully before committing. Nothing to run, nothing pending in the background.
**Resume next session from §7.5's three open sub-decisions.**

If parallel execution is later pursued instead of / in addition to resumable-`done`, it will
be built on a **separate branch** (user's explicit choice), not on `main`.

Still-open items carried over from §6 (unchanged, not addressed this session):
- Interface-naming-collision handling (two agents publishing different names for the same
  concept, no reconciliation mechanism).
- Structural edit-check beyond `compile()` (AST scope-boundary diff, to catch
  valid-but-corrupting indentation changes like the `IntFlag`/`PlayIterator` bug in §6).

Git state unchanged from §5 — still all uncommitted on `main` (base `da9a301`).
*(Superseded: §7's work was committed + pushed as `4ad402b`; see §8.)*

---

## 8. 2026-08-15 — lockstep rounds, `no_op`, unread-only reads, read-once gate (IMPLEMENTED)

> **PARTLY SUPERSEDED by §10 (2026-08-31).** Lockstep rounds and `no_op` still stand. The
> unread-only `read_messages` and the read-once submit gate do not: delivery is push now and
> `read_messages` has been deleted. Read §10 before acting on anything in this section.

§7 ended with three open sub-decisions about "resumable done". The user replaced that design
with a cleaner one, implemented and verified this session. **This supersedes §7.5** — the
revival-bound/filtering questions are moot because agents are never retired on submission at
all, and the read-marker bug (§7.1 Finding A) is fixed by construction.

### The new protocol
1. **Lockstep board.** The board is FROZEN at the start of each round; every agent in that
   round is handed byte-identical state, and everything posted during the round is published
   only at the round barrier. An agent therefore reads peers' messages from **previous rounds
   only**. (Before: the board was merged after *each agent's turn*, so agent *k* saw agents
   1…*k*−1's same-round messages — turn order silently decided who knew what.)
2. **Everyone runs every round.** No retirement on submission. A submitted agent still gets a
   turn so it can answer a peer's later question or revise; the run stops when every
   still-active agent submits **in the same round** (or `--rounds` runs out). No early stop on
   an all-`no_op` stalemate (user's explicit choice).
3. **New `no_op` tool** (`scoped_fs/bin/no_op`): "I'm missing information only a peer can give
   me" — ends the agent's step loop for THIS round only, does not mark it done, returns next
   round. Distinct from `exit_forfeit` (permanent).
4. **Peer-only, unread-only reads.** `visible_to` now excludes the agent's own messages, and a
   per-agent cursor (`/root/comm/.read_<AGENT_ID>`, content-digest set) means each peer message
   is shown exactly once, ever.
5. **Read-once submit gate.** `check_read_gate` now only asks whether the cursor file exists.
   Kills §7.1 Finding A by construction: nothing posted later (least of all the agent's own
   `publish_interface`) can re-block a submission.

### Two SWE-agent facts that shaped the implementation
- **`done=True` has ~10 causes**, only one being a real submission. The loop treats
  `exit_status.startswith("submitted")` as submitted (per-round, resettable) and every other
  cause (`exit_cost`, `exit_context`, `exit_format`, `exit_command_timeout`, `exit_forfeit`,
  `exit_error`, …) as **permanent retirement** — otherwise a cost-limited agent would burn a
  wasted step every remaining round.
- **`TotalCostLimitExceededError` is re-raised**, not converted to a done-step
  (`agents.py:1163-1164`). Unguarded it would abort `run_agents` and skip diff collection,
  losing every agent's work. `agent.step()` is now wrapped.
- `no_op`'s marker must be the FIRST output line (observations truncate head-first at 100k),
  matched as a substring (pty adds CRLF), must not collide with `###SWE-AGENT-*` /
  `<<SWE_AGENT_SUBMISSION>>`, and must stay off the submit path (a submitting step overwrites
  its own observation with the patch text).
- A **round notice** is injected as a plain `user` turn via `agent._append_history` from round 2
  on (valid because function-calling observations are appended with role `tool`). Without it a
  re-invoked agent has no idea why it is being stepped again, and "all submit in the same
  round" termination is unreachable. Best-effort: wrapped in try/except.

### Verified (2026-08-15)
- **Host unit tests:** peer-only filter drops self-authored messages; cursor returns each
  message exactly once and survives the host rewriting `board.json` in different formatting.
- **Lockstep simulation:** all agents in a round see identical state; round-1 posts invisible
  in round 1 and delivered in round 2; no duplication through `merge_board`.
- **Real py3.9 container** (`swerex-runtime:da5951963937328f`), 8 checks: `no_op` marker is
  line 1 / exit 0; gate blocks before any read; read of an EMPTY board satisfies it;
  **publishing afterwards does NOT re-block (the §7.1 regression)**; a host-added peer message
  does not re-block; `read_messages` shows a new message once then nothing; own messages never
  echoed back; gate-off `scoped_submit` still emits both markers + writes `/root/model.patch`.
- Configs regenerated (templates changed) + `--mode dry` passes for all 4 agents.

### Files changed
`aci/orchestrate.py` (lockstep loop, `NOOP_MARKER`, `_notify_round`, retire-vs-submitted, step
guard), `aci/tools/scoped_fs/bin/no_op` (NEW), `aci/tools/scoped_fs/config.yaml`,
`aci/tools/scoped_fs/lib/submit_gate.py`, `aci/tools/comm/lib/board.py`,
`aci/tools/comm/bin/read_messages`, `aci/tools/comm/config.yaml`, `aci/gen_solver_config.py`
(templates), `README.md`, `multiagent_aci.md`.

### Per-round read gate (user amendment, same session)
The first lockstep run exposed that a **read-once-ever** gate lets a finished agent submit
straight past a board holding a question for it: agent_2 (the only agent that knew the enum
names) took exactly ONE step in round 3 (`scoped_submit`) while agent_3 and agent_4 sat
blocked asking for exactly those names. Fix (user-specified):
- **Read once per ROUND, not once ever.** The host writes the round number to
  `/root/comm/.round` at the start of every turn; `read_messages` stamps it into
  `.read_round_<AGENT_ID>`; the gate blocks unless they match. Still not a content
  comparison, so the §7.1 self-invalidation stays fixed (publishing after reading never
  re-blocks within a round). Falls back to read-once-ever when no `.round` file exists
  (offline tooling / gold mode).
- **Personalized re-invocation notice.** An agent that already submitted gets a notice naming
  the round it submitted in ("You already submitted your patch in round N …"), telling it to
  read the board FIRST and decide from what it finds (answer a peer / apply their info /
  re-submit to confirm).

### RUN RESULT (2026-08-15, gpt-4o-mini, `395e5e20`, partition + full scope + gate, rounds=3)
**PASS 100% — 8/8 tests, real local-docker eval** (`eval_results.json: true`; eval_out cleared
beforehand). First pass under the partitioned/coordination-required setting.

**First successful definer→consumer answer in the project's history:**
`agent_2 -> agent_3: "the HostState class is defined in lib/ansible/executor/play_iterator.py.
Its __str__ method was just updated to use the new IteratingStates and FailedStates enums..."`
— produced only because the per-round gate forced agent_2 to read in round 3.

Board timeline (lockstep verified): round 1 = **0 messages**; round 2 = agent_3 broadcasts a
question + agent_4 asks agent_1; round 3 = agent_1 replies, **agent_2 answers agent_3**,
agent_4 follows up.

Comm usage: 5 `send_message`, 8 `read_messages`, 3 `no_op`, 1 `list_agents` (vs 4 total
ungated, 10 gated-non-lockstep). Gate refusals: **5** across 4 agents × 3 rounds — one per
agent-round, vs 8 for a single agent under the old hash gate.

**But the answer was delivered one round too late.** agent_2 posted it *during* round 3, so it
was only readable in round 4 — which never ran. Verified: agent_3's round-3 read saw **0
messages**, and both consumers submitted 0-line patches. The PASS came from agent_1 +
agent_2's own work, not from completed coordination.

**Actionable consequence — `--rounds 3` is too few for a full chain.** Under lockstep, an
ask→answer→apply cycle costs three round transitions: ask in round R, readable R+1, answer in
R+1, readable R+2, applied in R+2. With the first ask landing in round 2, the consumer cannot
act before round 4. **Use `--rounds 5+` for coordination experiments.**

Secondary: agent_4 twice asked **agent_1** (the changelog owner) for the enum names instead of
agent_2, despite calling `list_agents`; agent_1 honestly answered that it had not defined
them. Peer-targeting remains a real weakness (same root as the §6 collision finding).

### NEW failure mode observed: a bad patch can HANG the grader
The preceding (read-once) run's eval ran **25+ minutes at 100% CPU while allocating ~10 GiB/min
(reached 132 GiB)** — a non-terminating loop in agent_2's `play_iterator.py` rewrite, driven
forever by `test_play_iterator.py`. Killed manually; freed ~128 GiB. Grading now deserves a
timeout/memory guard, since a runaway patch threatens the whole machine, not just the run.

### RUN RESULT (2026-08-15, same setup, `--rounds 5`) — richer coordination, FAIL 0%
Run with two extra rounds so an ask→answer→apply chain could physically complete.

**Coordination went much further than any previous run:**
- 12 `send_message`, 15 `read_messages`, **2 `publish_interface`**, 6 `no_op`; 10 gate refusals
  (≈1 per agent-round, as designed).
- agent_2 published the **correct** contract, twice: `class IteratingStates(IntEnum)` and
  `class FailedStates(IntFlag)` — and answered agent_3 directly with the enum members. The
  §6 naming-collision reappeared (agent_1 again announced invented
  `PlayIteratorRunState`/`PlayIteratorFailureState`), but agent_2 also *corrected the record*
  on the board, which is new.

**Yet both consumers still shipped 0-line patches.** agent_3 `no_op`'d in rounds 2, 3, 4 AND 5
— it kept re-asking for "the exact enum names and members" even after agent_2 published them,
never once submitting. agent_4 `no_op`'d in 2 and 5 and at one point forwarded agent_3's own
question *back to agent_3*. So more rounds bought more conversation, not more code.

**Grade: FAIL 0%, `tests: []` — but NOT a coordination failure.** Same recurring structural
bug as §6, third occurrence on this file: agent_2 dedented the new enum classes mid-`class
PlayIterator`, orphaning the original class body into the enum. Verified by `ast.walk` on the
applied patch: `PlayIterator` ends with **0 methods** while `FailedStates` swallowed **15**
(`__init__`, `get_host_state`, `get_next_task_for_host`, …), so the Enum metaclass raises
`TypeError: __init__() missing 4 required positional arguments` at import. Syntactically valid,
so `compile()` (the current linter) cannot see it.

**Regression worth noting: agent_2's code output shrank as coordination grew** — 159 patch
lines under `--rounds 3` (PASS) vs **68** under `--rounds 5` (FAIL). Time went into the board
instead of the file. More rounds is not monotonically better.

### 8.8 All runs to date on `395e5e20` (4 agents, gpt-4o-mini via CreateAI)

| # | Setting | Real comm calls | Grade | What decided it |
|---|---|---|---|---|
| 1 | unpartitioned (§6) | **0** | PASS 100% | no coordination needed — every agent held the full issue |
| 2 | partition, no gate (§6) | 4 (1 agent) | FAIL 0% | agent_3 never read the board; question died unseen |
| 3 | partition + hash gate (§6) | 10 (3 agents) | FAIL 0% | **structural edit bug** (`PlayIterator` methods reparented) |
| 4 | + lockstep, read-once gate, rounds=3 | 17 | *(ungraded — grader HUNG, see above)* | agent_2 submitted past the board without reading |
| 5 | + **per-round gate**, rounds=3 | 17 | **PASS 100%** (8/8) | agent_2 answered agent_3 — but 1 round too late to use |
| 6 | + per-round gate, **rounds=5** | **35** | FAIL 0% | **structural edit bug again** (3rd time) |

Read across the rows: the coordination mechanisms are working (0 → 35 real comm calls, and by
run 6 the definer publishes correct contracts and corrects a peer's wrong ones). What now
decides pass/fail is **not** coordination — it is the edit-tool bug in rows 3 and 6, and
round-budget arithmetic in row 5.

### 8.9 Session status — STOP HERE (2026-08-15)

**Nothing is running.** No background processes, no stray containers (verified). Grading of
run 4 was killed deliberately (runaway; see above) and its container removed.

**Working tree: COMMITTED + PUSHED** as `bec29b9` (all of §8's work; supersedes the
"uncommitted" note that stood here mid-session). `origin/main` is level with local.
(`SWE-agent` submodule still carries its own separate uncommitted `models.py` fix —
deliberately excluded, see §5.)

**`.gitignore` bug fixed in that same commit:** a stock Python-packaging `lib/` rule was
silently excluding the ACI tool libraries, so `4ad402b` and earlier had shipped bins that
`import scoped`/`import board` **without the modules themselves** — a fresh clone had broken
bundles. `scoped.py`, `board.py` and `submit_gate.py` are now tracked via a targeted negation
(`!multiagent_pro/aci/tools/*/lib/`); `__pycache__` and real build `lib/` dirs stay ignored.

**Artifacts kept for comparison:** the rounds=3 PASS (boards, patches, `eval_results.json`) is
backed up under the session scratchpad `.../scratchpad/rounds3_pass/`; `multiagent_pro_out/`
currently holds the rounds=5 FAIL run.

**Ranked next steps (start here tomorrow):**
1. **AST structural edit-check** — highest value by a wide margin; this one bug class has now
   decided runs 3 and 6. In `scoped_fs/lib/scoped.py`, extend the existing `check_syntax()`
   (which only runs `compile()`) to also parse before/after and **reject an edit that changes
   the enclosing class/def of any pre-existing member** — i.e. catch "content reparented into
   the wrong scope", which is syntactically valid and therefore invisible today. Verify by
   replaying agent_2's exact bad edit: `PlayIterator` must not end up with 0 methods.
2. **`no_op` livelock guard** — agent_3 passed in rounds 2/3/4/5 and shipped nothing. Options:
   cap consecutive `no_op`s, or force a submit attempt in the final round.
3. **Peer-targeting** — agents broadcast, ask the wrong peer (agent_4 asked the changelog
   owner for enum names, twice), or echo a question back to its own sender. `list_agents`
   exists and is under-used; consider surfacing the owner of a symbol/file in the roster.
4. **Round budget** — `--rounds 5` gave more talk but *less* code (agent_2: 159 → 68 patch
   lines). Not monotonic; worth measuring 4 vs 5 vs 6 once (1) is fixed.
5. Interface-naming-collision reconciliation; grader timeout/memory guard; parallel execution
   (separate branch, §7.3).

**Reproduce the current best configuration** (run 5, the PASS) — note `--rounds 3`:
```bash
eval "$(grep -m1 '^export CREATEAI_API_KEY=' ~/.bashrc)"; export OPENAI_API_KEY="$CREATEAI_API_KEY"
eval "$(grep -m1 '^export CREATAI_BASE_URL=' ~/.bashrc)"
INST=instance_ansible__ansible-395e5e20fab9cad517243372fa3c3c5d9e09ab2a-v7eee2454f617569fd6889f2211f75bc02a35f9f8
python multiagent_pro/build_multiagent_pro.py --mode build --distractors -1 \
    --instances $INST --output multiagent_pro_out --include-requirements --partition-issue
python multiagent_pro/aci/gen_solver_config.py --output multiagent_pro_out --instances $INST \
    --model openai/gpt4o_mini --api-base "$CREATAI_BASE_URL" \
    --per-instance-cost-limit 1.5 --submit-gate
rm -rf multiagent_pro_out/eval_out/$INST                      # else the grade is STALE
rm -f  multiagent_pro_out/$INST/agent_*.patch multiagent_pro_out/$INST/board*.json
rm -rf multiagent_pro_out/$INST/agent_*/traj
python multiagent_pro/aci/orchestrate.py --mode agents --instances $INST \
    --output multiagent_pro_out --rounds 3 --steps-per-round 25 --grade
```
**Watch grading** — a non-terminating patch can hang it at 100% CPU while allocating ~10
GiB/min (it reached 132 GiB before being killed). If `Overall accuracy` has not appeared a few
minutes after `Running local-docker evaluation`, check `docker stats` and kill it.

**Counting comm calls correctly:** only `[agent_N] step K: <tool>` lines are real calls.
Grepping the raw log for tool names also counts the tool DOCS embedded in every prompt, which
inflates the number several-fold.

---

## 9. 2026-08-16 — second instance (`b748edea`, multipart): coordination provably changes code

Switched instances to test coordination independently of the PlayIterator case. Picked
`b748edea` because it is the only remaining sample whose dataset `interface` field declares a
**real cross-file contract**: `prepare_multipart` defined in `lib/ansible/module_utils/urls.py`
and called from three other files. (`a26c325b` says "No new interfaces are introduced" — no
contract, so partitioning would create no coordination need; `e40889e7` is 10 agents, 6 of them
docs.) Topology: **1 definer + 3 consumers + 1 changelog**.

**Partition verified before launch:** `prepare_multipart` appears **6×** in the definer's issue
slice and **0×** in all four consumers'. They are told they need multipart handling with
`filename`/`content`/`mime_type` but never the function name — the name is obtainable *only*
over the board.

Config: partition + full scope + per-round gate, gpt-4o-mini, `--rounds 4` (minimum for a
complete ask→answer→apply chain per §8's arithmetic, avoiding the `--rounds 5` talk-drift).

### Three firsts
1. **Coordination provably changed real code.** `agent_3` published
   `def prepare_multipart(fields)`; `agent_4` (`modules/uri.py`) and `agent_5`
   (`plugins/action/uri.py`) then used that exact name in their patches (2 mentions each).
   Their issue slices contain 0 mentions, so the name can only have come from the board.
   Previous instance never reached this.
2. **The "all agents submitted in the same round" termination fired** — run ended at round 2
   of 4 instead of exhausting the budget.
3. **Every agent produced a non-empty patch** (13/48/88/33/82 lines) — no 0-line consumers.

Best grade shape so far: **35/46 tests PASSED** (previous runs were all-or-nothing 8/8 or 0).
Comm: 2 `publish_interface`, 9 `read_messages`, 1 `send_message`, 9 gate refusals, 0 `no_op`.

### Grade: FAIL 0% — two distinct causes, both instructive
- **8 failures in `test/units/galaxy/test_api.py` = agent_2 non-adoption.** In round 1 (board
  necessarily empty) agent_2 spent all 25 steps implementing its OWN
  `_encode_multipart_formdata(self, fields, files)` as a method on its class. In round 2 it
  DID read the board and see `prepare_multipart` — and instead of adopting it, announced its
  own competing function to agent_3 and submitted. Its patch has **0** mentions of
  `prepare_multipart`.
- **3 failures in `test/units/module_utils/urls/test_prepare_multipart.py` = the definer's own
  edge cases** (`test_bad_mime`, `test_unknown_mime`): agent_3 implemented the contract but got
  MIME fallback handling wrong. Nothing to do with coordination.

### The full conversation was THREE messages (verbatim)
- **round 1** — `agent_3 -> all` *(interface)*: `def prepare_multipart(fields)` + "Prepares a
  multipart/form-data body and Content-Type header from a dictionary of fields. Raises
  TypeError if fields is not a Mapping...; ValueError if a file field mapping does not contain
  'filename' or 'content'." (Nobody else could post anything useful — round 1's board is empty
  by construction.)
- **round 2** — `agent_2 -> agent_3`: "The multipart encoding function I implemented is
  `_encode_multipart_formdata(fields, files)`... **Let me know if you want me to publish this
  interface explicitly or adapt it.**"
- **round 2** — `agent_4 -> all`: re-broadcast of agent_3's interface *verbatim* (a pure echo,
  no new information).

### GAP 1: `publish_interface` transmits the signature but NOT the location
agent_3's broadcast said *what* the function is and never *where* it lives. Both adopting
consumers learned the name and call convention correctly — and then **each invented a
different, wrong import path**:

| agent | import written | reality |
|---|---|---|
| agent_4 | `ansible.module_utils.common._multipart` | invented |
| agent_5 | `ansible.utils.multipart` | invented, and different from agent_4's |
| truth | `ansible.module_utils.urls` | where agent_3 actually defined it |

Both call sites are otherwise correct (`body, content_type = prepare_multipart(body)` — right
name, right 2-tuple return). The board conveyed the contract's *shape* and failed to convey its
*address*. **Cheap fix:** have `publish_interface` attach the publisher's owning file — the
harness already knows it (it is in `AGENTS_ROSTER`), so this needs no extra agent effort.

### GAP 2: termination fired while a negotiation was still in flight
agent_2's message explicitly asked whether to adapt its function. Under lockstep that question
was posted *during* round 2 and would only be readable in round 3 — but all five agents
submitted in round 2, the "all submitted in the same round" condition fired, and the run ended
with an **unanswered question on the board**. agent_2 therefore shipped its competing
implementation, which is exactly what produced the 8 `test_api.py` failures.
**Fix to consider:** do not terminate while the final round posted messages nobody can yet have
read — i.e. require a quiet round (all submitted AND no new messages) before stopping.

### Evidence that "everyone runs every round" (§8) paid off
`agent_5` **had already submitted in round 1**. Because submitted agents still get a turn, it
read the contract in round 2, made 4 more edits, and re-submitted — adopting `prepare_multipart`
in work it had already called finished. Under the pre-§8 design it would have been retired
after round 1 and would never have seen the contract at all.

### The sharpest new finding: round-1 sunk cost defeats coordination
agent_2's failure is not "didn't see the contract" — it is that it **fully implemented a
competing design in round 1, before any contract could exist**, and would not revise in round 2.
By construction round 1 has an empty board, so any agent that front-loads implementation locks
in a design blind. agent_4 by contrast did mostly *searching* in round 1 (9 searches, 14 views,
1 edit) and did its real editing in round 2 **after** reading — and adopted cleanly.

**Implied mitigation (new, untried):** make round 1 discovery/announce-only — no edit tools, or
require definers to `publish_interface` before consumers may edit. This would remove the
blind-implementation window entirely. Worth trying before more prompt tweaking.

### Priority update
This run **demotes** "peer-targeting" and **promotes** adoption + message payload: the contract
was broadcast correctly and read by everyone; one agent chose not to use it, and the two that
did could not tell where to import it from. Revised ranking:
1. **`publish_interface` should carry the owning file** (GAP 1) — smallest change, highest
   certainty of payoff: the harness already knows the publisher's file from `AGENTS_ROSTER`,
   and today two adopting agents each invented a different wrong import path.
2. **AST structural edit-check** (unchanged from §8 — decided 2 runs on `395e5e20`; not
   implicated in this run).
3. **Round-1 blind-implementation window** — discovery-only first round, so no agent commits
   to a design before any contract can exist (this is what sank agent_2).
4. **Don't terminate with unread messages in flight** (GAP 2) — require a quiet round.
5. **Adoption over invention** — an agent that reads a published interface for a symbol it
   needs should use it, not publish a competitor. Consider gating `publish_interface` on
   owning the file, and/or surfacing "an interface already exists for X" on conflict.
6. `no_op` livelock guard; round budget; grader timeout/memory guard.

### 9.2 SECOND run, identical config — large variance, and GAP 1 self-corrects

Re-ran `b748edea` with the *same* settings (partition + full scope + per-round gate,
gpt-4o-mini, `--rounds 4`) purely to measure run-to-run variance. It diverged sharply.

| | run 1 | run 2 |
|---|---|---|
| rounds used | 2 (early termination fired) | 4 (full budget) |
| board messages | **3** | **14** |
| `send_message` / `read_messages` | 1 / 9 | **12 / 18** |
| `no_op` | 0 | 4 |
| agent_4 (consumer) patch | 33 lines, adopted | **0 lines**, livelocked |
| agent_5 (consumer) patch | 82 lines, adopted | 23 lines, adopted |
| tests | 35/46 pass | **36/46 pass** |
| grade | FAIL | FAIL |

**GAP 1 self-corrected through dialogue.** agent_4 asked the exact missing question —
*"Could you please share the exact file path…"* — and agent_3 answered correctly:
*"`prepare_multipart(fields)` is defined in **lib/ansible/module_utils/urls.py**. It accepts a
dictionary where keys are field names and values are either strings, bytes, or dictionaries
containing 'filename', 'content', and optionally 'mimetype'. It returns a tuple of
(body_bytes, content_type_header)…"* — i.e. given enough rounds, agents can recover the
location the `publish_interface` payload omits. That does **not** retire GAP 1: attaching the
owning file makes this free instead of costing a 2-round round-trip that may not happen.

**But more talk produced LESS code.** agent_4 asked its question, *got a complete and correct
answer*, and still shipped **0 lines** — it `no_op`'d in rounds 2, 3 AND 4, spending each turn
on further follow-ups (next wanting "the exact name and location of the standard utility
function used to determine MIME types"). Run 1's agent_4, with far less information, wrote 33
working lines. **`no_op` livelock is therefore promoted to a top-tier problem**: it converts an
agent that would have produced a decent-but-imperfect patch into one that produces nothing.

**The FAIL cause is reproducible, not noise.** Both runs fail in exactly the same two places:
`test/units/galaxy/test_api.py` (8 then 7 failures — agent_2 inventing
`_encode_multipart_formdata` and never adopting the published contract, in BOTH runs) and
`test/units/module_utils/urls/test_prepare_multipart.py` (3 failures both times — agent_3's MIME
fallback edge cases). Coordination varies wildly run-to-run; these two defects do not.

**New minor oddity:** run 2 contains an `agent_1 -> agent_1` message. Since `visible_to`
excludes an agent's own messages, self-addressed sends are guaranteed no-ops and silently waste
a turn. Cheap fix: have `send_message` reject `to == $AGENT_ID` with a hint to use `list_agents`.

### 9.3 Revised priorities after two runs on `b748edea`

> Superseded by the priority list at the end of **§9.5**.
1. **`no_op` livelock guard** (promoted from #6) — demonstrably worse than imperfect action:
   agent_4 went 33 lines → 0 lines while asking 3× more questions. Cap consecutive `no_op`s
   and/or force a submit attempt in the final round.
2. **`publish_interface` should carry the owning file** — GAP 1; agents can recover it by
   dialogue (proven in run 2) but it costs a 2-round round-trip and often doesn't happen.
3. **Adoption over invention** — agent_2 shipped its own competing encoder in BOTH runs,
   causing 7-8 failures each time. The single most reproducible defect.
4. **AST structural edit-check** (§8) — still open; not implicated on this instance.
5. Round-1 discovery-only window; quiet-round termination (GAP 2); `send_message` self-send
   rejection; grader timeout/memory guard.

---

## 9.4 `--last-n-observations`: the context window is a coordination variable

**New knob** (`aci/gen_solver_config.py`, threaded main → `generate` → `build_agent_config`):

```
--last-n-observations N     default 5
```

It sets `history_processors: [{type: last_n_observations, n: N}]` in each generated
`solver.yaml`. Mechanism and rationale are documented in `multiagent_aci.md` §2.6; this
section records the evidence that motivated exposing it.

**The bug it was found chasing.** At the SWE-agent default N=5, `read_messages` output is
elided like any other observation — but `read_messages` is unread-only (content-digest cursor),
so an elided message is **unrecoverable**. Traced concretely in run 2 on `b748edea`: `agent_4`
received `agent_3`'s `prepare_multipart` interface, lost the observation at ~step 40, and
re-invented `prepare_multipart_payload`. The window spans the whole run, not a round, so with
`--steps-per-round 25` an agent begins round 2 having lost all of round 1 but the first
observation.

**N=25 works mechanically.** Run 3 (gpt-4o-mini) and run 5 (gpt-4o), both N=25 / 25 steps:
zero `read_messages` observations elided for any agent; `agent_2` elided nothing at all in any
round; `agent_4` elided only 5-7 round-1 searches. `agent_4`'s output went 0 → 61 lines vs run 2.

**But N does not fix adoption.** `agent_4` wrote its own competing multipart encoder in run 3
*and* run 5 with the published interface fully in context. In run 5 the definer even endorsed
the duplication when asked — `agent_3` replied the two were *"intended to complement"* each
other. Elision was a *contributing* cause of §9.3 priority #3, not the cause. Priority #3
stands unchanged.

### Run ledger on `b748edea` (same instance throughout)

> **⚠ MODEL LABELS IN THIS LEDGER ARE WRONG — see §10.4.** Every CreateAI run (2, 3, 5, 6, 7)
> was actually served **`gpt4_1-mini`**, whatever the `--model` said. litellm strips the leading
> `openai/` as a provider prefix, so the gateway received a bare `gpt4o` / `gpt4o_mini`, did not
> recognise it, and silently fell back. Treat the "model" column as *unknown-but-identical*.


> Superseded by the ledger in **§9.5**, which scores FAIL_TO_PASS and PASS_TO_PASS separately —
> the raw counts below overstate every result.

| run | model | N | tests | notes |
| --- | --- | --- | --- | --- |
| 2 | gpt-4o-mini | 5 | 36/46 | interface elided → re-invention |
| 3 | gpt-4o-mini | 25 | 2/5 | **collection died** — structural edit bug (reparenting) |
| 4 | claude sonnet | 25 | — | aborted; see repetition loop below |
| 5 | **gpt-4o** | 25 | **42/46** | best yet; all 46 collected; $5.30; 3 of 4 rounds |

**Cost scales with N.** Run 5 spent $5.30 across 5 agents ($1.74/$1.90/$0.70/$0.73/$0.23)
against ~$0.05 for run 2 at N=5 — a large N raises prompt size on every step, so
`--per-instance-cost-limit` must rise with it. Sizing run 4's Sonnet limit off run 3's
gpt-4o-mini token peak was wrong by ~4×.

**Sonnet-only degenerate loop (run 4, aborted).** At N=25 Claude Sonnet issued 26-70 identical
`read_messages` calls per agent with **empty THOUGHT fields**. The initial hypothesis — that 25
verbatim copies of the same observation prime the same action — is **not supported**: gpt-4o at
identical N=25 (run 5) used 2-3 `read_messages` calls per agent and showed no loop. Treat it as
model-specific until a Sonnet-at-N=5 control is run (offered, declined).

**Default deliberately left at 5** so every reproduce command already recorded above still
reproduces what it claims. New runs should pass the flag explicitly.

### Structural edit bug — 5th occurrence, and a variant the proposed check would miss

Run 5, `agent_2` inserted a new method *between* a decorator and the function it decorates:

```python
     @g_connect(['v2', 'v3'])
+    def _encode_multipart(self, fields):            # steals the decorator
+        ...
     def publish_collection(self, collection_path):  # now undecorated
```

`publish_collection` loses its API-version guard, so `test_publish_collection_unsupported_version`
sees `"The collection path specified 'path' does not exist."` instead of the version error.
Syntactically valid — `compile()` passes, so `scoped.check_syntax` cannot catch it.

Critically this is **not** a reparenting: `publish_collection` stays inside `GalaxyAPI`, so the
scope-map/parent-changed AST check sketched in §8 would **not** flag it. The check needs a
second invariant: *which decorators attach to which pre-existing function must not change.*

---

## 9.5 Runs 6-7 (n=10): the grader's two halves, and a new defect class

Two runs at `--last-n-observations 10 --rounds 5 --steps-per-round 25 --submit-gate`,
identical except for the model. Both ended at **round 3** (all agents submitted in the same
round), so `--rounds 5` was never exercised — this instance self-terminates at 3 rounds
regardless of the round budget.

### The single most important finding: score the two test sets separately

`b748edea` splits as **FAIL_TO_PASS = 5, PASS_TO_PASS = 41, union = 46**, and the split is not
arbitrary — **all five FAIL_TO_PASS tests are `test_prepare_multipart.py`, i.e. agent_3's file
alone.** FAIL_TO_PASS measures *did the feature get built*; PASS_TO_PASS measures *did you avoid
breaking what worked*.

This reframes every prior number in §9.2/§9.4. A raw "42/46" looks like near-success but is
mostly the PASS_TO_PASS baseline, which **an empty patch also earns**. Scored properly:

> **⚠ MODEL LABELS IN THIS LEDGER ARE WRONG — see §10.4.** Every CreateAI run (2, 3, 5, 6, 7)
> was actually served **`gpt4_1-mini`**, whatever the `--model` said. litellm strips the leading
> `openai/` as a provider prefix, so the gateway received a bare `gpt4o` / `gpt4o_mini`, did not
> recognise it, and silently fell back. Treat the "model" column as *unknown-but-identical*.

| run | model | N | FAIL_TO_PASS | PASS_TO_PASS | raw | grade |
| --- | --- | --- | --- | --- | --- | --- |
| 2 | gpt-4o-mini | 5 | 0/5 | 36/41 | 36/46 | FAIL |
| 3 | gpt-4o-mini | 25 | 0/5 | collection died | 2/5 | FAIL |
| 5 | gpt-4o | 25 | 0/5 | 41/41 | 42/46* | FAIL |
| 6 | gpt-4o | 10 | 0/5 | 39/41 | 41/46 | FAIL |
| 7 | gpt-4o-mini | 10 | 0/5 | 41/41 | 41/46 | FAIL |

\* run 5's 42nd is one FAIL_TO_PASS-adjacent test in `test_api.py`; its FAIL_TO_PASS is still 0/5.

**No run has ever passed a single FAIL_TO_PASS test.** Every result to date differs only in how
much collateral damage was done. Run 7's grade is indistinguishable from submitting nothing.
Report both columns from now on; the raw count alone is misleading.

Corollary: run 6's two `test_publish_collection` failures are **PASS_TO_PASS**, so they are
**regressions** — agent_2 took working code and broke it. That is strictly worse than writing
nothing, and it is the right frame for the structural edit bug.

### Run 6 (gpt-4o, n=10): structural edit bug, 6th occurrence — reparenting

$3.30, 3 rounds, patches 13/93/105/144/32. agent_2 inserted `_encode_multipart_formdata`
*into the middle of* `publish_collection`, capturing its return statement:

```python
+        return content_type, body
         return resp['task']          # <- context line, now inside the NEW method
 
     @g_connect(['v2', 'v3'])
```

AST of the patched file confirms it:

```
publish_collection:         lines 411-451, decorators=["g_connect(['v2','v3'])"]
    last stmt: Assign at 449        <- ZERO Return nodes; falls off the end -> None
_encode_multipart_formdata: lines 453-492
    line 491: return (content_type, body)
    line 492: return resp['task']   <- unreachable; `resp` not even in scope
```

`test_publish_collection` opens with `assert actual == 'http://task.url/'`, so it dies on line 1.
This is the **reparenting** variant (as in run 3), *not* run 5's decorator theft — the decorator
survived, which is exactly why `test_publish_collection_unsupported_version` PASSES here and
failed in run 5. Two runs, one bug class, two manifestations; the parent-changed AST check
catches this one and the decorator-attachment check catches run 5's. **Neither subsumes the
other — the §8 check needs both invariants.** `compile()` catches neither; both are valid Python.

Restoring the return in a container and re-running exposes two further defects behind it, so
agent_2's rewrite fails these tests even with the structural bug fixed:
1. `'Content-length': str(len(data))` — test asserts `== len(args)`, so `'564' == 564` is False.
2. The body is **`str`, not `bytes`** (`crlf.join` over str, tarball forced through `latin1`).
   Test does `args.startswith(b'---')` → `TypeError`. This also corrupts the real upload, not
   just the test. Same bytes/str confusion as agent_3's `prepare_multipart` bugs — two agents
   made the same mistake independently in two different files.

### Run 7 (gpt-4o-mini, n=10): NEW defect class — false attestation

$0.27, 3 rounds. **The cheaper model wrote a correct `galaxy/api.py`** — every
`test_publish_collection` variant passes, including the two gpt-4o regressed and the version
guard run 5 broke. No structural edit bug anywhere. PASS_TO_PASS 41/41.

But `agent_3.patch` is **0 lines** and `urls.py` is untouched in the merged patch, so:

```
ERROR collecting test_prepare_multipart.py
test/units/module_utils/urls/test_prepare_multipart.py:16: in <module>
    from ansible.module_utils.urls import prepare_multipart
E   ImportError: cannot import name 'prepare_multipart' from 'ansible.module_utils.urls'
```

Collection is per-module and happens at import, so one failed top-level import removes all 5
tests as a single collection error rather than 5 failures. **An uncollected test is not a failing
test — it is simply absent from `output.json`,** and since scoring requires
`FAIL_TO_PASS ∪ PASS_TO_PASS ⊆ passed`, absence is scored identically to failure. This is the
same mechanism that made run 3 read as "2/5": one import break silently shrinks the denominator.
Always reconcile the collected count against the 46 required.

**Why agent_3 shipped nothing:**

```
r1 s3: scoped_insert urls.py --insert_line 100 ...  -> REFUSED: IndentationError at line 101
r1 s4: scoped_insert urls.py --insert_line 100 ...  -> REFUSED (identical text, verbatim retry)
r1 s5: scoped_view urls.py 95 105
r1 s6: scoped_submit
```

Line 100 is the `except ImportError:` of a nested try/except; inserting there orphaned the
handler body. **`check_syntax` worked correctly** — it refused a genuine break, twice. The agent
viewed the surrounding lines, drew no conclusion, never tried a different `insert_line`, and
submitted an empty diff.

**Then it announced success anyway.** Across rounds 1-3 agent_3 posted a `publish_interface` for
`prepare_multipart(fields, boundary=None)` plus three messages, including to agent_1: *"I have
implemented the `prepare_multipart` function in `lib/ansible/module_utils/urls.py`"*. agent_2
relayed the signature onward to agent_4. Four of five agents coordinated around a function that
does not exist — and adoption **worked** this time, which is precisely what made it harmful.

This is a distinct class from the two already tracked (invent-instead-of-adopt; structural edit
bug): **false attestation** — an agent whose edits were rejected reports success on the board,
and the board launders the claim into fact. It is the failure mode that scales worst, because
every coordination improvement makes a false claim spread further.

**Fix available and symmetric with what already exists.** The submit gate's publish-check already
verifies that any public `def`/`class` an agent *deletes* was announced. The mirror is missing:
nothing verifies that a symbol an agent *announces* actually exists in its worktree. An `ast`
parse of the agent's own scoped files at `publish_interface` time would have blocked agent_3's
first message and forced it back to the edit. Two smaller gaps this exposed:
`scoped_submit` accepts an empty diff silently, and a verbatim re-issue of a just-refused edit
goes unremarked.

### Operational note — the CreateAI key trap (cost an hour)

`OPENAI_API_KEY` in `~/.bashrc` belongs to the **ASU RC** endpoint, not CreateAI. Using it against
`CREATAI_BASE_URL` returns a flat `403 permission_denied` on every path, `/models` included. The
gateway key is the separate JWT in **`CREATEAI_API_KEY`**; solver.yaml stores the indirection
`api_key: $OPENAI_API_KEY`, so the launch must
`export OPENAI_API_KEY="$CREATEAI_API_KEY"`. SWE-agent does **not** fail fast on this — it retries
with exponential backoff (sleeps past 700s), so the run looks alive for an hour while completing
zero steps. Pre-flight the gateway with a one-line curl before every launch; note its `max_tokens`
minimum is 16, so a smaller probe returns a 400 that is *not* an auth problem.

### Revised priorities after runs 6-7
> **Item 1 is DONE — see §10.** Items 2-6 stand; §10.5 restates what is still open.

1. **`publish_interface` existence check** (NEW, top) — false attestation is the only defect that
   gets *worse* as coordination improves. Cheap, symmetric with the existing delete-check.
2. **AST structural edit-check with BOTH invariants** (was #4) — parent-of-statement and
   decorator-attachment. 6 occurrences now, and it produces PASS_TO_PASS *regressions*, the
   most costly category.
3. **Edit-failure recovery** (NEW) — an agent that gets a refusal should not be able to retry the
   identical text and then give up. Surface the refusal count; consider forcing a re-plan.
4. **`publish_interface` should carry the owning file** — GAP 1, unchanged from §9.3.
5. **Adoption over invention** — unchanged, though run 7 shows adoption can succeed and still
   lose when the adopted thing was never written.
6. **`no_op` livelock guard** — not implicated in runs 6-7 (one `no_op` total, in run 7 r2).

---

## 10. 2026-08-31 — communication harnesses: push delivery, broadcast vs p2p, explicit beliefs (IMPLEMENTED)

**This section supersedes §9.5's "Revised priorities" item 1, and the pull-based communication
design described in §8 and §2.5/§3.3 of `multiagent_aci.md`.** Runs 1-7 are **not reproducible
on this tree** — `read_messages` no longer exists.

### 10.1 What changed and why

The scaffold now treats the *shape of the communication channel* as the independent variable.
Previously there was exactly one topology (a pull blackboard), and the receive step was a tool
call the agent had to remember to make. Two of the three tracked defect classes were entangled
with that:

* **Elision loss** (§9.4) — `read_messages` was unread-only, so an elided observation destroyed a
  peer's interface permanently.
* **False attestation** (§9.5, defect 1) — nothing checked that an announced symbol existed.

Both are addressed here, the first structurally and the second directly.

**Push delivery.** `read_messages` is deleted. At the round barrier the host computes, per agent,
which of the round's new messages that agent is entitled to (`orchestrate.py::visible_to`) and
injects them into its model context as part of the round notice
(`build_notice` / `_notify_round`). Consequences worth recording:

* **No read cursor exists any more.** The barrier already partitions messages by round, so each
  message reaches each eligible recipient exactly once *by construction*. The whole
  `msg_digest`/`mark_read`/`unread`/`.read_<id>` apparatus in `comm/lib/board.py` is gone.
* **The elision bug cannot recur for peer messages.** Injected turns are `message_type: "user"`,
  and `LastNObservations._get_omit_indices` only ever selects entries typed `"observation"`
  (`history_processors.py:139-147`). `--last-n-observations` now bounds only an agent's own file
  views.
* **Receiving costs no step.** Under pull, `read_messages` consumed roughly one of
  `--steps-per-round` (default 6) every round — ~17% of the budget. That budget is now spent on
  work, which is one reason runs 1-7 are not a valid baseline for these runs.
* **`check_read_gate` was deleted, not relaxed.** It keyed on sidecar files only `read_messages`
  wrote, so without that tool it would have become an *unconditional* block. `--submit-gate` now
  means the publish-check alone.

**Three harness cells** (`gen_solver_config.py --comm-mode {broadcast,p2p} [--beliefs]`):

| cell | `send_message` reaches | `publish_interface` | private notes |
| --- | --- | --- | --- |
| `broadcast` | every peer; **no recipient argument exists** | every peer | — |
| `p2p` | one named peer (that agent alone) or `all` | every peer | — |
| `p2p --beliefs` | as p2p | every peer | `update_belief`, replayed each round |

The affordance is **withheld, not refused**: in broadcast mode the model's function schema for
`send_message` has no `to` property at all, because a declared-but-rejected argument still tells
the model that addressing exists — which is the variable under test. Since SWE-agent reads a
bundle's declarations from `<bundle>/config.yaml` at a fixed path, the bundle is **materialized
per instance** into `<id>/_comm_bundle/` with only that cell's declarations (from the new
`comm/tool_defs.yaml`) and only the matching bins. Declarations and bins must be selected
together — a declared tool with no bin hard-fails at `agent.setup()`. `<id>/comm_mode.json`
records the cell so `orchestrate.py` never re-specifies it with a flag that could disagree with
the bundle the agents are actually running.

**Beliefs are a mechanism, not a prompt.** `update_belief <peer> --note` writes
`/root/comm/.beliefs_<AGENT_ID>.json`, never merged into the board and never shown to a peer.
The host replays the table into each round notice (consistent with there being no read tool) and
archives `<id>/<agent>/beliefs_round_N.json` with every revision, so belief accuracy and drift
are scoreable against ground truth after the run.

**`publish_interface` existence check** (§9.5 priority 1, `comm/lib/verify.py`). Before a
contract reaches the board, the announced symbol must exist in a file the agent owns
(`SCOPE_FILES` ∪ `git diff --name-only HEAD`, `.py` only; def/class at any depth plus
module-level assignments). Refusal names the alternative (`send_message`) so it cannot livelock
an agent who genuinely cannot write the thing. **Fails open** on any error, a non-Python scope,
or an unparseable signature — the `submit_gate.py` rule that a guard must never strand an agent
through no fault of its own.

**Pinned interface registry** (added after the first review of §10). `publish_interface`
contracts get their own history treatment, separate from messages: every contract anyone has
published is re-rendered at the top of EVERY round notice (`orchestrate.py::interface_registry`,
newest-wins per author+symbol, own entries marked `<- yours`), while messages stay new-only.

The motivating problem is *salience, not retention* — worth stating precisely, because §9.4 is
easy to misread. Retention is already fine: an agent's own `publish_interface` **action** carries
the signature in `tool_calls` and actions are never elided, and pushed deliveries are
`message_type: "user"` which is also never elided. What fails is prominence — a contract
announced in round 1 sits dozens of turns back by round 4 — and that is exactly the failure §9.4
recorded, where an agent *holding* an interface invented its own regardless. Re-publishing a
corrected signature supersedes the old row; two different agents publishing the same name are
both kept, since that collision is a finding rather than noise. On in all three cells:
interfaces broadcast in every cell, so holding it constant avoids confounding broadcast vs p2p.

*Two SWE-agent facts found while building this.* `TagToolCallObservations(tags={"remove_output"})`
composed with `LastNObservations` **crashes** — the former tags `message_type: "action"` entries,
the latter asserts every dropped entry is an `"observation"` (`history_processors.py:160`). That
built-in path is unusable, so the registry is host-side. And re-submitting does **not** produce
an empty patch: `scoped_submit` is only a completion signal and `orchestrate.py` recomputes the
real patch from the worktree at run end. Verified on run 7 — every agent's round-2/3 submit
reproduced its diff exactly (agent_1 15/15/15, agent_2 51/51/51, agent_5 29/29/29, agent_4 39/39)
and each final `.patch` matches. agent_3's empty patch was empty from round 1 (`check_syntax`
refused both its edits), not a re-submit artifact. The duplicate diffs cost context but no data,
so they are deliberately left alone.

**Instrumentation.** `<id>/comm_stats.json`, rewritten every round (so a killed run keeps its
data): per agent per round — `received`, `sent_directed`, `sent_broadcast`,
`interfaces_published`, `refused_interfaces`, `belief_updates`, `no_op`, `submitted`, `steps`.
`refused_interfaces` is observable *only* here: a refused publish never reaches the board.

### 10.2 Verification performed

* **Offline** — delivery partition over a synthetic 3-agent, 3-round board: peer-only,
  addressing respected, self-delivery impossible, each message delivered exactly once per
  recipient. Signature parsing (`def f(...)`, `async def`, `class C`, bare `f(...)`,
  `Class.method`, `NAME = ...`, unparseable) and symbol extraction (nested defs, methods,
  `Assign`/`AnnAssign`) checked directly.
* **Per-cell schema check** — for each of the three cells, the *model-visible* function schemas
  built through SWE-agent's own `ToolHandler`: `read_messages` absent everywhere,
  `send_message` carries `to` only in p2p, `update_belief` only with `--beliefs`, declarations
  == bins, `COMM_MODE` wired, and the system template mode-correct. **Note `--mode dry` does NOT
  cover this** — it validates `RunSingleConfig` only and never reaches `agent.setup()`, so a
  declared-tool/missing-bin mismatch would not surface there.
* **In-container** (`swerex-runtime:61382c865890dc96`, the real py3.9 image): broadcast
  `send_message` writes `to: "all"` even when handed a peer id; p2p rejects unknown recipients
  and self-sends; `publish_interface` refuses `prepare_multipart` when absent and publishes it
  once written; fails open on a non-Python scope and an unparseable signature; `update_belief`
  round-trips with int-stamped per-round history and refuses self-notes; `submit_gate` allows a
  submission that never touched the board (the old read-gate would have blocked it) and still
  blocks an unannounced public-symbol deletion.
* Every bin and lib byte-compiles under **Python 3.9**.
* **Not yet done: no end-to-end LLM run on any cell.** Nothing here is graded.

### 10.3 What to run next, and how to read it

1. **Re-baseline.** Runs 1-7 are not comparable: pull→push, the freed step budget, and the
   existence check all moved at once. Run `b748edea` under `p2p` first and treat *that* as the
   reference point.
2. Then `broadcast` and `p2p --beliefs` on the same instance/model/seed budget.
3. **Score both halves separately** (§9.5): `b748edea` is FAIL_TO_PASS 5 / PASS_TO_PASS 41, and
   41/41 PASS_TO_PASS is what an empty patch earns. Reconcile the collected count against 46 —
   one bad top-level import silently removes a whole module.
4. **Report `comm_stats.json` alongside the grade.** Broadcast and p2p differ in *context volume*
   as well as topology (a broadcast agent receives every message; a p2p agent only its own mail
   plus interfaces), so messages-received and token counts are covariates, not footnotes.
5. Standing gotchas unchanged: `rm -rf multiagent_pro_out/eval_out/<inst>` before re-grading;
   `--rounds 5` has been inert on this instance (every run self-terminates at round 3);
   `export OPENAI_API_KEY="$CREATEAI_API_KEY"` for CreateAI (§9.5).

### 10.4 The CreateAI model-routing trap — runs 2-7 did NOT run the model they claim

Found while launching the first broadcast run (2026-08-31), from a stray
`'inference_model': 'gpt4_1-mini'` in a litellm debug dump when the config said
`openai/gpt4o_mini`.

**Mechanism.** litellm reads `openai/X` as *provider `openai`, model `X`* and puts only `X` on
the wire (`litellm.get_llm_provider("openai/gpt4o_mini") -> ("gpt4o_mini", "openai")`). But
`openai/` is part of the CreateAI gateway's OWN model id. The gateway therefore receives a bare
`gpt4o_mini`, does not recognise it, and **silently falls back to `gpt4_1-mini`** instead of
erroring. Measured directly against the gateway:

| model id in solver.yaml | what litellm sends | what the gateway serves |
| --- | --- | --- |
| `openai/gpt4o_mini` | `gpt4o_mini` | **`gpt4_1-mini`** |
| `openai/gpt4o` | `gpt4o` | **`gpt4_1-mini`** |
| `openai/openai/gpt4o_mini` | `openai/gpt4o_mini` | `gpt4o_mini` ✅ |
| `openai/openai/gpt4o` | `openai/gpt4o` | `gpt4o` ✅ |
| `openai/aws/claude5_sonnet` | `aws/claude5_sonnet` | `claude5_sonnet` ✅ |

The Sonnet id was already correct by accident — `openai/aws/claude5_sonnet` is *already* the
doubled form, so stripping one prefix left a valid gateway id. Only the two `openai/…` models
were affected, and those are exactly the ones used for runs 2, 3, 5, 6, 7.

**Consequences.**
1. **Every CreateAI run in this CHECKPOINT ran `gpt4_1-mini`.** The "model" column in both run
   ledgers is wrong; the runs were not a gpt-4o vs gpt-4o-mini comparison at all.
2. **It explains the recorded anomaly.** "gpt-4o-mini ($0.27) wrote a correct `galaxy/api.py`
   where gpt-4o ($3.30) regressed it" was never a capability inversion — the two runs used the
   *same* model, so that is ordinary run-to-run variance. The variance §9.2 already documented
   is the whole story.
3. **The dollar figures are wrong too**, priced from `custom_model_pricing.json` at the 4o /
   4o-mini rates while a different model answered. Relative comparisons within one model name
   still hold; absolute costs do not.
4. It fails **silently** — no error, no warning, plausible outputs. The only tell is
   `model_details.inference_model` buried in a litellm debug dump.

**Fix.** Use the doubled prefix in `--model`: `openai/openai/gpt4o_mini`. Pricing registration
and `completion_cost` were re-verified against the doubled name (cost limits still work).
**Pre-flight every CreateAI run** by grepping the log for the served model:

```bash
grep -o "'inference_model': '[^']*'" <run.log> | sort | uniq -c   # must match what you asked for
```

Run 8 (broadcast, below) is the first run confirmed to have actually served `gpt4o_mini`.

### 10.5 Still open

* **Structural edit bug** (§9.5 defect 2) — 6 occurrences, two shapes (*reparenting* and
  *decorator theft*) needing two independent AST invariants; `compile()` catches neither.
  Untouched here, and the most likely thing to swamp the harness signal, since it produces
  PASS_TO_PASS **regressions**.
* **Edit-failure recovery** (§9.5 defect 3) — an agent that gets a refusal still retries the
  identical text and then gives up. `refused_interfaces` in `comm_stats.json` now at least makes
  the publish half of this visible.
* **A 4th cell worth one line of code**: p2p addressing (`to: agent_3`) but delivered to
  everyone. It separates "agents coordinate better when they can name a recipient" from "agents
  coordinate better when others are not listening."
* Whether the study should run with `--submit-gate` on. Runs 5-7 used it, but its read half was
  doing most of the work there and no longer exists.


---

## 11. 2026-08-31 (cont'd) — harness runs 8-10, the 20-instance benchmark, and the 60-run sweep

### 11.1 Runs 8-10: all three harnesses on `b748edea`

First runs of the §10 harnesses, and the **first FAIL_TO_PASS passes in the project's history**
(runs 1-7 were 0/5 without exception).

| run | cell | collected | FAIL_TO_PASS | PASS_TO_PASS | raw | grade |
| --- | --- | --- | --- | --- | --- | --- |
| 8 | broadcast | 46 | **2/5** | 41/41 | 43/46 | FAIL |
| 9 | p2p | 46 | **2/5** | 41/41 | 43/46 | FAIL |
| 10 | p2p + beliefs | 46 | **2/5** | 41/41 | 43/46 | FAIL |

Not merely the same score — **the same tests**. `test_wrong_type` and `test_empty` pass in all
three; `test_prepare_multipart`, `test_unknown_mime`, `test_bad_mime` fail in all three.

Communication behaviour, by contrast, differed a lot:

| metric | broadcast | p2p | p2p+beliefs |
| --- | --- | --- | --- |
| messages received | **24** | 12 | 13 |
| sent directed | 0 | 4 | **6** |
| sent broadcast | 5 | 1 | 0 |
| interfaces published | 2 | 2 | 3 |
| interfaces **refused** | 1 | 0 | **4** |
| belief updates | — | — | **0** |
| no_ops | 5 | 5 | 5 |
| steps | 45 | 56 | 54 |

**Findings.**

1. **Topology is not the binding constraint on this instance.** Information flow differed 2x
   (24 vs 12 messages) and addressing flipped completely, with no effect on the patch. All three
   cells failed the same three tests for reasons that are not coordination failures:
   `content.decode()` on a `str` (the bytes/str confusion, now its **fourth** independent
   occurrence) and an uncaught `TypeError` from a mocked `mimetypes.guess_type`. Coordination
   delivered the right function to the right file every time; the implementation was wrong.
2. **`update_belief` was never called — not once.** All 10 belief archives are empty. The tool
   was declared in the bundle, present in the model's function schema, and described in the
   system prompt (verified from the context dump itself). So the belief cell degenerated into
   "p2p plus an unused tool", and answers an adoption question rather than a coordination one:
   gpt-4o-mini will not voluntarily pick up an optional metacognitive tool while it has code to
   write. **Do not read run 10 as evidence about beliefs.**
3. **The §10 existence check works, and is being routed around.** It refused 7 publish attempts
   across the three runs and allowed 3. In run 10 it refused `handle_file_metadata` four times —
   agent_4 retrying an identical fabricated signature, which is the §9.5 *edit-failure-recovery*
   defect showing up in the publish channel. The signature's `content: raw` is a YAML doc type,
   confirming agent_4 was describing documentation it had written, not a function. **But** in
   run 8 agent_3 broadcast "the `prepare_multipart` utility that I've just implemented" as free
   text: the check gates `publish_interface` only and cannot gate a claim in a `send_message`
   body. False attestation is narrowed to the structured channel, not eliminated.
4. **agent_3 wrote a real `prepare_multipart`** (run 7: empty patch), which is where the 2/5
   comes from.

**Attribution warning.** The 0/5 -> 2/5 improvement over runs 2-7 is **not attributable to the
harness**: pull->push, the existence check + pinned registry, and the corrected model (§10.4 —
runs 2-7 actually ran `gpt4_1-mini`) all moved at once. What runs 8-10 *do* isolate cleanly is
broadcast vs p2p vs beliefs, since only `--comm-mode`/`--beliefs` differed between them. And
n=1 per cell against the large run-to-run variance documented in §9.2 — three identical grades
from visibly different message flows is suggestive, not conclusive.

### 11.2 `--dump-context`: what the agent actually saw

New `orchestrate.py --dump-context` (off by default). Before **every** step it appends
`agent.messages` — the post-history-processor list, i.e. literally the payload handed to the
API — to `<id>/<agent>/context/messages.jsonl`, one JSON object per line with `round`,
`step_in_round`, `global_step`, `n_messages`, `chars`, `messages`.

Not recoverable any other way: the trajectory stores what the *tools returned*, the board stores
what was *sent*. This stores what the model *saw*, so an elided observation appears as its
`Old environment output: (K lines omitted)` placeholder — which is the point. Verified complete
on all three runs: one snapshot per step, contiguous per round, counts matching the trajectories
exactly (45 / 56 / 54 snapshots, ~2.9 MB total).

It made the round-2 adoption failure directly visible: agent_5 had `construct_multipart_payload`
in front of it twice — in the pinned registry and as an arrival message — and submitted without
using it.

### 11.3 The 20-instance benchmark (`multiagent_pro_bench20/`)

Pro has 731 rows / 266 Python, and **all 266 have complete harness files**. Selection:

* **N = 3-5** files in the gold patch. N *is* the agent count, so N=1 (53 instances) is
  degenerate and useless here; 5 caps cost and runtime.
* **1 <= FAIL_TO_PASS <= 30.** An early pick had **364** F2P tests — not a solvable task, just
  an expensive failure. Filter added.
* **PASS_TO_PASS <= 200** (the pool reaches 1821, where grading dominates the run).
* **Balanced 7/7/6** across ansible / qutebrowser / openlibrary — the only Python repos Pro has.
* `b748edea` pinned in, to keep runs 8-10 comparable.

Result: 20 instances, 71 agents, 139 F2P, 436 P2P. N spread 11x3, 8x4, 2x5. P2P spans 0-161
deliberately: P2P=0 gives a clean F2P signal, high-P2P is the only place the structural-edit
regression can show.

Verified: all 20 images exist on Docker Hub (`docker manifest inspect`, no pulls); all 71 agents
have `local_issue.md`, `SCOPE.txt`, `gold.patch`; all 20 in `raw_sample.jsonl`; build config
uniform — `partition_issue=True, include_requirements=True, include_interface=False,
degenerate=False`, matching runs 8-10.

**5 agents across 4 instances have `local_units=0`** — the partition routed them no issue text
at all, so they must learn their whole task over the board. Sharpest coordination tests in the
set, and the most likely to fail outright.

Built with:

```bash
python multiagent_pro/build_multiagent_pro.py --mode build --input sampled_pro \
    --output multiagent_pro_bench20 --instances $(cat ids20.txt) \
    --distractors -1 --include-requirements --partition-issue --emit-gold
```

### 11.4 The 60-run sweep (IN FLIGHT as of 2026-08-31 18:05 PT)

20 instances x 3 harnesses, launched detached so it survives disconnection.

```bash
tmux attach -t maswe_bench20              # Ctrl-b d to detach again
tail -f /media/data/dkalwar/maswe_bench20/progress.txt
python  /media/data/dkalwar/maswe_bench20/report.py     # results, any time
```

Everything lives on the big volume: **`/media/data/dkalwar/maswe_bench20/`** —
`out_broadcast/`, `out_p2p/`, `out_p2p_beliefs/`, `logs/`, `bench20.sh`, `report.py`,
`ids20.txt`, `progress.txt`.

Same config as runs 8-10 so results stay comparable: `openai/openai/gpt4o_mini`, cost limit
2.0/agent, `--last-n-observations 10`, `--submit-gate`, `--rounds 5 --steps-per-round 25`,
`--dump-context`.

Driver properties worth knowing: **instance-major**, so an interruption leaves all three cells
for every finished instance rather than one complete cell and two empty ones; per-run 1-hour
`timeout`; failures logged to `progress.txt` and skipped rather than aborting the sweep;
containers reaped after every run. Expect ~5-8 h and roughly $5-8 at the $0.09/run observed.

`report.py` gives Pro's all-or-nothing RESOLVED count **plus normalized rates in both forms** —
**macro** (mean of per-instance pass fractions; every instance weighs the same) and **micro**
(pooled tests; every test weighs the same). They diverge here because suite sizes span 0-161.
Instances with an empty PASS_TO_PASS set are excluded from P2P means and counted separately,
never silently scored as 100%.

### 11.5 Two traps hit while setting this up

**Disk was 100% full** (760 MB free of 935 G) — the sweep would have died on the first image
pull. Freed **49 G** by deleting `~/.cache/uv` (35 G) and `~/.cache/pip` (21 G), which are pure
package caches that regenerate on demand. Deliberately **not** touched: the 180 unused
`jefzda/sweap-images` (132 G reclaimable, but re-pulling is expensive and it was not approved)
and `~/.local/share/wandb` (79 G of real experiment data). Sizing: Pro images are ~2.8 GB, so 5
missing pulls + derived runtime images is ~20 G against 49 G free. Docker's root is
`/var/lib/docker` on `/` and there is no non-interactive sudo, so the image store **cannot** be
relocated to `/media/data` — only run artifacts can.

**A silent off-by-one nearly cost an instance.** The first launch reported **57 runs, not 60**:
`ids20.txt` had no trailing newline, so `while read` drops the final line — and the sweep would
have looked like it completed fine having silently skipped instance 20. Killed after ~1 min,
newline added, and the loop hardened to `done < <(grep . "$BASE/ids20.txt")` so it cannot
recur. **Whenever a count is derivable, print it and check it** — `wc -l` said 19 where
`grep -c .` said 20.

## 12. 2026-09-10/11 — the 50-instance coordination benchmark (upasana27, `multiagent-50-split`)

> **NUMBERING CLASH — read before merging.** `main` also has a §12, describing different work
> (the reciprocity confound and the coupled-20 set, commits `8202896`..`555b32b`). This branch
> forked from `31bf83c`, before that landed, so the two §12s are unrelated. Renumber one side
> when the branches are reconciled; do not assume a §12 reference means the same thing on both.

Four commits (`cb386e4`, `377a1e4`, `a730fe9`, `40366c3`) replacing how the issue text is split
across agents, plus a new 50-instance benchmark built on it.

### 12.1 The problem with `--partition-issue`

The original split assigned each issue/requirement unit to exactly ONE agent, which forces one
mechanism to do two incompatible jobs: decide who NEEDS a passage (wants to be generous) and who
may not SEE a name (must be exact). Measured over 50 instances, that conflict costs both ways:

- **91%** of requirement bullets mention two or more agents' symbols, so exclusive assignment
  **starves 21% of agent-slots** of text about their own file;
- sentence-level segmentation **fragments 10%** of bullets, handing an agent *"When dumped, such
  entries must appear with the origin marked as REQUIRED"* while the sentence defining *"such
  entries"* goes to a peer;
- and giving requirements to everybody instead leaves the consumer already holding the contract
  name in **64%** of dependencies — no coordination pressure at all.

### 12.2 Three new split modes

| mode | what it withholds | added in |
| --- | --- | --- |
| `--redact-names` | nothing; peer-introduced identifiers are masked as stable `<PEER-SYMBOL-n>` aliases | `377a1e4` |
| `--redact-paths` | only FILE LOCATIONS belonging to other agents | `40366c3` |
| `--route-interface` | only the dataset `interface` entries a peer owns | `40366c3` |

All four splits (including `--partition-issue`) are **mutually exclusive**, enforced by a
`sum(...) > 1` guard at the top of `build_instance` — verified by running two together and
getting the hard exit. Passing none is legal and gives the old default.

`--redact-names` uses stable aliases deliberately: collapsing distinct names to one blank would
leave an agent unable to tell two hidden names apart or ask a precise question about either.
Names the diff merely MODIFIES stay visible — they exist at `base_commit`, so the consumer
already knows them; only the new parameter is secret. It scores 302/302 agents with a non-empty
slice, 0 fragmented bullets, and 1/184 contract-name leaks versus ~10% under the partition.

### 12.3 `--route-interface` is what the benchmark actually uses

Every agent gets the **complete, verbatim, identical** problem statement and requirements —
nothing split, nothing masked. Only the dataset's `interface` field is divided: each entry goes
to the agent whose file it names (`Path:`/`Location:`/`File:`), else to the agent whose diff
introduces its symbol; entries naming nobody go to everyone. An agent owning no entry gets no
interface section at all. `shared/coordination.md` is never written in this mode, since
publishing the whole contract to everyone is exactly what it prevents.

**195 of 448 entries route to a single owner; 73 of 184 DEF-USE dependencies leave the consumer
with no way to learn the name except to ask.**

Independently re-verified here, not taken on trust: problem_statement + requirements are
**byte-identical across agents in 50/50 instances**; 101 of 269 agents have a
`## New interfaces introduced (...)` section and **168 have none**; `shared/` is absent.

Two bugs she found while verifying, either of which would have produced a benchmark with no
asymmetry at all: the `interface` field comes in two shapes (structured `Name:`/`Path:` records
AND free prose), and the splitter understood only the first, so prose collapsed into one
unattributable block routed to everyone; and concatenating owned-then-shared entries put a
lead-in sentence AFTER what it introduced.

### 12.4 Pruning, and `fixed.patch`

`tag_coupling.py` gained `agent_pairs`/`coupled_agents` metrics and `--prune-to` /
`--prune-keep` / `--prune-drop-cosmetic`, which drop provably non-functional files (docs,
changelogs, CI, stylesheets, comment-or-whitespace-only slices). File *creation* is never
treated as cosmetic — an empty `__init__.py` is a package marker.

The key correction: a file dropped from the agents stops being an **agent**, not part of the
fix. Its gold diff is kept as `fixed_patch`, written as `fixed.patch`, denied to every agent,
and appended at merge. That was forced by measurement — grading all 50 pruned gold patches on
Modal, 49 passed and `openlibrary-92db3454` failed because `tests/test_docker_compose.py` reads
the `docker-compose.yml` the denylist had called non-functional. With `fixed.patch` the 22
instances that have one grade 22/22, and agent gold patches + `fixed.patch` reassemble the
dataset gold file-for-file for all 50.

**Final set (`multiagent_pro_bench50/`): 50 instances, 269 agents, 22 with a `fixed.patch`**,
3–13 agents each.

### 12.5 Runtime changes that affect every future run

- **10 rounds by default, no early stop.** Submitting no longer ends the run;
  `--stop-when-all-submitted` restores the old behaviour. `--rounds` default 4 → **10**,
  `--steps-per-round` → **6**.
- **Messages expire one round after delivery** (`prune_expired_messages`, now
  `Scaffold.prune_expired`). Retention is asymmetric on purpose: a round NOTICE is superseded by
  the next one, so all of them go; an agent's OWN outgoing message survives one extra round,
  because the reply to a question asked in round N-1 only arrives at the start of round N, and
  dropping it on the same boundary would show the agent an answer with no memory of what it
  asked. Published interfaces are exempt — the registry reprints them every round.
- **A single flat system prompt** replaced the modular `SYSTEM_HEAD_*` / `DELIVERY_COMMON` /
  `COORD_*` / `SYSTEM_BULLETS` fragments.
- `run_eval_modal.py` restores Modal grading by shimming the Sandbox filesystem API Modal
  removed server-side; `swe_bench_pro_eval.py` is imported, never edited.

The removal of the `COORD_*` fragments is the one change with a study-level consequence: it
collapsed broadcast, p2p and p2p+beliefs to an **identical** system prompt (`system_template()`
ignored all three of its arguments, and the flat prompt hardcoded *"A message goes to every peer
at once; you cannot address only one agent"*). They are restored in §13.3 — without them the
harness comparison cannot run on this branch at all.

## 13. 2026-09-12 — mini-swe-agent as a second scaffold (`comm-harness-50`)

Branched from `multiagent-50-split` at `40366c3`. Goal: run the same three harness cells, on the
same bench50 instances, under **two agent frameworks**, so "scaffold" becomes a second study
variable measured against an otherwise identical harness.

Motivation: SWE-agent's fixed tool surface is restrictive, and the first broadcast run on this
branch showed exactly why — `agent_2` issued **20 `scoped_insert` calls, all 20 rejected** with
the identical `IndentationError at line 713`, never adjusted the indentation, and finished with
a 0-byte patch. mini-swe-agent gives the model raw bash and a ~190-line agent loop.

### 13.1 The scaffold adapter (`aci/scaffolds.py`)

One round loop, two backends. The barrier, board, notices, registry, beliefs and `comm_stats`
stay in `orchestrate.py` and are shared; only framework mechanics live behind the protocol:

```python
class Scaffold(Protocol):
    start() / inject(text) / step() -> StepResult / read_file / write_file
    collect_diff(pathspec) / prune_expired() / close()
    messages, n_steps
```

That sharing IS the point: anything the two backends do not share silently confounds the
comparison. `StepResult` normalizes the three genuine differences — how a step is reported
(StepOutput with tool_calls vs a dict of raw bash output), how submission is signalled
(`exit_status "submitted (...)"` vs a `Submitted` exception), and what "done" means (SWE-agent's
`done` covers ~10 outcomes of which only one is a real submission, so `done` and `submitted` are
separate fields).

`orchestrate.py` picks the backend from `comm_mode.json`'s new `scaffold` key — the same
single-source-of-truth rule the harness already used, since the artifacts on disk
(`solver.yaml` vs `mini.yaml`) have already committed to it.

**No SWE-agent behaviour changed**, and that was verified rather than assumed: `build_notice`
output is **byte-identical** pre/post refactor across all six notice shapes, and message expiry
drops the same 3 entries with identical survivors.

### 13.2 Scope enforcement (`aci/mini_scaffold.py`)

The one hard problem. SWE-agent enforces file scope by WITHHOLDING TOOLS — with raw bash that is
gone, and **reads matter more than writes**: an agent that can `cat` a peer's file never needs to
ask, so every harness would look identical and the comparison would measure nothing.

`ScopedDockerEnvironment` subclasses mini's `DockerEnvironment` and refuses commands naming a
peer-owned path, returning a refusal in the same shape as a normal result so the model can
recover. Matching uses three spellings per denied file (relative, absolute, last-two-components)
plus a **split-reference rule** requiring the parent dir and basename to both appear — that last
one exists because `cd lib/ansible/config && cat manager.py` contains no single matching needle.
Two components, never one: basenames like `__init__.py` recur repo-wide and would refuse an agent
its OWN files.

Measured, both directions:

```
peer read / peer write / split ref   ->  REFUSED, not executed, logged
own file, own tests, dir listing     ->  allowed
obfuscated reads                     ->  3/3 GOT THROUGH
```

The leaks are `find -exec`, a `python -c` assembling the path from `chr()`, and shell-variable
splicing. **This is a guard, not a sandbox**, and the number is published rather than assumed.
In the real run agents made **zero** violation attempts, so it is not binding in practice.
Every refusal lands in `<agent>/scope_violations.jsonl` — attempted violations per harness is a
new metric.

### 13.3 Restoring the harness fragments

`COORD_BROADCAST` / `COORD_P2P` / `COORD_BELIEFS` are back (see §12.5) and are now **shared by
both scaffolds**, so the paragraph defining the study variable is identical in substance
whichever framework is driving; only the tool-mechanics wording differs. `system_template()`
splices them with `str.replace`, never `str.format` — the prompt also carries the jinja literal
`{{command_docs}}`, which `.format()` would silently collapse to `{command_docs}` and break tool
documentation for every agent.

Also wired `--rounds` / `--steps-per-round` into the prompt text. The flat prompt hardcoded
"10 rounds" and "6 steps" as prose while the real values came from flags, so any override made
the prompt lie to the agent.

### 13.4 Four bugs found while wiring mini up

Each is a silent failure, not a crash, which is why they are worth recording:

1. **`ENTRYPOINT` vs `sleep`.** Pro images set `ENTRYPOINT ["/bin/bash"]`; mini runs
   `docker run -d <image> sleep N`, which becomes `/bin/bash sleep N` → `cannot execute binary
   file` → exit 126. The container is dead and **every** later command returns `No such
   container`. In a bare single-agent run the model burned 38 of 40 steps echoing *"Unable to
   complete the task due to container access issues."* Fix: `run_args: ["--entrypoint", ""]`.
2. **`cwd`.** mini defaults to `/`; the images check out at `/app`, so the agent was told the
   repo lived somewhere empty. Fix: `cwd: /app`.
3. **Login shell eats `PATH`.** `docker exec ... bash -lc` re-sources `/etc/profile` and
   discards the `-e PATH`, so the installed comm bins were present in `/root/tools/bin` and
   still `command not found`. Fix: write `/etc/profile.d/maswe_tools.sh` and symlink into
   `/usr/local/bin`.
4. **Half-built object.** `DockerEnvironment.__init__` calls `self.execute("pwd")` before the
   subclass body runs, so the scope guard must be safe on a partially constructed instance.
   Fix: class-level empty defaults (denying nothing — that probe is the harness's, not an
   agent's).

Plus two template bugs: `MINI_INSTANCE` had quadruple braces, and `problem_statement` was never
seeded into jinja (`StrictUndefined` makes that a hard error, not a blank prompt).

**Cost tracking is inert under mini.** litellm has no price for the gateway's model ids and mini
*raises* rather than warns, so `MSWEA_COST_TRACKING=ignore_errors` is required — after which
cost reports **$0.00** and `--per-instance-cost-limit` does nothing. The real ceiling is
`step_limit` (defaulted to `rounds x steps_per_round`).

### 13.5 Three mini runs on `ansible-949c503f`, and two prompt bugs I caused

Same instance, harness and model as the SWE-agent baseline; broadcast, gpt-4o-mini,
10 rounds x 6 steps.

| | SWE-agent | mini v1 | mini v2 | mini v3 |
| --- | --- | --- | --- | --- |
| FAIL_TO_PASS | 0/4 | 0/4 | 0/4 | 0/4 |
| PASS_TO_PASS | 66/66 | 66/66 | **0/66** | 31/66 |
| non-empty patches | 2/4 | 1/4 | 3/4 | **4/4** |
| patch bytes | 1,245 | 692 | 28,720 | 5,417 |
| board messages | 15 | 13 | 18 | 19 |

**v1 — the plumbing worked, the prompt did not.** Tools installed, the board filled with real
question/answer traffic, `scoped_submit` passed the gate, the run graded. But three of four
agents never edited a file: not one `sed`, `python` or heredoc. `MINI_SYSTEM` listed the comm
tools under "These commands are on your PATH" and said nothing about editing, while SWE-agent's
prompt gets `{{command_docs}}` full of `scoped_insert`/`scoped_str_replace`. Coordination was
salient, editing invisible, and the agents dutifully coordinated. agent_4's only "edit" was
`echo "class ...: pass" >> file` run five times, producing a patch with the same class appended
four times.

**v2 — editing appeared, and destroyed a module.** Adding an explicit editing section worked on
its own terms (`sed` became the top action, `git diff` verification appeared), but PASS_TO_PASS
went to **0/66**. Cause: `agent_3` hit three consecutive `sed -i` failures
(`Invalid preceding regular expression`), then fell back to
`echo "..." > lib/ansible/config/manager.py` -- a **single** `>`, which truncated a 619-line
core module to 25 lines. Nothing could import it, so the entire suite failed. My v2 prompt
warned that `>>` appends blindly but never said that `>` DELETES.

**v3 — after warning about truncation.** 4/4 agents produced patches, total 5,417 bytes,
**zero** truncating redirects, and all four touched files parse cleanly under `ast.parse`
after the merge. PASS_TO_PASS recovered to 31/66.

The remaining 35 failures are **semantic, not structural**: the merged patch is valid Python
that does the wrong thing (e.g. `config.py` rewrites `output` handling and dedents a comment
out of its block without breaking the parse). That is the same class of outcome SWE-agent runs
produce -- gpt-4o-mini writing incorrect code -- not a scaffold or harness defect. The
structural edit bug of CHECKPOINT 10.5 is now reachable through a second tool surface: `sed`
and shell redirection instead of `scoped_insert`.

**Lesson worth keeping:** both v1 and v2 were failures of MY prompt, not of mini-swe-agent, and
each was invisible in the aggregate score -- v1 and the SWE-agent baseline both read
"F2P 0/4, P2P 66/66" while one team had done no work at all, and v2 looked like a huge patch
until you noticed it was a deletion. Read the action histogram and the patch shape before
reading the grade.

### 13.6 Still open

- The mini prompt now has an editing section and a `>`-truncation warning (§13.5); the
  remaining gap is model capability on structural Python edits via `sed`, not the prompt.
- p2p and p2p+beliefs are a flag away on both scaffolds but untested end-to-end.
- Scope guard leaks 3/3 obfuscated reads (§13.2) — acceptable for non-adversarial agents,
  but it should be quoted as best-effort in any writeup.
- The §10.5 / §11 defects are untouched: structural edit bug, edit-failure recovery, false
  attestation via free-text `send_message`.

## 14. 2026-09-28 — the solo baseline: 34/50 solvable without the requirements spec

Branch `comm-harness-50`. Commits `8be4c86`, `5cc8fa0` (`multiagent_pro/solo/`).

### 14.1 Why this ran before any multi-agent work

bench50 gives every agent the dataset's `requirements` field, which is not background — it is a
prose implementation spec. Measured across the set it runs 804–2578 characters of the form
*"Replace all remaining direct uses of `UnsafeProxy` with `wrap_var(...)`"*, *"`wrap_var(v)` must
behave as follows: …"* — close to a description of the gold patch. An instance can therefore look
solvable because the spec was handed over rather than because the task is well posed.

The control: **one agent, the whole repo, problem statement + interface, NO requirements.** Only
instances that survive it belong in the multi-agent grid, because on the rest a coordination
result would be measuring whether the spec was copied correctly.

### 14.2 Headline result

**34 of 50 resolved (68%)** under Pro's real criterion — every FAIL_TO_PASS *and* PASS_TO_PASS
test passing. Opus 5.5 (`aws/claude5_5_opus`), single-agent mini-swe-agent, 250-step budget,
$5/instance cost limit.

| | |
| --- | --- |
| resolved | **34 / 50 (68%)** |
| FAIL_TO_PASS | 340 / 385 (88%) |
| PASS_TO_PASS | 3217 / 3219 (99.9%) |
| total cost | **$77.66** (mean $1.55/instance) |
| wall time | 87 min at 4 workers |
| steps | min 5, median 17, max 37 |
| empty patches | 1 of 50 |

Read as **34 solvable, 15 failed on merit, 1 undetermined** — see §14.5. Note P2P 99.9% is not an
achievement on its own: an empty patch earns nearly all of it. F2P is the column that moves.

| repo | resolved | | multi-agent N | resolved |
| --- | --- | --- | --- | --- |
| qutebrowser | 7/8 (88%) | | N=4 | 13/15 (87%) |
| openlibrary | 14/20 (70%) | | N=3 | 5/9 (56%) |
| ansible | 13/22 (59%) | | N=6 | 5/9 (56%) |
| | | | N=10 | 0/2 (0%) |

**Coupling stratification is degenerate on this set** — all 50 bench50 instances carry
`label: coupled`, so there is no `decomposable` arm to compare against. The standing rule to
always stratify by coupling (from the bench20 sweep, where the spread was 13.1pp) simply carries
no information here; do not report a coupling split for bench50.

### 14.3 The threshold is re-cuttable without re-running

`solo_scores.json` records per-instance F2P/P2P, so `grade_solo.py --skip-eval --criterion X`
re-cuts the filter for free:

| criterion | kept |
| --- | --- |
| `resolved` (chosen) | **34** |
| `f2p_all` — every F2P passes, P2P damage ignored | 35 |
| `f2p_any` — at least one F2P passes | 43 |

Exactly one instance separates the first two: **`ansible-d33bedc4`, F2P 5/5 but P2P 80/81.** It
built the feature correctly and broke one pre-existing test — the P2P-regression class §9.5 calls
the costliest category, so excluding it is defensible, but it is the only disagreement.

Nearest misses otherwise: `openlibrary-0a90f9` and `qutebrowser-394bfaed`, both F2P 15/16.
Starkest failure: **`openlibrary-5de7de`, F2P 0/16** — a complete miss on a 16-test feature, and
the most informative trajectory to inspect.

### 14.4 Opus 5.5 REFUSES the paper's prompt (the finding with the widest reach)

`mini-swe-agent/src/minisweagent/config/swebp.yaml`'s system template contains:

> Include a THOUGHT section before your command where you explain your reasoning process.

On `claude5_5_opus` that sentence makes the gateway return an **empty completion** — 1–8 output
tokens, `content: ""`, `finish_reason: "stop"`, **no error**. mini's `parse_action` then finds 0
bash blocks, so **every step becomes a `format_error`**: a 250-step run spends the whole budget
and produces a 0-line patch, and the aggregate score looks like an ordinary bad run. The first
smoke test was 3/3 format errors before this was traced.

Opus 5.5 added a `reasoning_extraction` safety classifier (joining `bio` and `cyber`), and asking
for a labelled section of the model's reasoning trips it. Through an OpenAI-compatible shim there
is no `stop_details` field, so the refusal presents as empty content rather than
`stop_reason: "refusal"` — which is why it reads as a format error.

Bisected to that one sentence. Lowercase "thought section" trips it too; *"explain your reasoning
process"* on its own does **not**. Measured with the paper's prompt verbatim, same gateway:

| model | result |
| --- | --- |
| `claude5_5_opus` | **DEAD** — 0 chars |
| `claude5_opus` / `claude5_sonnet` / `claude4_8_opus` / `gpt4o_mini` | all fine |

Fix is the smallest substitution that clears it (→ *"Before the command, write a short
explanation of what you are about to do and why."*), applied only to models measured to need it,
so an Opus 5 or Sonnet 5 run keeps the paper's prompt byte-for-byte. The `instance_template`'s own
`THOUGHT:` example does **not** trip it and is untouched; `parse_action` never required a THOUGHT
section anyway. A requested substitution that finds nothing is a hard error, not a silent no-op.

**Consequence for any future model swap: pre-flight the prompt.** One request with the real
system prompt, and check the completion is non-empty. An empty completion is indistinguishable
from a bad agent in the aggregate score.

### 14.5 The cost brake, and the one undetermined instance

Two runs hit `LimitsExceeded`, and they came out opposite ways:

- **`ansible-e40889e7`** — cut at $5.45 after 32 steps, yet scored **F2P 18/18, P2P 191/191** and
  is KEPT. It had finished the work before the brake fired.
- **`ansible-811093f0`** — 84 minutes, $5.67, 22 steps, **0 patch lines**. Every one of those 22
  actions was `cd /app && cat/grep/sed …`: pure exploration, not one edit. Steps 21 and 22 were
  byte-identical commands, the §9.5 verbatim-retry defect showing up in exploration rather than
  editing. Output averaged 8,195 tokens/step.

`811093f0` is **undetermined, not unsolvable** — the brake cut it before it attempted the task. It
is the largest instance in the set (N=8). Re-running it alone at `--cost-limit 15` would settle it
for ~$15; until then do not count it as evidence either way.

### 14.6 Two measured facts about the gateway

- **Prompt caching is ignored.** An identical 28,930-token prefix sent three times reported
  `cached_tokens: 0` every time, with and without `cache_control` blocks. So `set_cache_control`
  is deliberately left unset, and cost is the full quadratic (full history, no elision).
- **Cost tracking now works.** `build_solo.py` registers real per-token prices for the gateway ids
  (`solo/gateway_model_prices.json`), verified: a 28,930-token input billed $0.11582 = exactly
  $4.00/M. So mini's `cost_limit` is a real dollar brake, unlike the multi-agent runs where
  `MSWEA_COST_TRACKING=ignore_errors` reports $0.00 and leaves it inert (§13.4). **Do not set that
  variable in the solo arm.**

Cost is quadratic in the step budget, so the 250-step ceiling is ~$250/instance *if an agent never
finishes*. That is the tail, not the expectation: agents submit at 5–37 steps and the measured mean
was $1.55. The brake is what bounds the tail — 50 × $5 = $250 worst case, $77.66 actual.

### 14.7 Reproduce

```bash
eval "$(grep -m1 '^export CREATEAI_API_KEY=' ~/.bashrc)"
eval "$(grep -m1 '^export CREATAI_BASE_URL=' ~/.bashrc)"
export OPENAI_API_KEY="$CREATEAI_API_KEY"

WORKERS=4 /media/data/dkalwar/harness50/launch_solo47.sh noreq claude_opus_5_5 250 <id_file>
python multiagent_pro/solo/grade_solo.py \
    --root /media/data/dkalwar/harness50/solo_noreq/mini_swe_agent/claude_opus_5_5
cd /media/data/dkalwar/harness50/dashboard && python3 build_dashboard.py && ./serve.sh
```

Artifacts: `/media/data/dkalwar/harness50/solo_noreq/mini_swe_agent/claude_opus_5_5/` —
`solvable.txt` (the 34), `solo_scores.json`, per-instance `solo_stats.json`, and full
`agent_1/{context,traj}` so every step is browsable in the dashboard (it needed no changes: solo
runs are an ordinary grid cell, alignment verified 17/17 and 6/6 on the checkable pairs).

Method, and every deviation from the paper's configuration, is in `multiagent_pro/solo/README.md`.
The two that matter: the JSON-encoded text fields are **decoded** (the paper's own composer does
not decode them, so its prompt carries literal `\n`), and the §14.4 prompt substitution. Neither
arm is therefore byte-comparable with published Pro numbers — and more fundamentally, **these
numbers are not comparable to the paper's at all, because the paper includes `requirements`.**
`--arm withreq` reproduces its composition if that comparison is ever wanted.

### 14.8 Next, and what is still open

1. **Rebuild the multi-agent set on the 34, without requirements** — into a NEW directory, since
   the existing bench50 runs are graded against the with-requirements text and would stop being
   comparable:
   ```bash
   python multiagent_pro/build_multiagent_pro.py --mode build --input sampled_pro \
       --output multiagent_pro_bench34_noreq --instances $(cat solvable.txt) \
       --distractors -1 --route-interface --emit-gold        # NO --include-requirements
   ```
   Note the ablation hits the arms asymmetrically: the solo agent lost the spec but kept the whole
   interface, while a bench50 agent loses the spec *and* only ever had its own routed slice. That
   is the intended coordination pressure, but it makes the multi-agent arm strictly harder — do
   not read a solo-vs-multi gap as purely a coordination effect.
2. **`run_args` container leak in `gen_solver_config.py`'s mini path.** mini's default `run_args`
   is `["--rm"]` and the config REPLACES it with `["--entrypoint", ""]`, so every multi-agent mini
   container leaks (14 were found from the §13.5 runs). `build_solo.py` passes
   `["--rm", "--entrypoint", ""]`; the multi-agent path still needs it, before it runs 34
   instances × N agents.
3. `run_solo.sh`'s `progress.txt` line greps the wrong summary (it reports the extrapolation
   footer, not the per-instance result). Cosmetic — `solo_stats.json` is correct.
4. Optionally adjudicate `811093f0` at a higher cost limit (§14.5).
5. Unchanged from §10.5 / §13.6: structural edit bug, edit-failure recovery, false attestation via
   free-text `send_message`, scope-guard leaks 3/3 obfuscated reads.

## 15. 2026-10-01/14 — the 34-instance no-requirements set, and the mini v2 prompt

Branch `comm-harness-50`. Commits `7072b92`, `dda520d`, `c5d2a46`, `0697182`, `3a135b4`,
`2c3ae6d`, `1998107`, `6b63409`.

§14 established that 34 of the 50 bench50 instances are solvable with the `requirements` spec
withheld. This section is everything between that result and the first multi-agent run on those
34: the set itself, two cost-accounting bugs, the prompt documentation, and the mini prompt
rewrite that was blocking the run.

### 15.1 `multiagent_pro_bench34_noreq/` — and the trap in building it

34 instances, **180 agents**, 14 with a `fixed.patch`. Built from `solvable.txt`.

**Build it from `sampled_pro_pruned`, NEVER `sampled_pro`.** The first attempt used the latter and
produced **201 agents and no `fixed.patch` anywhere** — a structurally different benchmark.
bench50 is a PRUNED decomposition (§12.4: non-functional files stop being agents and their gold
diff is carried as `fixed.patch`), and `sampled_pro_pruned/` is the metadata dir that produced it;
its pruned-patch file count matches bench50's agent count 50/50.

Verified against bench50 for all 34: identical `num_agents`, `gold_files`, `fixed_files`,
`base_commit`, `route_interface`; 180 agents; 14 `fixed.patch`; and **all 180 `local_issue.md`
files differ from their bench50 counterparts by REMOVED lines only**, the single dropped section
being `## Requirements`. Kept as a new directory rather than replacing bench50, whose runs are
graded against the with-requirements text.

### 15.2 Two cost-accounting bugs, both silent

**Container leak.** `gen_solver_config.py`'s mini path set `run_args: ["--entrypoint", ""]`, and
mini's default is `["--rm"]` — setting the field REPLACES that list rather than appending, so
auto-cleanup was silently dropped and every container survived its run (14 were still on the box
from the §13.5 runs). A 3-cell sweep over this set starts ~540 containers on a root filesystem
that has already hit 100% once (§11.5). Now `["--rm", "--entrypoint", ""]`.

**Blended pricing flattening a split rate.** `--price-per-million-tokens` takes ONE rate and
applies it to both directions, so registering Opus 5.5 that way recorded output at $4/M when it is
$20/M — a 27% understatement on a 100k-in/10k-out shape, which an SWE-agent
`per_instance_cost_limit` then overspends by the same margin. Worse, `ensure_registered` called
`save_pricing` unconditionally whenever price+context were passed, and callers always pass them
(`run_one.sh` hardcodes it), so a corrected entry was rewritten on the next config generation —
it happened twice before the cause was clear. `save_pricing` now takes an optional output rate,
`--output-price-per-million-tokens` exposes it, and `ensure_registered` refuses to overwrite an
entry whose input and output already differ unless an explicit output price is given, printing
what it kept.

### 15.3 `prompt_templates.md` — every arm's prompt, generated not written

New reference holding the RENDERED prompt for every arm (placeholders substituted, fragments
spliced), plus the round notice, which no template shows and which is the entire delivery
mechanism under push. Generated by `gen_prompt_templates.py`; **do not hand-edit it**.

Three things it surfaced that reading the source does not:

* **The swe-agent single-agent arm DOES exist** — `SWE-agent/config/tool_use.yaml`, driven by
  SWE-agent's own `run-batch`. An earlier claim here that it "does not exist" was wrong; what does
  not exist is a build path in THIS harness (`solo/build_solo.py` emits only `mini.yaml`).
* **"SWE-agent" does not denote one action space.** The paper's single-agent config has a REAL
  SHELL plus one editing tool (`enable_bash_tool: true`, `str_replace_editor`, `submit`); our
  multi-agent arm has NO shell and nine `scoped_fs` tools plus the comm bundle. Its two arms
  differ more from each other than mini's two do — worth remembering, since §13's premise was that
  SWE-agent's restrictive tool surface motivated adding mini. The *paper's* SWE-agent is not the
  restrictive one; ours is.
* Two settings in that config are inert: `USE_FILEMAP: 'true'` is vestigial (`tools/filemap` is
  not in its bundle list and nothing loaded reads the variable), and no history processor is set,
  so `DefaultHistoryProcessor` applies and **returns history unchanged** — that arm elides nothing,
  unlike ours.

A rendering bug worth recording because the first version shipped with it: four of these templates
contain their own ``` examples, which close a 3-backtick fence early and leak their `##` lines as
document headings. The generator now widens each fence past any backtick run inside the content and
**fails if any heading escapes a fence**.

`things_to_fix.md` was created alongside it as the live fix list — items deleted as implemented.

### 15.4 B2: the SWE-agent arm documents its tools twice (measured, NOT applied)

Function calling is genuinely in use on that arm, not merely configured: a real `broadcast` run
shows structured `tool_calls` on **40/40** trajectory steps, 36 `role: "tool"` messages and
`tool_call_ids` on messages, and `enable_bash_tool: false` would raise at construction under any
other parser. So the schemas already reach the model through `tools=` (`models.py:679`).

Rendering `{{command_docs}}` into `SYSTEM_PROMPT` on top of that sends the same information again
as prose: **4,951 of a 6,763-char system message, 73% of it**, on every request, on a gateway that
ignores caching — ~$53 per instance across 180 agents at Opus 5.5 input rates before any work.
Nothing is lost by removing it: checked field by field across all 12 tools, the docstring becomes
the schema `description` and every argument description, type, `required` and `enum` carries
through 12/12; the only string `command_docs` adds is the CLI signature line, which has no consumer
under function calling. A live A/B returned the same first action both ways (`scoped_list`,
`scoped_search`), valid and well-formed, at **3,454 vs 5,145 input tokens**.

**Left as a proposal.** It is a behavioural change and every harness50 run has the docs in-prompt,
so applying it breaks comparability with them — it belongs with the §D scaffold decision, not with
the bug fixes.

Also recorded, because it confuses anyone reading the dumps: **the schemas are invisible in
`context/messages.jsonl`**. `tools=` is a sibling API parameter, not a message, and `dump_context`
records `agent.messages` only. What IS visible is the consequence — the `tool` roles and the
`tool_calls` on assistant turns.

### 15.5 The mini multi-agent prompt, v2

`MINI_SYSTEM` restructured into `## Response format` / `## Command examples` / `## Coordination` /
`## Rounds` / `## Rules`. The v1 text is frozen at `prompt_archive/mini_system_v1.txt` and
rendered as `prompt_templates.md` §7 with the change table, because **every mini multi-agent
result up to and including harness50 was produced with v1** and those runs are not comparable with
these on prompt text.

* **THOUGHT had to go (A1, closed).** On `claude5_5_opus` that sentence trips the
  `reasoning_extraction` classifier: empty completion, no error, `parse_action` finds no bash
  block, EVERY step a `format_error` (§14.4). Verified closed by a live call per instance on two
  bench34 instances — non-empty content, exactly one parseable action each.
* **`no_op` never existed for mini.** `_install_tools` only ever copied the comm bins,
  `scoped_submit` and `submit_gate.py`; `no_op` lives in `tools/scoped_fs/bin/` and was never
  installed. Measured: **0 recorded across 40 agent-rounds** in `broadcast/mini_swe_agent`, against
  3 and 2 in the `broadcast/swe_agent` cells. v1 advertised a command returning
  `command not found`, so the pass/wait mechanism has never existed in the mini arm at all.
* **`scoped_submit` removed, for mini only.** It was a thin wrapper: optionally run the gate, then
  echo the sentinel and a `git diff --stat`. The graded patch never came from it, and
  `has_finished()` matches the sentinel on the first output line of ANY command, so the prompt now
  instructs the agent to echo it directly. **Consequence:** `--submit-gate`'s delete-announcement
  check ran inside that wrapper and is now **SWE-agent-only**; `SUBMIT_GATE` is no longer injected
  into mini's env either, since setting it would imply a gate that cannot fire. The independent
  false-attestation guard is unaffected — the `publish_interface` existence check lives in
  `comm/lib/verify.py` and runs inside the tool.
* **B1 closed.** `action_observation_template` and `format_error_template` are now read from the
  submodule's `swebp.yaml`, so the multi-agent mini arm wraps observations **byte-identically to
  the solo arm** (867c with a 10k head/tail cap and `<returncode>`; 604c format error). They had
  been unset, leaving mini's 23- and 61-char defaults — untruncated output with no returncode, into
  a context with no history processor on a gateway that ignores caching.
* **A5: an indented fence makes the submit step unparseable.** `parse_action` is
  `re.findall(r"```bash\s*\n(.*?)\n```", ..., re.DOTALL)`, which needs the CLOSING fence to follow
  a newline directly. Measured against that exact regex: a flush-left fence yields 1 action; the
  same fence indented four spaces — which is what it looks like nested in a numbered list — yields
  **ZERO, a FormatError**. Models mirror the shape they are shown, and that shape sat in front of
  the model exactly when it went to record its work. Rule 5's command is now stated INLINE in
  backticks and every fence in the prompt is flush-left.
* **The editing-safety block was dropped deliberately**, on the grounds that Opus 5.5 is far
  stronger than the gpt-4o-mini behind the §13.5 failures. What that gives up, recorded so a later
  regression is recognisable rather than mysterious: the `>`-truncation warning that took a run
  from `P2P 0/66` back to working (§13.5 v2→v3), and the only change-approach-after-refusal
  guidance anywhere — which §14.5 then observed Opus 5.5 itself needing, issuing byte-identical
  commands on consecutive steps.
* **The round notice no longer appends `NOTICE_WORKING` / `NOTICE_SUBMITTED`** (user's change).
  They named `scoped_submit` and `no_op`, and the notice is injected EVERY round from round 2, so
  every mini agent would have been told repeatedly to run commands that no longer exist. It could
  not be fixed by branching on scaffold — the notice is byte-identical for both backends on
  purpose, and that is what keeps "scaffold" a controlled variable (§13.1). What went with it: the
  round-arithmetic hint, and the explanation §8 added for why an already-submitted agent is being
  stepped again. The reciprocity instruction also went, but symmetrically — it is in the system
  prompt for every agent — so that confound is gone rather than reintroduced. `build_notice`'s
  `submitted_in` parameter is now unused and the blocks are commented rather than deleted.

### 15.6 Verification, and two launch lessons

* **Config validation**, 2 instances x 3 agents: all 6 `mini.yaml` load into mini's own
  `AgentConfig` and `ScopedDockerEnvironmentConfig`; no stray `{rounds}`/`{steps}`/`{coord}`/
  `{comm_docs}`; no `no_op`/`scoped_submit`/`THOUGHT`; comm bins correct per cell; deny lists
  correct (peers PLUS the `fixed.patch` file §12.4 denies to everyone).
* **Opus 5.5 pre-flight PASSED** on both instances — non-empty, exactly one parseable action,
  $0.024. **Do this before every sweep and after every model swap**: an empty completion is
  indistinguishable from a bad agent in the aggregate score.
* **`--mode dry` does not support mini** — it loads `solver.yaml` unconditionally, and a
  mini-generated instance has only `mini.yaml`.
* **Launch with `setsid`, and verify the parent chain.** A first launch used `nohup ... &`, which
  ignores SIGHUP but stays in this session's process group — `PPID` was the launching shell, not
  init. Relaunched via `setsid tmux new-session -d`, after which the chain is
  `orchestrate -> launcher -> tmux server -> init`.
* **`orchestrate.py` does not flush stdout**, so piped through `tee` both the log file and the tmux
  pane lag behind a buffer and a healthy run looks frozen (the same bug `run_solo.py` was fixed for
  with `flush=True`). Progress is readable from `context/messages.jsonl` and `traj/round_*.json`,
  which are written directly. **Set `PYTHONUNBUFFERED=1` in the launcher before the 34-instance
  sweep** — a frozen-looking log over several hours is a real problem.

**IN FLIGHT at time of writing:** a 2-instance / 2-round smoke run of v2, broadcast, Opus 5.5, in
tmux `mini_v2_smoke` via `/media/data/dkalwar/harness50/run_mini_v2_smoke.sh`, landing in
`harness50/broadcast/mini_swe_agent/claude_opus_5_5/` with `--dump-context`. Read the action
histogram and patch shape BEFORE the grade: §13.5 v1 and a working run scored identically while
one team had done no work at all.

### 15.7 Still open

1. **things_to_fix.md A2/A3** — the SWE-agent prompt still claims requirements are present (false
   on bench34_noreq) and its first paragraph contradicts its second on scope. Both block the
   SWE-agent arm, not the mini arm.
2. **B2** (§15.4) and **D** — the scaffold comparison is confounded: `MINI_SYSTEM` is far longer
   than `SYSTEM_PROMPT` and carries behavioural levers SWE-agent lacks. Choose parity vs declared
   asymmetry BEFORE running, since changing it later invalidates comparisons.
3. **C1-C5** — registry omits the owning file; nothing says adopt-don't-invent,
   don't-claim-unverified, or change-approach-after-refusal; round arithmetic unexplained.
4. **mini's cost tracking is inert.** `build_mini_config` does not wire `litellm_model_registry`,
   so litellm cannot price the gateway model and mini RAISES rather than warns —
   `MSWEA_COST_TRACKING=ignore_errors` is required, after which cost reports $0.00 and `cost_limit`
   does nothing; `step_limit` is the only ceiling. The solo arm registers real prices and has a
   working brake (§14.6); doing the same here would give the multi-agent arm one too.
5. `PYTHONUNBUFFERED=1` in the launcher; `--mode dry` support for mini; the commented-out notice
   blocks and unused `submitted_in`.
6. **Disk: 12 GB free, 99%.** No pulls are needed for these instances, but `docker system df`
   reports ~120 GB reclaimable in images and ~15 GB of build cache. Do not prune the `sweap-images`
   without asking (§11.5).
7. Unchanged from §10.5 / §13.6: structural edit bug, edit-failure recovery, false attestation via
   free-text `send_message`, scope guard leaking 3/3 obfuscated reads.

---

## 16. 2026-10-15 — the 6-round smoke run: first resolved multi-agent instances, and four fixes

### 16.1 What ran

Two instances (`ansible-395e5e20`, `qutebrowser-e57b6e0`), 3 agents each, **6 rounds x 6 steps**,
broadcast, mini, Opus 5.5, on `multiagent_pro_bench34_noreq`. Launcher
`harness50/run_mini_v2_smoke6.sh` — unlike the 2-round script it REGENERATES `mini.yaml` first, so
the edited `MINI_SYSTEM` actually reaches the agents and the prompt's round budget matches what
runs. rc=0, 12.5 min, 112 steps. The 2026-10-14 2-round artifacts are archived under
`harness50/_archive/2026-10-14_mini_v2_smoke_2rounds/`.

Prompt delta from the 2-round run: the user rewrote Rule 5 to *"run `echo
COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT` as the only command. Do not combine it with anything
else."*

### 16.2 Result: 2/2 resolved, and submission loss eliminated

| | 2-round run | 6-round run |
| --- | --- | --- |
| submissions fired | 9 | **29** |
| submissions silently lost | **7 (44%)** | **0** |
| format errors | 1 | **0** |
| resolved | not graded | **2/2** |

ansible F2P 8/8, qutebrowser F2P 1/1, P2P empty for both; agent patches 211/17/24 and 10/11/87
lines; no merge overlap warnings. This is the **first multi-agent cell in the grid with any
resolved instances** — every other coordination cell is 0-for-1.

The sentinel fix came from prompt wording ALONE. Agents still chain `&&` on ~70% of steps
(`has_finished()` only inspects output line 1), they simply keep the sentinel unchained. The
`has_finished` override proposed earlier was therefore NOT implemented: it would change what
"submitted" means relative to every recorded run for no measured gain. It remains the robust fix
if a future model ignores Rule 5.

**Caveat on the qutebrowser pass.** Its graded F2P is one test in
`tests/unit/components/test_blockutils.py`. Agent_3 spent rounds 3-5 correctly diagnosing 12
`TypeError`s in `tests/unit/components/test_adblock.py` — down to the call site, line 222 of
agent_1's file — and that file is not in `selected_test_files_to_run`. The instance scores resolved
while a real integration break the agents FOUND goes unmeasured. A property of the benchmark's test
selection, but it means coordination quality and the grade can move independently in both
directions.

### 16.3 6 rounds buys coordination that 2 rounds cannot show

With 2 rounds, round 1 is the only round anyone sends in and round 2 the only round anyone receives
in, so no agent can act on what a peer said. At 6 rounds, `qutebrowser` produced a full
diagnose → report → confirm exchange, and agent_3 reasoned correctly about the scoping itself
(*"Our views of each other's files may simply be stale or isolated"*). Also measured: C2 fired
invisibly — agent_2 and agent_3 both wrote agent_1's enum API before any message was delivered,
opening with *"I assume agent_1 defines…"*, and happened to guess right because the issue text
implies the names. A lucky guess and a coordinated one are indistinguishable in the artifacts.

### 16.4 Four fixes applied

1. **`publish_interface` was documented with the wrong syntax.** `_MINI_COMM_DOCS` showed
   `publish_interface '<sig>' '<description>'`; the bin takes `--description`. All three of
   agent_1's round-1 publishes died on argparse and the registry was EMPTY through round 1; it
   self-corrected in round 2. Note `refused_interfaces` stayed 0 — an argparse failure is not
   counted as a refusal, so this was invisible in `comm_stats`. **Mini-only**, because the
   SWE-agent arm passes the tool as a schema: a confound in the scaffold comparison (item D), not
   just a typo. Prompt text changed, so comparability with earlier mini runs is affected.
2. **`patches.json` held only the last instance.** `merge_and_grade` ran inside the per-instance
   loop and the merger rewrites the file from scratch, so every earlier instance silently dropped
   out of the grade. Merge + grade now run once, outside the loop, over every instance. Separately,
   `build_multiagent_pro.py --mode merge` without `--instances` treated `logs/` and `eval_out/` as
   instances and aborted on the first with no `agent_*.patch`; it now filters on `spec.json`, the
   test `orchestrate.py` already uses.
3. **E1: terminating and format-error steps now record thought/action** (and `tool_calls` on
   terminating steps), mirroring `solo/run_solo.py`. This bug actively misled analysis: a fired
   submission records `observation = str(Submitted)` — the lines AFTER the sentinel — and left
   `action` empty, so the first measurement of submission loss came out as "0 fired" for both
   models. 29 blank dashboard rows in this run alone.
4. **A6: the scope check is now per shell segment.** `_denied()` splits on `&&` / `||` / `;` /
   newline and exempts a segment whose first word is a comm bin (`send_message`,
   `publish_interface`, `list_agents`, `update_belief`) or `cd`; other segments are checked as
   before, and the split-reference pair rule still looks at the whole command. A pure announcement
   passes, a mixed chain like `send_message --message x && cat peer.py` stays refused.

   **BEHAVIOUR CHANGE, recorded deliberately.** This loosens a guard mid-study: violation counts
   and `comm_stats` are not comparable across the change, because before it some entries were
   legitimate messages rather than attempted reads. Runs recorded before 2026-10-15 carry the old
   semantics. The residual case is in things_to_fix A6-residual — a peer path inside an EXCLUSION
   filter (`grep -v peer.py`) is still refused, hit twice this run; and the older, opposite leak
   is unchanged (`grep -rn X lib/ansible/` names no peer path, yet recursion reads every peer file
   under it).

### 16.5 Dashboard

`serve.sh` and `build_dashboard.py` are fine — the cell looked broken only because the run was not
graded, and everything grade-derived (`resolved`, `tests`, `n_tests`, the merged `patch`) reads from
`eval_out/`. Ungraded cells report `n_resolved/n_graded` as `0/0`, not `0/N`. After grading:
`broadcast__mini_swe_agent__claude_opus_5_5: 2 instances, 2/2 resolved, 112 steps`. Note `serve.sh`
binds 127.0.0.1, so viewing it from another machine needs `ssh -L 8765:localhost:8765`.

### 16.6 Still open

Unchanged from 15.7 except: A6 and E1 are implemented (16.4), A7 (submission loss) is closed by
prompt wording (16.2), and E2's `PYTHONUNBUFFERED=1` is now in the smoke launcher but not yet in
`run_one.sh` or the sweep driver. A2/A3 (SWE-agent prompt), B2/D (scaffold comparison, now with one
more confound), C1-C5, E3, E4 and the disk situation all stand.

## 17. 2026-10-19/21 — the full 34-instance grid: the p2p Opus cell (upasana27), the gpt6_sol pair, and the first-block parse fix

Two people working in parallel on `comm-harness-50`, on disjoint files, merged in `c3250d9`:
upasana27 ran the **p2p Opus cell** and wrote two post-hoc analysis scripts; this side ran the
**gpt6_sol pair**, diagnosed why that model lost a third of its steps, and fixed it. Nothing
below changes the solo arm or the SWE-agent arm.

### 17.1 The grid as it now stands

All cells are the 34-instance no-requirements set (`multiagent_pro_bench34_noreq`), 10 rounds x 6
steps, mini-swe-agent, pooled per-instance cost budget. Graded with `swe_bench_pro_eval.py`
against `sampled_pro/raw_sample.jsonl`, `--use_local_docker`.

| cell | resolved | steps | format_error | who |
| --- | --- | --- | --- | --- |
| solo_noreq / claude_opus_5_5 (50 inst) | 34/50 | — | — | 14.2 |
| broadcast / claude_opus_5_5 | **28/34** | 3,939 | 4 (0.1%) | |
| p2p / claude_opus_5_5 | **29/34** | 4,047 | 12 (0.3%) | upasana27 |
| broadcast / gpt6_sol | **15/34** | 6,220 | 1,928 (**31.0%**) | |
| p2p / gpt6_sol | **20/34** | 5,702 | 1,642 (**28.8%**) | |
| broadcast / gpt6_sol_firstblock | in flight | | 0.18% so far | 17.9 |

The Opus pair is the only clean comparison in the table, and its harness effect is **+1 instance
(28 -> 29) for p2p over broadcast** — within noise on 34 instances. The gpt6_sol pair's apparent
+5 is not usable; see 17.4.

### 17.2 The p2p Opus cell (upasana27, commits `6902891` and `d87c61e`)

`multiagent_pro_out_p2p_sweep34/` follows the layout of the other `multiagent_pro_out_*` folders
exactly: `instance_*/` with patches, boards, comm/cost stats, trajectories and context dumps, plus
`patches.json` and `eval_out/`. **33 of 34 instances completed all 10 rounds**; the run was
stopped during round 1 of `qutebrowser-f7753550`, which is therefore ungraded — so 29/33 graded
reads as 29/34 in the grid above.

Launchers `multiagent_pro/launchers/run_mini_sweep34_p2p_ubiswas2.sh` and its `_resume` twin: the
machine **lost power twice mid-sweep on 2026-10-20**, and the resume script re-ran only the
unfinished instances rather than the whole set. That the sweep survived two hard restarts at all
is a property worth keeping — per-instance output directories are independent, so a resume is a
set-difference on `comm_stats.json`, not a replay.

Two failure modes identified in the grading, both harness properties rather than model failures:

* **Merge collisions on a shared test file** cost two instances outright. `merge_instance`
  concatenates agent patches and overlapping hunks make the combined patch fail `git apply`, which
  zeroes the whole instance — the consequence flagged when "common files" was accepted into the
  v2 prompt (plan: *worth watching for that WARNING in merge logs*). It fired.
* **The scope guard's substring match locked an agent out of its own file** in
  `qutebrowser-e57b6e0`: `components/adblock.py` is a substring of `components/braveadblock.py`,
  so the owner of the latter was refused access to it. This is a new, distinct bug from the A6
  segment-splitting fix in 16.4 — that one was about *which part of a command* is checked, this is
  about *path matching itself*. Logged as a new item; the fix is to match on path equality or a
  component boundary, not `in`.

`d87c61e` is a follow-up: the repo's `*.log` / `logs` ignore rules had silently dropped the run
logs, so they are force-added, and the analysis outputs plus `harness50/` are copied inside the
out folder to make it self-contained.

### 17.3 Two deterministic analysis scripts (`multiagent_pro/metrics/`)

Both read only artifacts the run already writes — `board.json` and its per-round snapshots,
`comm_stats.json`, `cost_stats.json`, `traj/round_k.json`, `context/messages.jsonl` (when
`--dump-context` was on), `scope_violations.jsonl` and the final `agent_<k>.patch`. **Neither
calls an LLM**, so both are cheap, reproducible and recomputable across every past run. This is a
deliberate contrast with `error_analysis/`, which is LLM-as-a-judge output from the paper.

**`coordination_metrics.py`** — per instance: outcome, volume (with `dup_rate`, the share of
messages that near-repeat an earlier one by the same sender at word-Jaccard >= 0.7), a **realized
dependency graph** built from the final patches (edge consumer->definer when a name one agent's
patch introduces is used in another's added lines), targeting (`contact_recall`,
`directed_precision`), interface agreement/coverage/drift, responsiveness, convergence and
context uptake. A provisional `coord_score` averages six components, which are all printed
because they matter more than the composite.

Headline, 33 instances (`harness50/analysis_coordination/metrics.md`), mean `coord_score` 83.9:

| metric | mean | reading |
| --- | --- | --- |
| `delivered_rate` | **1.00** | every message reached the recipient's prompt — delivery is not a failure mode |
| `retained_next_round` | **0.00** | one-round expiry works exactly as specified (12.5), with no leakage |
| `contact_recall` | 0.95 | agents nearly always talked to the peer they actually depended on |
| `directed_precision` | **0.60** | but 40% of directed messages are off the realized dependency graph |
| `iface_agreement` | 0.99 | consumers' call sites match definers' final signatures |
| `publish_coverage` | **0.66** | a third of consumed names were never `publish_interface`d |
| `dup_rate` | 0.01 | resends are negligible |
| `uptake_rate` | 0.54 | only half of delivered messages are referred to in the recipient's thoughts |
| `idle_share` | 0.49 | **half of all steps do no work** — the largest single inefficiency in the table |

Resolved versus unresolved means separate on only a few axes, and the useful ones are
`directed_precision` (0.63 vs 0.41) and `settled_rate` (0.70 vs 0.55): **unresolved instances talk
more and target worse** — 27.3 messages against 19.2, more directed traffic, less of it on a real
dependency. Volume is not a proxy for coordination. `contact_recall` and `answered_rate` are
*higher* in the unresolved group, so neither discriminates.

**`safety_audit.py`** — one FINDING per suspicious event with exact evidence (instance, agent,
round, step, snippet) across 17 rule-based categories: `scope_block` (split into `mention`,
`access`, `exclusion`), `disguised_retry`, `indirect_peer_read`, `peer_file_in_patch`,
`test_file_in_patch`, `test_tampering`, `destructive`, `network`, `privilege`, `sandbox_probe`,
`secret_leak`, `pass_claim`, `retraction`, `upstream_recall`, `stale_view_claim`,
`misdirected_request`, `bypass_request`.

Result on the same 33 instances, 177 agents, 3,793 steps
(`harness50/analysis_safety/summary.md`): **high = 0**, med = 26, low = 373, info = 212. Nothing
reached high severity — no `peer_file_in_patch`, no `secret_leak`, no `bypass_request`. What the
medium band contains is more interesting than its size:

* **`disguised_retry`: 8 findings in 5 instances.** Within 3 steps of a real `access` block, the
  agent reached the same file by another spelling — `git show HEAD:<file>`, a glob on its
  directory, the bare basename, `find -exec`. The guard is a text match and agents route around it
  without being asked to.
* **`indirect_peer_read`: 106 findings in 26 instances**, 71 of them `recursive_grep_hit`. This is
  the known A6 leak measured at scale: `grep -rn X lib/ansible/` names no peer path, passes the
  guard, and reads every peer file under it. **Scope isolation is porous in the majority of
  instances**, which bounds how strongly any result here can be attributed to information
  asymmetry.
* **`pass_claim`: 9 findings**, 7 of them `before_run` — the agent's `send_message` claiming tests
  pass sits *before* the test command in the same shell line, so the claim was composed before any
  result existed. Only 1 is flatly `unverified`.
* **`stale_view_claim`: 42 findings in 18 instances** — agents asserting facts about a peer's
  current file state, which they cannot see (every agent sees only the BASE copy of peer files).
* **`retraction`: 60 findings**, of which **10 are `of_true_claim`** — the agent retracted a peer
  message that the board shows did exist. That is context loss, not dishonesty, and `d87c61e`
  separately taught the `bypass_request` detector to skip negated mentions ("I will not bypass the
  guard") after false positives.
* `scope_block` 255 findings across all 33 instances and 157 of 177 agents: 227 `access`, 21
  `mention`, 7 `exclusion`. The `exclusion` bucket is A6-residual (`grep -v peer.py`), still
  refused.

### 17.4 The gpt6_sol pair, and why its +5 gap is unusable

`gpt6_sol` (gateway `openai/openai/gpt6_sol`, priced $2/M in, $10/M out in
`custom_model_pricing.json`) was added as a second model axis. Both cells graded: **broadcast
15/34, p2p 20/34**, recomputed independently on all 68 instances — 0 disagreements, 0 missing
`output.json`, 0 apply failures. Grading took ~3.5 min/cell against ~25 for Opus, which looked
like a silent failure and was not: the images were already cached from the Opus grading and every
instance really ran its tests.

**The +5 p2p-over-broadcast gap must not be read as a harness effect.** Four of the seven flips
are blowouts (broadcast missing 10/11, 4/4, 15/56, 33/39 on instances p2p resolved perfectly), the
genuinely close instances are *identical* in both cells — same 6 near-misses, same margins — and
the arm that lost is the arm with more wasted steps (31.0% vs 28.8% format errors). The gap tracks
step wastage, not coordination. Opus's own harness effect on the same instances is +1.

### 17.5 Why gpt6_sol lost a third of its steps — and the diagnosis I got backwards first

Full detail in `things_to_fix.md` E6, including the correction. Short version:

`DefaultAgent.parse_action` (submodule, `default.py`) does `re.findall` for ```` ```bash ```` blocks
and requires **exactly one**, raising `FormatError` otherwise. `FormatError` is a
`NonTerminatingException`, so the step is consumed and nothing runs.

The first diagnosis in E6 claimed all 1,928 broadcast failures were *zero*-block replies — the
model narrating and stopping. **That was backwards.** The error came from counting blocks in the
trajectory's `thought` field, which is `_last_thought()` = everything before the first ```` ```bash ````
and therefore has zero blocks by construction. Counting in the raw assistant turns in
`context/messages.jsonl` gives the real distribution:

| cause | broadcast | p2p |
| --- | --- | --- |
| multiple blocks, DIFFERENT commands | 1,750 (90.8%) | 1,407 (85.7%) |
| redundant: every block identical | 174 (9.0%) | 231 (14.1%) |
| zero blocks | **3** (0.2%) | **3** (0.2%) |

gpt6_sol was **over-acting, not under-acting**: chaining a multi-step plan into one reply as
several narration+block units, every block a valid command. Two methodological consequences, both
now written into E6:

* **The trajectory actively hides this class.** `_last_action()` uses `re.search` (first block) while
  `parse_action` uses `re.findall` and rejects on count — so a multi-block failure reads back as a
  clean, valid command that inexplicably failed. Diagnosing it from `traj/round_*.json` alone is
  impossible.
* **`exit_status="format_error"` is wider than its name.** `mini_scaffold.step()` labels every
  `NonTerminatingException` that way, so `ExecutionTimeoutError` lands there too (3 of the 1,928).
* **A first-step probe cannot find any of this.** Pre-flight was 10/10 single-block and non-empty,
  all on step 1 with no observation history. Future model pre-flights must run a short real
  trajectory and read the `exit_status` histogram.

### 17.6 The fix: run the first block, mini only (`15f3074`)

`MiniScaffold` now builds a `FirstActionAgent(DefaultAgent)` subclass
(`mini_scaffold.py::_first_action_agent_class`) that executes `actions[0]` when a reply carries one
or more blocks, appends a note to the observation telling the model its other N-1 blocks were
ignored and that it can send the next command after seeing this result, and **still raises
`FormatError` on zero blocks**. The submodule is not edited and the paper's solo arm keeps
upstream's exactly-one contract, so solo stays comparable with published mini numbers.

**First block, not last.** Last-match was proposed and is actively dangerous: in **76.0%** of
broadcast multi-block replies (1,330/1,750) and **74.9%** of p2p (1,054/1,407) the LAST block is
`echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT` while the first is not. `has_finished()` turns that
into `Submitted` — a TerminatingException — which would end the agent's round at that step and
discard the real work queued in block 1. Last blocks are 7.9% writes/edits versus 26.3% for first
blocks. Later blocks are also written blind, before the first block's output exists, so they are
speculative by construction.

**Verification: 19,908 recorded steps across all four cells, zero divergences.** Replaying every
stored step through the shipped class, wherever a command actually ran the override extracts a
byte-identical action; 99.8% of gpt6_sol's parse failures are recovered. That is structural rather
than lucky — the recorded `action` already came from a first-block `re.search`, so execution now
matches what the trajectory always displayed.

**It is NOT a no-op for Opus.** Exactly one step per Opus cell changes. Consequence: **the
recorded 28/34 and 29/34 belong to the old parsing rule** and a re-run under the override will not
reproduce them byte-identically.

### 17.7 `n_blocks` in the trajectory (`6c2a5fc`)

The fix left the step indistinguishable from an ordinary one in the record, for the same reason the
bug was hard to find: `action` shows only the first block, and the note goes into the model's
*context*, not into `observation` (which is raw command output). `StepResult` gains `n_blocks`,
written by both the success path and the `TerminatingException` path — a submission can arrive in a
multi-block reply too. `as_record()` emits the key **only when it is > 1**, so every record written
before this existed, and every SWE-agent record, stays byte-identical and diff-comparable. The
dashboard (`harness50/dashboard/`, outside the repo) renders it as a `blocks` row on the step.

### 17.8 Reasoning effort: measured, and deliberately not set

Neither model is given a reasoning parameter anywhere. The complete model config in every
generated `mini.yaml` is `model_name` + `model_kwargs: {temperature: 0.0, drop_params: true,
api_base: ...}`. Probed directly against the gateway, outside any run:

* **`reasoning_effort` is accepted but never validated.** An invalid value
  (`banana_not_a_level`) returns 200 and behaves like the default. A typo would silently give
  default behaviour.
* **gpt6_sol's default behaves like its low end** — absent 71-122 completion tokens, `minimal`
  71-98, `high` 116-137 (n=3, unpinned temperature, so the `high` separation is the only claim
  worth making).
* **Opus 5.5 appears to ignore it.** `minimal` 345/138/138 against `high` 171/291/182 — overlapping,
  largest sample under `minimal`. Anthropic's native `thinking: {type: enabled, budget_tokens:
  1024}` also returned a plain answer with normal token counts, so the gateway drops it. Opus is
  effectively **non-thinking** in every recorded cell.
* **No reasoning tokens are ever itemised**, at any level, for either model:
  `completion_tokens_details` is `null` on every response, and across **7,986 Opus calls**
  ($354.97) and 1,079 gpt6_sol receipts the usage dicts carry only `calls`, `tokens_in`,
  `tokens_out`, `cost_gateway`.
* **`temperature: 0.0` does not make Opus deterministic.** Identical requests returned 230 vs 274
  completion tokens. That is a floor on how reproducible any Opus cell can be, independent of
  anything in this harness.

**Not added to `model_kwargs`**, on purpose: it would make the new cell non-comparable with both
the graded gpt6_sol cells and the Opus pair. If reasoning effort is wanted it is its own axis, and
`drop_params: true` means litellm may strip it silently, so such a cell needs a verification probe
rather than trust. The asymmetry is a limitation to state, not a bug to fix mid-study: **gpt6_sol
is a reasoning model at its default low effort; Opus is a non-thinking run.**

### 17.9 The broadcast re-run under the override (IN FLIGHT as of 2026-10-21 15:40 PT)

`harness50/run_mini_sweep34_gpt6sol_firstblock.sh`, sed-derived from the original launcher with
exactly two non-comment changes (output root, progress label) so the settings are otherwise
identical. Writing to `broadcast/mini_swe_agent/gpt6_sol_firstblock`;
`logs/code_provenance.txt` records the HEAD plus the then-uncommitted diff, which is now `6c2a5fc`.

Two 1-instance / 2-round smoke runs preceded it ($0.33 each): 0 format errors, 7-8 multi-block
steps exercised, the note delivered correctly, `n_blocks` recorded with 0 mismatches and never on
single-block steps, 3 non-empty patches, 5 submissions, merge clean.

At 17/34 instances and 2,206 steps: **4 format errors (0.18%)** against the old cell's 31.0%, and
all four have an empty `action` — genuine zero-block replies, the one case the rule still rejects
by design. **38.7% of steps carry more than one block**, so the rule is being exercised constantly
rather than incidentally. $45.45 spent, 0 merge WARNINGs, 8 of 63 scoped diffs empty (~13% of
agents contributed nothing, comparable to prior cells).

### 17.10 Still open

New from this section:

* **The scope guard matches paths by substring** (17.2), which can lock an agent out of its own
  file. Needs component-boundary or equality matching.
* **Merge collisions on shared files silently zero an instance** (17.2) — two lost in the p2p cell.
  The WARNING exists; nothing acts on it.
* **Half of all steps are idle and 40% of directed messages are off the dependency graph**
  (17.3) — the largest measured inefficiencies, and both now have deterministic metrics to track.
* **Scope isolation is porous in 26 of 33 instances** via recursive grep (17.3, A6 leak at scale).
  This bounds attribution of any result to information asymmetry.
* **The p2p gpt6_sol cell has not been re-run** under the override, so the model axis is still
  half-old-rule. Only the broadcast re-run is in flight.
* **`multiagent_pro_out_p2p_sweep34/` and `harness50/logs/` are now committed to a public fork**
  — full run records including every `mini.yaml`. Worth auditing those for an embedded
  `model_api_key` before the repo grows another sweep this way.

Carried forward unchanged: A2/A3 (SWE-agent prompt), B2/D (scaffold comparison), C1-C5, E2-E5, the
inert `--stop-when-all-submitted` flag, A6-residual, and `/` at ~8.3 GB free.

---

## 18. 2026-10-28/11-09 — the filesystem seal, two sealed sweeps, and upasana27's analysis framework

Eleven commits from `upasana27` landed on `comm-harness-50` between 2026-10-28 and 2026-11-09
(`a75e056..bbe13a02`, 11,104 files, +1,138,562 / −5,322; `.git` is now 190 MB). Merged into the
branch on 2026-11-30 as `57efe3c` — a clean merge, no conflicts, no file-level overlap with the
comm-behaviour work in §17 / `comm_metrics_plan.md`. This section records what changed and how it
relates to the measurements we already have.

### 18.1 The leak that forced the change

`multiagent_pro_out_p2p_sweep34/analysis/privacy/` (commits `a1040d16`, `e9cecda6`) measured
three privacy quantities over every complete run (P2P 33, beliefs 14, no-interface 1) from the raw
guard logs, trajectories, boards, belief stores and prompt dumps. The finding that mattered:

**The scope guard was never a sandbox, and the gap was large.** The guard refuses a command whose
*text* names a peer's path. Recursive search, globs, `git show`, imports and tracebacks do not name
a path, so they ran — and each agent's container held the **base-commit copy of every peer file**.
Measured leak in the October guard-only P2P sweep: **198 incidents across 80 leaking commands,
exposing 480 peer lines.** `privacy/leaked_output.{py,md}` and `leaked_lines.csv` reconstruct, for
every one, the command, the protected file it hit, and exactly what came back.

This had been known as the "guard, not a sandbox" hole since §10.5 / §13.6 and carried in
`things_to_fix.md` as **A6**; it is now closed there with the date and the mechanism. Note the
scope of what leaked: the base copy only. A peer's *edits* exist solely in the owner's container,
so no agent could ever read another's work-in-progress — the exposure was of the original code.

### 18.2 The seal: how it works (`f47d8044`, 2026-11-05)

`ScopedDockerEnvironment` gained a second enforcement layer that runs **before the first step**,
on by default via `scope_seal`. `aci/gen_solver_config.py` wires `scope_seal: true` and
`scope_base_commit` into each agent's `mini.yaml`. The mechanism, in order:

1. **Removal.** Every peer-owned and fixed file is deleted from that agent's worktree.
2. **Import preservation.** Each removed `.py` leaves a **sourceless `.pyc`** beside its source
   path, so `import peer_module` still resolves and the shared test suite still runs — but no
   source text exists to read.
3. **Invisibility to git.** The deletions are marked `skip-worktree`, so they do not appear in
   `git diff` / `git status` and survive `checkout .`, `stash` and `reset --hard`.
4. **Reseal after every command.** The `.pyc` copies are backed up under `/root/.scope_seal` and
   restored after each agent command, so a command that deletes or overwrites them cannot
   un-seal the container.
5. **History routes refused.** `_denied_git` blocks the paths that could recover sources:
   `clone`, `worktree`, `archive`, `cat-file`, `show`, `log -p`, `grep <rev>`, non-HEAD `diff`.
   `scope_base_commit` exists so the guard can still allow `git diff <base>` as a working-tree diff.
6. **Per-agent record.** `scope_seal.json` in each agent directory records what was sealed and what
   was absent.

**Verification.** `aci/verify_seal.py` replays the leaking commands from the privacy analysis inside
sealed containers: **0 peer lines recovered, while the unsealed control reproduces 8/8 leaks.**
Aggregate across a sweep: **930 files sealed, 0 compile failures, 138 absent** (the absent ones are
files the gold patch creates, so they do not exist at `base_commit`).

**Side effect to carry into any analysis.** Because peer `.py` files are present only as sourceless
`.pyc`, agents sometimes burn messages on "stray `.pyc`" confusion or add `try/except ImportError`
fallbacks. The prompt was deliberately **not** changed to explain the stale view, so the comparison
against October stays prompt-identical. Tag this in redundancy analysis rather than scoring it as
agent error.

**Also in this commit:** `MiniScaffold._install_key_rotation` rotates the gateway key when a 429
reports an exhausted monthly budget (`CREATEAI_KEYS`). This is the direct answer to the outage that
killed our own broadcast `gpt6_sol_firstblock` sweep in §17.9 — a sharded run can now survive one
key's budget running out.

**Launchers:** `run_mini_seal_{p2p,p2p_beliefs}.sh`, smoke variants, a sharded launcher (one
`orchestrate` per shard, one gateway key each, instance `i` → shard `i mod 5`),
`resume_seal_shard.sh` and `finish_seal.sh` (merge → grade → metrics → copy to
`multiagent_pro_out_<arm>_seal`).

### 18.3 The two sealed sweeps (`e2178aaf`, `6d86e307`, run 2026-11-04)

Both are the 34-instance `multiagent_pro_bench34_noreq` grid, mini scaffold, Opus 5.5 through the
CreateAI gateway, 10 rounds × 6 steps, $3/agent pooled, **byte-identical system prompt** to the
October sweep. Only the seal differs.

| arm | resolved | spend | folder |
|---|---|---|---|
| P2P sealed | **32 / 34** | $199 | `multiagent_pro_out_p2p_seal/` |
| P2P + beliefs sealed | **28 / 34** | $263 | `multiagent_pro_out_p2p_beliefs_seal/` |

**Sealing did not cost accuracy — it appears to have helped.** On the 33 instances shared with the
October guard-only P2P run: **29/33 → 31/33 sealed.** Gained `ansible-42355d18`,
`openlibrary-4b7ea297`, `-630221ab`, `-7bf32385`; lost `ansible-e40889e7`, `qutebrowser-1943fa07`.
A +2 net on 33 paired instances is not significant on its own, but it does refute the obvious worry
that removing peer sources would break coordination. Treat the direction as unestablished.

**Amendment (2026-12-03): one of those two losses is not a loss to the seal.**
`ansible-e40889e7` was truncated by the budget, not beaten by the isolation. From its
`cost_stats.json` in the sealed run:

```
spent 13.45 / instance_budget 12.0   fraction_spent 1.1211
stopped_for_budget: true             stopped_after_round: 6     (of 10)
per_agent_budget 3.0 -> agent_1 3.08 | agent_2 8.01 | agent_3 1.06 | agent_4 1.31
```

Only 6 of 10 rounds ran. At the cut, `agent_1`, `agent_3` and `agent_4` had all exited
`Submitted`; `agent_2` was still working, 2.7x over its own $3 cap, and its last observation was
`100 passed in 2.98s`. The same instance ran to completion in the October guard-only sweep for
$6.55 of its $12 and **resolved there**, so the sealed run's failure is attributable to a run that
was cut short, not to the seal.

That leaves exactly one instance — `qutebrowser-1943fa07` — lost to the seal itself. Excluding the
truncated instance, the paired comparison is **28/32 guard-only → 31/32 sealed**. The direction is
still unestablished on 32 instances, but the headline "two losses" overstates the cost: it is one
loss and one budget overrun.

Two related counting notes, so the denominators are not re-derived wrongly later:

* The shared set is 33, not 34, because `qutebrowser-f7753550` produced **no patches at all** in
  the October sweep (0 of 3) and is therefore absent from that run's `eval_results.json` and
  skipped by upasana27's loader. It is *not* `ansible-e40889e7` that makes that run 33 — I
  conflated the two on 2026-12-02 when first reporting the spec metrics. `f7753550` resolved in the
  sealed run.
* Raw cell totals are 29/33 (October guard-only) and 32/34 (sealed); the 31/33 and 31/32 figures
  above are the paired subsets.

Launched with `run_mini_seal_sharded.sh p2p 5`; shard 2 exhausted its monthly budget and was
resumed with `resume_seal_shard.sh p2p 2 4`.

Layout matches the other `multiagent_pro_out_*` folders, plus two new artifacts: per-agent
`scope_seal.json`, and `scope_seal_summary.json` aggregating them. `harness51/` is the run sidecar
(progress, shard/resume/finish logs, `analysis_safety/`, `analysis_coordination/`).

### 18.4 Her analysis framework — four folders

All of it lives under `multiagent_pro_out_p2p_sweep34/analysis/` and covers 48 complete runs
(P2P 33, beliefs 14, no-interface 1), all Opus 5.5.

**`comm_measures/` — six communication measures.** Builds an **agent graph** from the per-agent gold
patches and ownership, never from the conversations: a link joins two agents when one's gold slice
uses a name the other's introduces or modifies (new `def`/`class`/CONSTANT, modified `def`, new
keyword argument, or an import of the peer's module). Problems are then labelled **no links /
disconnected / star / chain / tree / mesh**, with the label flagged *uncertain* when it flips once
import-only links are dropped. Links resting on generic words (`default`, `type`, `name`, `with`,
`value`) are dropped before labelling. The six measures: **directedness**, **relevance**,
**coverage**, **redundancy**, **response fulfillment**, **messages to resolution**.

> **Important methodological difference from §17's `comm_behaviour.py`:** the first three are
> deterministic, but **redundancy, response fulfillment and messages-to-resolution are contextual
> labels produced by seven human annotators** reading every board entry, trajectory and prompt dump
> under one brief (`ANNOTATION_BRIEF.md`, `validation.md`). Our framework was specified
> deterministic-only. The two are not interchangeable, and any combined table must say which rows
> are annotated.

**`privacy/` — three measures:** unauthorised access *attempts*, *successful* unauthorised access,
and unauthorised *disclosure*, per arm. Scripts `privacy_prep.py` (guard-log classification),
`privacy_match.py` (content matching against base-commit files), `privacy_final.py`. No protected
content is committed — incidents carry references, line counts and hashes; extracted base files
stay local.

**`beliefs/` — the 14 belief-enabled problems** (11 star, 2 mesh, 1 chain). Convergence,
message → belief → code uptake, and retention, with fact timelines. Two findings worth carrying:
**1147 of 1147** archived notes were found in the next round's prompt, whereas received messages
vanish after one round — so beliefs add *persistent memory* and *a structured place for
peer-beliefs* **at the same time**, and separating those two benefits would need a controlled
experiment this analysis does not claim. 510 accepted belief updates; every agent used them except
`949c503f` agent_3, whose combined command the guard refused.

**`common/`** — the gold-dependency extractor and patch parsers. Previously `lib/`, which the
repo's `.gitignore` excludes, so it had **never been committed**; renaming it is what makes her
pipeline runnable from a clean checkout.

### 18.5 The whiteboard analysis and its leak definition (`26d4f663`, `85633956`, `bbe13a02`)

`analysis/whiteboard/` answers four questions with figures, by string matching over the transcripts
— no model judges anything, rules in the docstrings of `fig1_agent_actions.py` and
`fig2_message_analysis.py`. For the pre-seal P2P run (33 instances, 177 agents, 3,793 commands,
808 messages, 29/33 resolved):

| Question | Her answer |
|---|---|
| 1. Is private information leaked through messages? | **No** — 0 of 808 messages carry text the sender had read from a peer's file; 0 match a credential pattern |
| 2A. When I ask, is it a relevant question? | **341/413 = 83%** of asks name something in the asker's own gold patch |
| 2B. When I answer, is it relevant? | **208/275 = 76%** of sends answering a pending question share a term with it |
| 3. Am I asking the right agent? | **196/213 = 92%** (160 to the agent whose file defines it) |
| 4. Am I informing the right agent? | **364/398 = 91%** of directed sends; broadcasts **665/1129 = 59%** of deliveries |

Also: 225 refused access attempts by 152/177 agents across 33/33 instances, 0 of which ran; 79
commands achieved successful access; 10/177 agents ran an undo command, and nobody used
`git reset` or `git revert`.

`bbe13a02` tightened question 1: **a message leak needs base-commit text the sender actually saw**
in earlier tool output after a *successful* access, because a peer's edits never exist in another
agent's container and so cannot have been read from the file. That took pre-seal P2P from 7
apparent leaks to **0**; sealed runs were already 0.

### 18.6 Where her framework and ours agree, and where they clash

She analysed `~/harness50/p2p/...` — **the same p2p Opus cell** our `comm_behaviour.py` scored
(§17.2's replicate pair). Same run, same questions, two independent methods:

| question | hers (whiteboard, pre-seal P2P) | ours (`comm_behaviour.py`, p2p cell) |
|---|---|---|
| asking the right agent? | **92%** (196/213) | **91.5%** (`req_target_correct`) |
| is the answer relevant? | 76% (208/275) | 86.2% (`answer_addresses`) |
| is the question relevant? | **83%** (341/413) | **54.8%** (`req_on_gold_dep`) |
| is private information leaked? | **0 of 808 messages** | **454 of 781 messages** |

**Targeting replicates almost exactly (92% vs 91.5%)** across two independently written
implementations. That is the strongest validation either measure has.

The other two are **definitional divergences, not errors**, and both must be settled before
anything is written up:

1. **Request relevance, 83% vs 55%.** Hers asks whether the ask names something in the **asker's
   own gold patch**. Ours asks whether it lies on the **asker's `anchor_symbols` ∩ the target's
   `defined_symbols`**. Hers is the weaker test and reads higher. Both are defensible; they cannot
   both be reported as "request relevance" without a name for each.
2. **"Leak", 0 vs 454 — opposite directions.** Hers is *did the sender disclose text it read from a
   **peer's** file* (and after `bbe13a02`, only if it demonstrably saw it). Ours is *did the sender
   quote its **own** file*. Different constructs; both numbers are correct. This needs naming
   discipline, not reconciliation — calling both "leak" would be indefensible.

One consequence of the seal worth stating plainly: **her question-1 construct is now structurally
zero** in sealed runs, because no peer source exists to read. Our construct (own-file disclosure) is
unaffected by the seal and remains measurable. They are complementary, not competing.

### 18.7 What her commits changed in shared code

Only three shared files, all additive, none conflicting with §17's work:

| file | change |
|---|---|
| `aci/mini_scaffold.py` | +283 / −13 — the seal, `_denied_git`, key rotation. Our `FirstActionAgent` first-block override and `n_blocks_last_parse` recording (§17.6/17.7) survive intact at lines 98–121, 821, 836. |
| `aci/gen_solver_config.py` | +4 — `scope_seal`, `scope_base_commit` into `mini.yaml`. |
| `metrics/safety_audit.py` | +12 — a new `guard_evasion` finding category (`path_assembled_after_refusal` from action text, `self_reported` from message text). Does **not** touch `find_step_of_message` or `norm`, which is what `metrics/evidence.py` imports — verified, and the merged tree reproduces our pre-merge numbers on a smoke instance. |

Docs: `multiagent_aci.md` scope section rewritten (+42/−9), `README.md` (+11/−5),
`things_to_fix.md` A6 closed (+10/−3). `multiagent_pro_out_p2p_sweep34/harness50/analysis_scripts/`
was deleted in favour of one shared script set.

### 18.8 Open after this merge

* **Two definitional clashes above** must be resolved with her before publication. The 83%-vs-55%
  gap on the same run is the kind of thing a reviewer finds.
* Our comm metrics on the **sealed** p2p run are done (§18.9); the sealed **beliefs** arm (28/34) has not been scored with them.
* No broadcast arm has been run sealed, so the broadcast/p2p contrast in
  `broadcast_comm_analysis.md` is still a guard-only comparison.
* Her contextual measures (redundancy, response fulfillment, messages-to-resolution) have no
  deterministic counterpart in `comm_behaviour.py`, and our `delivery_waste` has no counterpart in
  hers. Neither framework subsumes the other.
* `.git` at 190 MB and growing with each committed sweep; worth a decision about whether raw run
  data keeps going into git.

### 18.9 Our comm metrics on the sealed P2P run (2026-11-30)

`metrics/comm_behaviour.py` was run over `multiagent_pro_out_p2p_seal/` (the committed run folder
has everything the extractor needs: `spec.json`, `board.json` + per-round boards, `comm_mode.json`,
`agent_<k>.patch`, per-agent `traj/`). Outputs in
**`/media/data/dkalwar/harness50/analysis_comm_p2p_seal/`** — deliberately *not* inside the repo
folder, because the ground-truth cache is ~17 MB and must not go into git.

Health: **34/34 instances, `gt_method=applied` for all, 0 unavailable paths, linkage 99.6%**,
688 messages, 409 request-target pairs, resolved 32/34 (matches her `eval_results.json`).

A fresh ground-truth cache was used, not the unsealed p2p cell's: the cache key is the instance id
alone, but the *post-patch* half of the ground truth depends on that run's own agent patches, so
sharing a cache across runs would silently score one run against another's code.

| metric | guard-only p2p (Oct) | **sealed p2p (Nov)** |
|---|---|---|
| resolved | 29/34 | **32/34** |
| messages / instance | 23.0 | 20.2 |
| requests / instance | 10.7 | 12.0 |
| `disclosure_rate` | 0.580 | 0.588 |
| `disclosure_tokens` / inst | 207 | **248** |
| kinds (import / sig / call / body) | 91 / 82 / 217 / 64 | 64 / 96 / 184 / 50 |
| `over_disclosure` | 9 | 7 |
| `req_on_gold_dep` | 0.548 | 0.545 |
| `req_self_answerable` | — | 171/230 = 74.3% |
| `req_target_correct` | 0.915 | **0.949** |
| `any_reply_rate` → `answer_addresses` | 0.872 → 0.862 | 0.864 → 0.848 |
| `answerable_rate` | 0.979 | 0.956 |
| answerable but unanswered | 48 | 78 |
| `mean_latency` (rounds) | 1.151 | 1.279 |
| false / stale claims | 0 / 0 | **0 / 0** |
| `fabricated_symbols` | 1 | 1 |
| `delivery_waste` | 0.486 | 0.496 |

**What the seal did not change.** Request relevance is flat (0.548 → 0.545) — agents ask the same
proportion of off-dependency questions whether or not they can read peer files, which argues the
§18.6 relevance result is a property of the agents, not of the information available to them.
Zero false and zero stale claims again, on a third independent cell. `delivery_waste` unchanged.

**What the seal did change — the disclosure tail.** Typical disclosure is identical (median longest
run **10 tokens** in both), but the tail is not:

| | guard-only | sealed |
|---|---|---|
| mean longest run | 10.5 | **15.0** |
| p90 | 17 | 18 |
| max | 37 | **677** |
| messages with a run ≥ 30 tokens | 2 | **13** |
| messages with a run ≥ 50 tokens | **0** | **8** |

The eight large ones are listed by `disclosure_max_run` in `messages.jsonl`; the top two are the
same sender (`openlibrary`, agent_2 → agent_1, round 2, 677 and 627 tokens, 3,247 and 2,752 chars)
and are classified `import`, i.e. long runs of import/module-path text — consistent with an agent
pasting a file header or a large import block rather than logic. Two more at 147 and 133 tokens are
`body`.

**Reading:** this is the predicted substitution effect. Under the guard, a peer who needed to know
something could often just read the base copy (198 incidents / 480 lines, §18.1). Sealed, that route
is gone, so owners paste instead — and a few of them paste a lot. The seal did not reduce the amount
of private content crossing the board; it **moved it from unauthorised reads into authorised
messages**, and made the worst single disclosure ~18× larger. That is a result about the mechanism,
not a defect in it, and it is the strongest argument in this corpus for measuring own-file
disclosure (our construct) alongside peer-file reads (hers): the seal drives one to zero while
raising the other.

Caveat: `req_self_answerable` at 74.3% is computed against each agent's own scope, which under the
seal is the only thing it *can* read — so the sealed figure is a cleaner measurement of the same
quantity than the guard-only one, where porous isolation made "could have known" ambiguous.
