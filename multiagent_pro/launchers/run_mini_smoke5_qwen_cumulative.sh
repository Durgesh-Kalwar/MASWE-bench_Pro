#!/usr/bin/env bash
# SMOKE TEST (5 instances): verifies cumulative context retention on a live run.
#
#   --keep-expired-messages   context is CUMULATIVE: round notices and own-send receipts never
#                             expire, so every round's mail stays in context for the rest of
#                             the run (default: the notice is dropped at the next barrier).
# The interface registry is reprinted in full in every round's notice. The first run
# (2026-12-15, in p2p_cumulative_smoke/) predates this: it used --registry-on-change, since
# removed, and its prompt still said messages do not persist. This one writes to a _v2 folder.
# Rerunning DELETES each instance folder under ROOT first, so change ROOT to keep a finished run.
#
# The policy lands in <id>/run_policy.json, so the run folder states it itself.
#
# Model: qwen3-235b-a22b on ASU Research Computing, served as qwen3-235b-a22b-thinking-2507
# (vllm 0.26.0, tp4). NOT the CreateAI gateway -- that endpoint has no Qwen chat model.
#
# THINKING IS OFF (no --reasoning-effort). On this endpoint any reasoning_effort value turns
# thinking on and the level is ignored; throughput is ~20 tok/s, so agent_1's real first step
# took 758s / 16,670 tokens with thinking on -- the run never got past it, every attempt timing
# out and restarting from zero. With thinking off the same prompt takes ~82s / 1,601 tokens.
# This smoke tests context retention, not reasoning quality, so thinking stays off.
#
# --request-timeout 900 is ~10x the measured no-thinking step. Without an explicit timeout a
# slow call hits the client default and mini retries it from scratch (up to 10 times).
#
# The first run took about 1.5 hours (382 steps). The ceiling is 5 x 3 agents x 10 rounds x
# 6 steps = 900 sequential calls, but agents that submit early take far fewer.
#
# NO COST BUDGET, deliberately. This endpoint reports co2_g and energy_wh instead of a cost,
# so cost_stats.json records budget_enforceable: false and the pooled gate could never fire --
# passing --per-agent-cost-budget would be theatre. The real bound is rounds x steps x agents.
#
# The 5 instances are every 3-agent instance in bench34_noreq: fewest containers, and they
# span all three repos in the set (ansible x2, openlibrary, qutebrowser x2).
#
# --grade merges the scoped diffs and runs the unchanged Pro evaluator over them via LOCAL
# docker (not Modal), against sampled_pro/raw_sample.jsonl -- all five instances are present
# there and have run_scripts/, checked before launch. Without it the dashboard would show the
# cell with no resolved rate, since it reads eval_out/.
set -u
REPO=/home/asurite.ad.asu.edu/dkalwar/MASWE-bench_Pro
SRC=$REPO/multiagent_pro_bench34_noreq
# Path shape matters: dashboard/build_dashboard.py::find_cells discovers cells at EXACTLY
# <root>/<harness>/<scaffold>/<model>/instance_* -- three levels under harness50. A deeper
# path is silently invisible to it, so the harness name carries the cell identity here.
ROOT=/media/data/dkalwar/harness50/p2p_cumulative_smoke_v2/mini_swe_agent/qwen3_235b
ROUNDS=10
STEPS=6
cd "$REPO" || exit 1

# Matched pair: this key belongs to this endpoint. Never cross them.
eval "$(grep -m1 '^export OPENAI_API_KEY=' ~/.bashrc)"
eval "$(grep -m1 '^export OPENAI_BASE_URL=' ~/.bashrc)"
# litellm has no price for a gateway model, so mini RAISES rather than warns without this and
# the run would die at zero API calls. Cost then reports $0.00, which is also the truth here.
export MSWEA_COST_TRACKING=ignore_errors MSWEA_CONFIRM_EXIT=0
export PYTHONUNBUFFERED=1          # things_to_fix E2: otherwise the log lands in 8k blocks

INSTANCES=(
  instance_ansible__ansible-395e5e20fab9cad517243372fa3c3c5d9e09ab2a-v7eee2454f617569fd6889f2211f75bc02a35f9f8
  instance_ansible__ansible-d58e69c82d7edd0583dd8e78d76b075c33c3151e-v173091e2e36d38c978002990795f66cfc0af30ad
  instance_internetarchive__openlibrary-d40ec88713dc95ea791b252f92d2f7b75e107440-v13642507b4fc1f8d234172bf8129942da2c2ca26
  instance_qutebrowser__qutebrowser-e57b6e0eeeb656eb2c84d6547d5a0a7333ecee85-v2ef375ac784985212b1805e1d0431dc8f1b3c171
  instance_qutebrowser__qutebrowser-f7753550f2c1dcb2348e4779fd5287166754827e-v059c6fdc75567943479b23ebca7c07b5e9a7f34c
)

# Fresh per-run skeleton from the built specs -- never reuse a prior run's state.
for INST in "${INSTANCES[@]}"; do
  rm -rf "$ROOT/$INST"; mkdir -p "$ROOT/$INST"
  cp "$SRC/$INST/spec.json" "$SRC/$INST/README.md" "$ROOT/$INST/" 2>/dev/null
  cp -r "$SRC/$INST/shared" "$ROOT/$INST/" 2>/dev/null
  for d in "$SRC/$INST"/agent_*/; do
    a=$(basename "$d"); mkdir -p "$ROOT/$INST/$a"
    cp "$d/SCOPE.txt" "$d/local_issue.md" "$ROOT/$INST/$a/" 2>/dev/null
  done
done

mkdir -p "$ROOT/logs"
echo "START $(date -Is)  instances=${#INSTANCES[@]} rounds=$ROUNDS steps=$STEPS \
model=qwen3-235b-a22b thinking=off harness=p2p retention=cumulative registry=every_round \
budget=none(no cost reported by endpoint)" > "$ROOT/progress.txt"

# --rounds/--steps here are written into the PROMPT TEXT; they must match what orchestrate
# actually runs below, or the prompt lies to the agent about its own budget. Likewise
# --keep-expired-messages goes to both; orchestrate.py refuses to start if they disagree.
{
  python3 multiagent_pro/aci/gen_solver_config.py --output "$ROOT" --instances "${INSTANCES[@]}" \
      --scaffold mini --comm-mode p2p \
      --model openai/qwen3-235b-a22b --api-base "$OPENAI_BASE_URL" \
      --request-timeout 900 \
      --price-per-million-tokens 0.0 --output-price-per-million-tokens 0.0 \
      --context-window 262144 --per-instance-cost-limit 2.0 \
      --rounds "$ROUNDS" --steps-per-round "$STEPS" --keep-expired-messages \
  && python3 multiagent_pro/aci/orchestrate.py --mode agents --output "$ROOT" \
      --instances "${INSTANCES[@]}" --rounds "$ROUNDS" --steps-per-round "$STEPS" \
      --keep-expired-messages --dump-context --grade
} 2>&1 | tee "$ROOT/logs/smoke5.log"
RC=${PIPESTATUS[0]}
echo "DONE $(date -Is) rc=$RC" >> "$ROOT/progress.txt"
docker ps -aq --filter "name=minisweagent-" --filter status=exited | xargs -r docker rm -f >/dev/null 2>&1
exit $RC
