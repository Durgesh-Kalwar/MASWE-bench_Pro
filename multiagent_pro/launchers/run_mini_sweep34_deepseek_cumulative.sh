#!/usr/bin/env bash
# FULL SWEEP: deepseek-v4-1-flash, effort high, default temperature, cumulative message retention,
# over bench34_noreq. Same layout and flags as run_mini_sweep34_qwen36_cumulative.sh; differs in
# model, parallelism, request timeout, container lifetime and the default settings.
#
#   run_mini_sweep34_deepseek_cumulative.sh sweep [ARM...]   34 instances x 10 rounds, graded
#   run_mini_sweep34_deepseek_cumulative.sh trial [ARM...]   1 instance x 2 rounds, not graded
#   ARM: p2p broadcast p2p_beliefs. Default: p2p then broadcast.
#
# PAR=10: 1/5/10/15 concurrent requests measured about the same speed each (7-12 tok/s).
# Timeout 1800s: at ~10 tok/s, 900s would cut off a reply longer than ~9k tokens.
# Expect ~81 min per agent, so ~24h per setting. Refuses any ROOT that already exists.
set -u
REPO=/home/asurite.ad.asu.edu/dkalwar/MASWE-bench_Pro
SRC=$REPO/multiagent_pro_bench34_noreq
H50=/media/data/dkalwar/harness50
CELL=mini_swe_agent/deepseek_v4_1_flash
STEPS=6; PAR=10
KIND=${1:-}; shift
ARMS=("$@"); [ ${#ARMS[@]} -eq 0 ] && ARMS=(p2p broadcast)
cd "$REPO" || exit 1
case "$KIND" in
  trial) ROUNDS=2; GRADE=0; BASE=$H50/_smoke_deepseek_sweep_trial
         INSTANCES=(instance_qutebrowser__qutebrowser-f7753550f2c1dcb2348e4779fd5287166754827e-v059c6fdc75567943479b23ebca7c07b5e9a7f34c);;
  sweep) ROUNDS=10; GRADE=1; BASE=$H50
         mapfile -t INSTANCES < <(for d in "$SRC"/instance_*/; do
             echo "$(ls -d "$d"agent_*/ | wc -l) $(basename "$d")"; done | sort -k1,1nr -k2 | cut -d' ' -f2)
         [ ${#INSTANCES[@]} -eq 34 ] || { echo "expected 34 instances, got ${#INSTANCES[@]}"; exit 1; };;
  *) echo "usage: $0 sweep|trial [p2p|broadcast|p2p_beliefs ...]"; exit 1;;
esac
for ARM in "${ARMS[@]}"; do
  case "$ARM" in p2p|broadcast|p2p_beliefs) ;; *) echo "unknown setting: $ARM"; exit 1;; esac
  [ -e "$BASE/${ARM}_cumulative/$CELL" ] && { echo "already exists: $BASE/${ARM}_cumulative/$CELL"; exit 1; }
done

source /media/data/dkalwar/miniconda3/etc/profile.d/conda.sh && conda activate maswe_bench
# Matched pair: this key belongs to this endpoint. Never cross them.
eval "$(grep -m1 '^export OPENAI_API_KEY=' ~/.bashrc)"
eval "$(grep -m1 '^export OPENAI_BASE_URL=' ~/.bashrc)"
export MSWEA_COST_TRACKING=ignore_errors MSWEA_CONFIRM_EXIT=0 PYTHONUNBUFFERED=1

run_one() {   # $1 = instance id
  python3 multiagent_pro/aci/orchestrate.py --mode agents --output "$ROOT" \
    --instances "$1" --rounds "$ROUNDS" --steps-per-round "$STEPS" \
    --keep-expired-messages --dump-context > "$ROOT/logs/$1.log" 2>&1
  local rc=$?   # saved first: $(date) below would reset $?
  echo "INSTANCE $(date -Is) rc=$rc $1" >> "$ROOT/progress.txt"
}

FINAL=0
for ARM in "${ARMS[@]}"; do
  ROOT=$BASE/${ARM}_cumulative/$CELL; RC=0
  case "$ARM" in p2p) COMM=(--comm-mode p2p);; broadcast) COMM=(--comm-mode broadcast);;
                 p2p_beliefs) COMM=(--comm-mode p2p --beliefs);; esac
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
  echo "START $(date -Is) instances=${#INSTANCES[@]} rounds=$ROUNDS steps=$STEPS parallel=$PAR model=deepseek-v4-1-flash effort=high temperature=default timeout=1800 harness=$ARM retention=cumulative registry=every_round" > "$ROOT/progress.txt"
  # --rounds/--steps/--keep-expired-messages are written into the prompt; must match orchestrate.
  python3 multiagent_pro/aci/gen_solver_config.py --output "$ROOT" --instances "${INSTANCES[@]}" \
      --scaffold mini "${COMM[@]}" \
      --model openai/deepseek-v4-1-flash --api-base "$OPENAI_BASE_URL" \
      --reasoning-effort high --request-timeout 1800 \
      --price-per-million-tokens 0.0 --output-price-per-million-tokens 0.0 \
      --context-window 262144 --per-instance-cost-limit 2.0 \
      --rounds "$ROUNDS" --steps-per-round "$STEPS" --keep-expired-messages \
      > "$ROOT/logs/generate.log" 2>&1 \
  && python3 - "$ROOT" <<'PY' >> "$ROOT/logs/generate.log" 2>&1
import sys, pathlib, yaml
for f in pathlib.Path(sys.argv[1]).glob("instance_*/agent_*/mini.yaml"):
    c = yaml.safe_load(f.read_text()); c["environment"]["container_timeout"] = "96h"
    f.write_text(yaml.safe_dump(c, sort_keys=False, width=100))
PY
  if [ $? -ne 0 ]; then
    echo "DONE $(date -Is) rc=2 (config generation failed)" >> "$ROOT/progress.txt"; FINAL=2; continue
  fi
  for INST in "${INSTANCES[@]}"; do
    while [ "$(jobs -rp | wc -l)" -ge "$PAR" ]; do wait -n; done
    run_one "$INST" & sleep 5
  done
  wait
  # run_one is backgrounded and returns echo's status, so read failures from progress.txt.
  grep -q '^INSTANCE .* rc=[1-9]' "$ROOT/progress.txt" && RC=1
  # Every process above rewrote patches.json with only its own instance. Merge all, then grade.
  python3 - "$ROOT" "$GRADE" "${INSTANCES[@]}" <<'PY' > "$ROOT/logs/grade.log" 2>&1 || RC=3
import sys, pathlib
sys.path.insert(0, "multiagent_pro/aci")
import orchestrate as o
root = pathlib.Path(sys.argv[1])
o.merge_and_grade([root / i for i in sys.argv[3:]], root, "multiagent", sys.argv[2] == "1", "jefzda")
PY
  echo "DONE $(date -Is) rc=$RC" >> "$ROOT/progress.txt"; [ $RC -ne 0 ] && FINAL=$RC
  [ "$GRADE" -eq 1 ] && (cd "$H50/dashboard" && python3 build_dashboard.py) > "$ROOT/logs/dashboard.log" 2>&1
done
exit $FINAL
