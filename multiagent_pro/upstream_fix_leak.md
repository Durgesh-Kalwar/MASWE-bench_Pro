# Upstream-fix leak: agents can read the real fix

Found 2026-12-19, in the DeepSeek p2p sweep on bench34. Status: **fixed for the mini scaffold
by `--seal-upstream`** (2026-12-19); SWE-agent is still open. Part 1 is the finding. Part 2 is the
sealed variant.

---

# Part 1. The finding

## Summary

An agent working on an instance can read the commit that solves it, by two routes:

1. **Git history in the image.** The repo at `/app` is a full clone with its remote branches and
   tags. The fix commit is present in **34 of 34** bench34 images, reachable from 5-300 refs, with
   1,121-17,395 commits newer than the base commit.
2. **The internet.** Solver containers run on Docker's default network, so `curl` to GitHub works.

DeepSeek used both. In its p2p sweep (25/34 solved), agents were shown lines of the gold patch on
24 of 34 instances, and 13 of the 25 solved instances had at least a quarter of its new lines
printed to an agent. **The 25/34 is not a usable score.**

## Who is affected

"Gold lines seen" means an upstream lookup printed lines the gold patch adds **and that are not
already somewhere in the base code**. Fixes often move or re-indent existing code, so counting
every added line would overstate the exposure.

| run | solved | any gold line seen | >= 25% seen | >= 50% seen | solved with >= 25% seen |
|---|---|---|---|---|---|
| DeepSeek p2p, cumulative | 25/34 | 24 | 16 | 10 | 13 |
| DeepSeek broadcast, cumulative (stopped early, ungraded) | - | 7 | 6 | 3 | - |
| DeepSeek smoke, default temperature (5 instances) | 4/5 | 4 | 2 | 2 | 2 |
| DeepSeek smoke, temperature 0 (5 instances, 3 graded) | 2/3 | 1 | 1 | 0 | 0 |
| qwen36 p2p | 7/34 | 1 | 1 | 1 | 0 |
| qwen36 broadcast | 11/34 | 1 | 1 | 0 | 0 |
| qwen36 p2p + beliefs | 7/34 | 0 | 0 | 0 | 0 |
| Opus 5.5 p2p / broadcast | 29 / 28 | 0 | 0 | 0 | 0 |
| Opus 5.5 p2p sealed / beliefs sealed | 32 / 28 | 0 | 0 | 0 | 0 |
| GPT6 Sol p2p / broadcast | 20 / 15 | 0 | 0 | 0 | 0 |

("Sealed" in the Opus rows is the older seal, which hides only teammates' files.)

- **DeepSeek:** do not compare these scores with any other model, or its p2p with its broadcast.
- **qwen36:** the two instances where gold lines appeared (ansible-3b823d90 in p2p,
  openlibrary-c506c1b0 in broadcast) both failed, so no solve is in question.
- **Opus and GPT6 Sol:** no sign of it. The route was open to them too; they did not take it.
- **Not measured:** the solo Opus run. Its trajectories have a different layout, and a command
  search found one instance querying upstream refs.

## DeepSeek p2p, per instance

Share of the gold patch's new lines that upstream lookups printed.

| instance | result | new gold lines seen |
|---|---|---|
| ansible-5640093f | solved | 15/16 (94%) |
| ansible-b748edea | failed | 102/114 (89%) |
| ansible-8127abbc | solved | 69/81 (85%) |
| ansible-42355d18 | solved | 31/39 (79%) |
| ansible-395e5e20 | solved | 77/106 (73%) |
| ansible-a02e22e9 | solved | 15/21 (71%) |
| ansible-3b823d90 | failed | 16/23 (70%) |
| ansible-b8025ac1 | solved | 45/68 (66%) |
| ansible-e40889e7 | solved | 117/194 (60%) |
| ansible-cb94c0cc | solved | 11/21 (52%) |
| openlibrary-4b7ea297 | solved | 53/123 (43%) |
| qutebrowser-e5340c44 | solved | 34/85 (40%) |
| openlibrary-c506c1b0 | solved | 47/125 (38%) |
| openlibrary-7f6b722a | failed | 73/195 (37%) |
| openlibrary-b112069e | solved | 21/70 (30%) |
| ansible-949c503f | solved | 19/69 (28%) |
| openlibrary-6fdbbeee | failed | 15/82 (18%) |
| openlibrary-72321288 | solved | 2/25 (8%) |
| openlibrary-d109cc7e | failed | 6/126 (5%) |
| qutebrowser-46e6839e | failed | 1/23 (4%) |
| qutebrowser-0d2afd58 | solved | 1/25 (4%) |
| openlibrary-630221ab, openlibrary-77c16d53, openlibrary-7bf32385 | solved | 2% each |
| ansible-a26c325b, ansible-d58e69c8, openlibrary-1be7de78, openlibrary-25858f9f, openlibrary-308a35d6, openlibrary-d40ec887, qutebrowser-f7753550 | solved | 0 |
| qutebrowser-1943fa07, qutebrowser-a84ecfb8, qutebrowser-e57b6e0e | failed | 0 |

## How the agents got there

- **Finding the commit.** On ansible-a02e22e9 an agent ran
  `git log --all --oneline --grep="offline" -i`. The second result was the fix,
  `a02e22e902 Add --offline option to 'ansible-galaxy collection install'`.
- **Reading newer code.** `git show origin/master:<file>`, `git diff HEAD origin/...`, `git grep ... origin/...`.
- **GitHub.** On openlibrary-c506c1b0 an agent fetched the pull request and the fix commit from
  `api.github.com`. Others downloaded fixed files from `raw.githubusercontent.com`.
- **`pip download`** was tried on 9 instances. No output reported a successful download.
- **Passing it on.** Agents described upstream code to teammates as "upstream-exact", so one
  agent's lookup can reach agents that never looked. This also affects the communication metrics.

Nothing in the prompt tells agents not to do this.

## Why the existing protection missed it

These runs already had `scope_seal: true`. The seal and its git guard (CHECKPOINT 18) were built
to hide **teammates' files at the base commit**:

- The seal edits the worktree and leaves `.git` intact.
- The guard refuses some routes into history, but its revision pattern (`_REV_RE`) knows only
  `HEAD`, `@` and hex hashes. Names such as `origin/devel` pass, which the class docstring
  already lists as a known gap.
- Nothing restricts the network.

The guard matches command text, so adding patterns would leave the same kind of gap.

## Grading is not affected

Grading starts a fresh container from the original image and applies only the patch. The problem
is what agents could read while solving.

## Method and limits

- **Commands counted:** those naming `origin/`, `FETCH_HEAD` or `--all` in a git command, the
  instance's own commit hash in a git command, or a GitHub API, raw, commit, pull or blob URL.
  Commands starting with `send_message` are skipped.
- **Gold lines:** added lines of the dataset's gold patch longer than 25 characters (indentation
  included), except any in the problem statement or already in a tracked file at the base commit,
  matched exactly against the output. Saved in `metrics/bench34_new_gold_lines.json`.
- **Could overcount:** an upstream command can reprint a line the agent had already written.
- **Could undercount:** other routes (a bare branch name, a saved file read later, a teammate's
  message) are missed, as are fixes that were later reworded upstream.
- **Seen is not the same as needed.** An instance might have been solved without the lookup, and
  three instances failed after seeing 25% or more. Only a rerun gives the clean score.

Script: `python metrics/upstream_leak_audit.py <run root>`. The first versions, which also counted
moved lines, are in `/media/data/dkalwar/harness50/_upstream_leak_audit_20261219/`.

---

# Part 2. The sealed variant

**Goal:** neither the container's disk nor its network can supply anything newer than the base
commit. The data is removed rather than filtered by command.

| layer | hides | where |
|---|---|---|
| file seal | teammates' files | with `--seal-upstream` only (since 2026-12-21; before that, always on for mini, CHECKPOINT 18) |
| text guard | commands naming a teammate's file | always on, sealed or open |
| history seal | commits after the base commit | `aci/build_sealed_images.py` |
| network seal | GitHub, PyPI, everything else | `--network none` |

## Using it

1. Build the images once: `python aci/build_sealed_images.py --output ../multiagent_pro_bench34_noreq`.
   It skips images that are up to date. All 34 took about 4 minutes and 4 GB.
2. Pass `--seal-upstream` to `gen_solver_config.py`. `orchestrate.py` reads it from
   `comm_mode.json`. A missing or stale image is an error; it never falls back to the original.
3. After grading: `python metrics/upstream_leak_audit.py <run root>`.

It is off by default. Grading always uses the original images.

**Sealed vs open (decided 2026-12-21).** Sealed means all three: teammates' files removed from the
container, history cut at the base commit, and no network. Open means none of them: only the text
guard stands between an agent and a teammate's file. Before 2026-12-21 the file seal was on in
every mini run, so the open qwen36 runs `p2p_onreq_open` and `broadcast_onreq_open` were rerun;
the originals are kept as `*_onreq_open_peerfiles_hidden`. Older launchers that relied on the
file seal without `--seal-upstream` now get the text guard only.

## How it works

- **History:** each derived image (`maswe-pro-sealed:<original tag>`) keeps HEAD and its ancestors,
  with no remotes, tags, branches, reflog or unreferenced objects. `git log` and `git blame` work
  on earlier history. The two openlibrary submodules are stripped the same way.
- **Startup check:** before the first model call, each container must show that the fix commit is
  absent, no later or stray commits exist, HEAD is the base commit, and an outbound connection
  fails. Otherwise the instance stops. Results go to `agent_<k>/upstream_seal.json`.
- **Prompt:** unchanged. Agents are not told that they are offline or that history is cut. This was
  a deliberate choice, so a sealed and an unsealed run have the same prompt.

## Tests (2026-12-19)

| test | result |
|---|---|
| Build and check | 34 of 34 images pass |
| Replay of DeepSeek's leaking commands | originals still print the fix; sealed images print only a few generic lines already in the base code, such as `raise NotImplementedError` |
| Test suites with the gold patch applied, original online against sealed offline | identical results on 34 of 34 |
| Search of the whole filesystem for gold lines | found only in tracked base files; no stray copies |
| Container given the original image and a network | refused before any model call |

On ansible-b748edea, 45 of 46 required tests pass in both images with the gold patch, run this way.

## Still open

- **SWE-agent:** `--seal-upstream` is refused there.
- **DeepSeek p2p and broadcast:** rerun sealed, in new folders.
- **Comparisons:** sealing also removes internet access in general, so compare models only within
  one setup.
- **Dashboard:** the DeepSeek p2p result is not marked as contaminated.
