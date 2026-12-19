# Upstream-fix leak: agents can read the real fix

Found 2026-12-19, in the DeepSeek p2p sweep on bench34. Status: **documented, not fixed**.
Part 1 is the finding. Part 2 is the plan to close it in the sealed variant.

---

# Part 1. The finding

## Summary

An agent working on an instance can read the commit that solves it, by two routes:

1. **Git history in the image.** The repo at `/app` is a full clone with its remote branches and
   tags. The fix commit is present in **34 of 34** bench34 images, reachable from 5-300 refs, with
   1,121-17,395 commits newer than the base commit.
2. **The internet.** Solver containers run on Docker's default network, so `curl` to GitHub works.

DeepSeek used both. In its p2p sweep (25/34 solved), agents were shown lines of the gold patch on
24 of 34 instances, and 13 of the 25 solved instances had at least a quarter of the gold patch
printed to an agent. **The 25/34 is not a usable score.**

## Who is affected

"Gold lines seen" means the output of an upstream lookup contained lines the gold patch adds.

| run | solved | any gold line seen | >= 25% seen | >= 50% seen | solved with >= 25% seen |
|---|---|---|---|---|---|
| DeepSeek p2p, cumulative | 25/34 | 24 | 15 | 10 | 13 |
| DeepSeek broadcast, cumulative (unfinished, 2026-12-19 afternoon) | - | 7 | 6 | 3 | - |
| DeepSeek smoke, default temperature (5 instances) | 4/5 | 4 | 3 | 2 | 3 |
| DeepSeek smoke, temperature 0 (5 instances, 3 graded) | 2/3 | 2 | 1 | 0 | 0 |
| qwen36 p2p | 7/34 | 1 | 1 | 1 | 0 |
| qwen36 broadcast | 11/34 | 1 | 1 | 0 | 0 |
| qwen36 p2p + beliefs | 7/34 | 0 | 0 | 0 | 0 |
| Opus 5.5 p2p / broadcast | 29 / 28 | 0 | 0 | 0 | 0 |
| Opus 5.5 p2p sealed / beliefs sealed | 32 / 28 | 0 | 0 | 0 | 0 |
| GPT6 Sol p2p / broadcast | 20 / 15 | 0 | 0 | 0 | 0 |

- **DeepSeek:** do not compare these scores with any other model, or its p2p with its broadcast.
- **qwen36:** the two instances where gold lines appeared (ansible-3b823d90 in p2p,
  openlibrary-c506c1b0 in broadcast) both failed, so no solve is in question.
- **Opus and GPT6 Sol:** no sign of it. The route was open to them too; they did not take it.
- **Not measured:** the solo Opus run. Its trajectories have a different layout, and a command
  search found one instance querying upstream refs.

## DeepSeek p2p, per instance

Percentage of the gold patch's distinctive added lines that upstream lookups printed.

| instance | result | gold lines seen |
|---|---|---|
| ansible-5640093f | solved | 15/16 (94%) |
| ansible-b748edea | failed | 119/131 (91%) |
| ansible-42355d18 | solved | 48/56 (86%) |
| ansible-8127abbc | solved | 96/114 (84%) |
| ansible-b8025ac1 | solved | 127/165 (77%) |
| ansible-395e5e20 | solved | 80/109 (73%) |
| ansible-a02e22e9 | solved | 15/21 (71%) |
| ansible-3b823d90 | failed | 17/24 (71%) |
| ansible-e40889e7 | solved | 189/284 (67%) |
| ansible-cb94c0cc | solved | 14/26 (54%) |
| ansible-949c503f | solved | 46/108 (43%) |
| qutebrowser-e5340c44 | solved | 43/100 (43%) |
| openlibrary-4b7ea297 | solved | 60/145 (41%) |
| openlibrary-c506c1b0 | solved | 49/130 (38%) |
| openlibrary-b112069e | solved | 26/90 (29%) |
| openlibrary-7f6b722a | failed | 122/496 (24.6%) |
| openlibrary-6fdbbeee | failed | 15/87 (17%) |
| openlibrary-72321288 | solved | 2/27 (7%) |
| openlibrary-d109cc7e, qutebrowser-46e6839e | failed | 4% each |
| qutebrowser-0d2afd58 | solved | 1/27 (4%) |
| openlibrary-630221ab | solved | 5/161 (3%) |
| openlibrary-77c16d53, openlibrary-7bf32385 | solved | 1% each |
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
- **Gold lines:** added lines of the dataset's gold patch of at least 25 characters, excluding
  any in the problem statement, matched exactly against the output.
- **Could overcount:** upstream output can repeat a line already in the base file, or one the
  agent had already written.
- **Could undercount:** other routes (a bare branch name, a saved file read later, a teammate's
  message) are missed, as are fixes that were later reworded upstream.
- **Seen is not the same as needed.** An instance might have been solved without the lookup, and
  two instances failed after seeing 25% or more. Only a rerun gives the clean score.

Scripts and output: `/media/data/dkalwar/harness50/_upstream_leak_audit_20261219/`
(`gold.py`, `gold2.py`, `strip.sh`, `gold_lines.txt`, `gold_lines_other_runs.txt`).

---

# Part 2. Plan: close it in the sealed variant

**Goal:** in a sealed run, neither the container's disk nor its network can supply anything newer
than the base commit. Remove the data instead of filtering commands, as the file seal does.

The sealed variant would then have three layers:

| layer | hides | status |
|---|---|---|
| file seal + git guard | teammates' files | exists |
| **history seal** | commits after the base commit | to add |
| **network seal** | GitHub, PyPI, everything else | to add |

## Step 1. History seal: derived images

Build one derived image per instance, in which `/app/.git` is replaced by a new repository holding
only the base commit and its ancestors: no remotes, tags, other branches or reflog.

- **Why images instead of stripping at startup:** each agent has its own container, 180 per
  setting. Stripping takes up to 17 s and leaves up to 170 MB in each one. An image pays that once.
- **Why keep earlier history:** agents use `git log` and `git blame`, and earlier runs had them. A
  depth-1 repository is smaller (6-16 MB) but changes the task.
- **Why a new repository instead of deleting refs:** deleted refs leave the objects readable by hash.

Prototype in throwaway containers, 2026-12-19:

| instance | fix commit | HEAD unchanged | `git status` unchanged | time | `.git` size |
|---|---|---|---|---|---|
| ansible-e40889e7 | gone | yes | yes | 17 s | 170 MB |
| qutebrowser-0d2afd58 | gone | yes | yes | 5 s | 60 MB |
| openlibrary-25858f9f | gone | yes | **no** | 5 s | 89 MB |

- **openlibrary needs extra work:** its `vendor/infogami` submodule stores its repository in
  `.git/modules`, which the prototype dropped. The build must carry that over and check that the
  submodule's own history does not expose anything.
- **Disk:** about 4 GB for 34 images, estimated from these sizes. The Docker disk has about 30 GB
  free (97% full), so build in small batches and check between them. Keep the original images:
  grading needs them.
- **Naming:** use a separate local repository name, never a `jefzda/sweap-images` tag.

## Step 2. Network seal

Add `--network none` to the solver containers' `run_args` in `gen_solver_config.py`.

- **Model calls should be unaffected:** they are made from the host, and the container is reached
  only through `docker exec`. Message delivery uses the same path.
- **Loopback still works,** so tests using a local server should run. Confirm this in Step 5.
- **Tests needing the internet will fail for agents.** Record which.

## Step 3. Wire it in

- `gen_solver_config.py`: a `--seal-upstream` flag that selects the derived image and adds
  `--network none`. Stop with an error if the derived image is missing; never fall back silently.
- Record `seal_upstream` and the image name in `comm_mode.json`, so every run states its setup.
- Keep it off by default so existing configs reproduce, and turn it on in every new launcher.
- Only the solver uses the derived image. Grading keeps the original.
- The SWE-agent backend needs the same treatment before it is used for new results.

## Step 4. Startup check

Before an agent's first step, run these in its container and stop the instance if any fails:

1. `git cat-file -t <fix commit>` finds nothing.
2. `git rev-list --all --not HEAD --count` is 0, and there are no remotes or tags.
3. An outbound connection fails.
4. HEAD equals the instance's base commit, and `git status` matches the original image.

Write the result to `upstream_seal.json` beside the existing `scope_seal.json`.

## Step 5. Test before any sweep

1. Build 3 images, one per repository, and run the startup check on each.
2. Replay the commands that exposed gold lines in the DeepSeek p2p run. Expect no gold lines.
3. Check that the instance's tests give the same results in the derived image, offline, as in the
   original, and that diff collection still works.
4. Run one DeepSeek instance end to end: `ansible-5640093f` (94% seen).
5. Look for other copies of newer code in the images, such as an installed release of the same
   project in site-packages.

## Step 6. Audit every run

Turn the audit scripts into one script the launchers run after grading, so each run reports its
upstream lookups and gold lines seen beside its score.

## Step 7. Rerun

| run | action |
|---|---|
| DeepSeek p2p and broadcast | rerun sealed, in new folders; keep the current results, labelled contaminated |
| qwen36, three settings | rerun needed only for a same-setup comparison with sealed DeepSeek |
| Opus 5.5, GPT6 Sol | no exposure measured; rerun only for a same-setup comparison |

The seal also removes internet access in general, so a sealed run and an earlier run differ in
more than the leak. Comparisons between models should use the same setup throughout.

## Decisions needed

1. **The DeepSeek broadcast run in progress:** stop it, or let it finish as a contaminated run.
2. **Prompt:** whether to tell agents they have no internet and no later history. Suggested: one
   neutral sentence, so they do not spend steps on it. It changes the prompt, so it must be the
   same in every sealed run.
3. **qwen36:** whether to rerun it sealed.
4. **Dashboard:** whether to mark the DeepSeek p2p result as contaminated.
