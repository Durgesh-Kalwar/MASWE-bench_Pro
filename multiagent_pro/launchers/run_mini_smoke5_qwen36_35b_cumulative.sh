#!/usr/bin/env bash
# SMOKE TEST: qwen36-35b-a3b, reasoning effort high, cumulative message retention.
# Same five instances, rounds, steps and flags as run_mini_smoke5_deepseek_cumulative.sh, and the
# same parallel layout: one orchestrate process and log per instance (logs/<instance>.log), then
# one merge and grading pass. The server lists distinct low/medium/high levels for this model;
# real agent steps measured 7-8s each.
#
# Temperature is the model's default (none sent). The first run, at 0.0 with a 900s timeout, is in
# .../qwen36_35b_a3b_high: the model sometimes loops in its reasoning without ever finishing, and
# each loop held an agent for the full timeout. Slowest normal reply measured was 106s, hence 180.
#
#   run_mini_smoke5_qwen36_35b_cumulative.sh          full: 5 instances x 10 rounds, graded
#   run_mini_smoke5_qwen36_35b_cumulative.sh trial    1 instance x 2 rounds, not graded
#
# No cost budget: replies carry no cost. Refuses to run if ROOT already exists.
set -u
REPO=/home/asurite.ad.asu.edu/dkalwar/MASWE-bench_Pro
SRC=$REPO/multiagent_pro_bench34_noreq
H50=/media/data/dkalwar/harness50
INSTANCES=(
  instance_ansible__ansible-395e5e20fab9cad517243372fa3c3c5d9e09ab2a-v7eee2454f617569fd6889f2211f75bc02a35f9f8
  instance_ansible__ansible-d58e69c82d7edd0583dd8e78d76b075c33c3151e-v173091e2e36d38c978002990795f66cfc0af30ad
  instance_internetarchive__openlibrary-d40ec88713dc95ea791b252f92d2f7b75e107440-v13642507b4fc1f8d234172bf8129942da2c2ca26
  instance_qutebrowser__qutebrowser-e57b6e0eeeb656eb2c84d6547d5a0a7333ecee85-v2ef375ac784985212b1805e1d0431dc8f1b3c171
  instance_qutebrowser__qutebrowser-f7753550f2c1dcb2348e4779fd5287166754827e-v059c6fdc75567943479b23ebca7c07b5e9a7f34c
)
STEPS=6
if [ "${1:-}" = trial ]; then
  ROOT=$H50/_smoke_qwen36_trial/p2p/mini_swe_agent/qwen36_35b_a3b_high
  INSTANCES=("${INSTANCES[0]}"); ROUNDS=2; GRADE=0
else
  ROOT=$H50/p2p_cumulative_smoke_v2/mini_swe_agent/qwen36_35b_a3b_high_tempdefault
  ROUNDS=10; GRADE=1
fi
cd "$REPO" || exit 1
[ -e "$ROOT" ] && { echo "ROOT already exists, refusing to overwrite: $ROOT"; exit 1; }

source /media/data/dkalwar/miniconda3/etc/profile.d/conda.sh && conda activate maswe_bench
# Matched pair: this key belongs to this endpoint. Never cross them.
eval "$(grep -m1 '^export OPENAI_API_KEY=' ~/.bashrc)"
eval "$(grep -m1 '^export OPENAI_BASE_URL=' ~/.bashrc)"
export MSWEA_COST_TRACKING=ignore_errors MSWEA_CONFIRM_EXIT=0 PYTHONUNBUFFERED=1

mkdir -p "$ROOT/logs"
for INST in "${INSTANCES[@]}"; do
  mkdir -p "$ROOT/$INST"
  cp "$SRC/$INST/spec.json" "$SRC/$INST/README.md" "$ROOT/$INST/" 2>/dev/null
  cp -r "$SRC/$INST/shared" "$ROOT/$INST/" 2>/dev/null
  for d in "$SRC/$INST"/agent_*/; do
    a=$(basename "$d"); mkdir -p "$ROOT/$INST/$a"
    cp "$d/SCOPE.txt" "$d/local_issue.md" "$ROOT/$INST/$a/" 2>/dev/null
  done
done
echo "START $(date -Is) instances=${#INSTANCES[@]} rounds=$ROUNDS steps=$STEPS \
model=qwen36-35b-a3b effort=high temperature=default timeout=180 harness=p2p retention=cumulative registry=every_round" > "$ROOT/progress.txt"

# --rounds/--steps/--keep-expired-messages are written into the prompt and must match orchestrate.
{
  python3 multiagent_pro/aci/gen_solver_config.py --output "$ROOT" --instances "${INSTANCES[@]}" \
      --scaffold mini --comm-mode p2p \
      --model openai/qwen36-35b-a3b --api-base "$OPENAI_BASE_URL" \
      --reasoning-effort high --request-timeout 180 \
      --price-per-million-tokens 0.0 --output-price-per-million-tokens 0.0 \
      --context-window 262144 --per-instance-cost-limit 2.0 \
      --rounds "$ROUNDS" --steps-per-round "$STEPS" --keep-expired-messages \
  && python3 - "$ROOT" <<'PY'
import sys, pathlib, yaml
for f in pathlib.Path(sys.argv[1]).glob("instance_*/agent_*/mini.yaml"):
    c = yaml.safe_load(f.read_text()); c["environment"]["container_timeout"] = "24h"
    f.write_text(yaml.safe_dump(c, sort_keys=False, width=100))
PY
} 2>&1 | tee "$ROOT/logs/generate.log"
RC=${PIPESTATUS[0]}
if [ "$RC" -eq 0 ]; then
  PIDS=()
  for INST in "${INSTANCES[@]}"; do
    python3 multiagent_pro/aci/orchestrate.py --mode agents --output "$ROOT" \
      --instances "$INST" --rounds "$ROUNDS" --steps-per-round "$STEPS" \
      --keep-expired-messages --dump-context > "$ROOT/logs/$INST.log" 2>&1 &
    PIDS+=($!); sleep 5
  done
  for i in "${!PIDS[@]}"; do
    wait "${PIDS[$i]}"; rc=$?; [ $rc -ne 0 ] && RC=$rc
    echo "INSTANCE $(date -Is) rc=$rc ${INSTANCES[$i]}" | tee -a "$ROOT/progress.txt"
  done
  # Each process above also merged, and patches.json is rewritten on every merge, so it holds
  # one instance at this point. Merge all of them once here, then grade.
  python3 - "$ROOT" "$GRADE" "${INSTANCES[@]}" <<'PY' 2>&1 | tee "$ROOT/logs/grade.log"
import sys, pathlib
sys.path.insert(0, "multiagent_pro/aci")
import orchestrate as o
root = pathlib.Path(sys.argv[1])
o.merge_and_grade([root / i for i in sys.argv[3:]], root, "multiagent", sys.argv[2] == "1", "jefzda")
PY
  g=${PIPESTATUS[0]}; [ "$g" -ne 0 ] && RC=$g
fi
echo "DONE $(date -Is) rc=$RC" >> "$ROOT/progress.txt"
exit $RC
