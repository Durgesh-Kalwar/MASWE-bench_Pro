#!/usr/bin/env bash
# SMOKE TEST: qwen36-35b-a3b, effort high, default temperature, old messages kept, with the
# on_request prompt and persistent interfaces. Five instances in six cells, one after another:
#   {p2p, broadcast, p2p_beliefs} x {sealed, open}
# sealed = --seal-upstream: no git history after the base commit, no network. open = original
# images with network. The two differ in nothing else.
#
#   run_mini_smoke5_qwen36_sealed_vs_open.sh smoke    5 instances x 10 rounds, graded, audited
#   run_mini_smoke5_qwen36_sealed_vs_open.sh trial    1 instance x 2 rounds, p2p only, not graded
#
# Five instances run at once; the endpoint gets erratic from about 8 requests, so cells do not
# overlap. Sealed images come from aci/build_sealed_images.py. Refuses any ROOT that exists.
set -u
REPO=/home/asurite.ad.asu.edu/dkalwar/MASWE-bench_Pro
SRC=$REPO/multiagent_pro_bench34_noreq
H50=/media/data/dkalwar/harness50
CELL=mini_swe_agent/qwen36_35b_a3b_high
STEPS=6
INSTANCES=(
  instance_ansible__ansible-395e5e20fab9cad517243372fa3c3c5d9e09ab2a-v7eee2454f617569fd6889f2211f75bc02a35f9f8
  instance_ansible__ansible-d58e69c82d7edd0583dd8e78d76b075c33c3151e-v173091e2e36d38c978002990795f66cfc0af30ad
  instance_internetarchive__openlibrary-d40ec88713dc95ea791b252f92d2f7b75e107440-v13642507b4fc1f8d234172bf8129942da2c2ca26
  instance_qutebrowser__qutebrowser-e57b6e0eeeb656eb2c84d6547d5a0a7333ecee85-v2ef375ac784985212b1805e1d0431dc8f1b3c171
  instance_qutebrowser__qutebrowser-f7753550f2c1dcb2348e4779fd5287166754827e-v059c6fdc75567943479b23ebca7c07b5e9a7f34c
)
case "${1:-}" in
  smoke) ROUNDS=10; GRADE=1; BASE=$H50; ARMS=(p2p broadcast p2p_beliefs);;
  trial) ROUNDS=2; GRADE=0; BASE=$H50/_smoke_qwen36_seal_trial; ARMS=(p2p); INSTANCES=("${INSTANCES[4]}");;
  *) echo "usage: $0 smoke|trial"; exit 1;;
esac
root_of() { echo "$BASE/${1}_onreq_${2}_smoke5/$CELL"; }   # $1 = setting, $2 = sealed|open
cd "$REPO" || exit 1
for ARM in "${ARMS[@]}"; do for SEAL in sealed open; do
  [ -e "$(root_of "$ARM" "$SEAL")" ] && { echo "already exists: $(root_of "$ARM" "$SEAL")"; exit 1; }
done; done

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
for ARM in "${ARMS[@]}"; do for SEAL in sealed open; do
  ROOT=$(root_of "$ARM" "$SEAL"); RC=0
  case "$ARM" in p2p) COMM=(--comm-mode p2p);; broadcast) COMM=(--comm-mode broadcast);;
                 p2p_beliefs) COMM=(--comm-mode p2p --beliefs);; esac
  SEALARG=(); [ "$SEAL" = sealed ] && SEALARG=(--seal-upstream)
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
  echo "START $(date -Is) instances=${#INSTANCES[@]} rounds=$ROUNDS steps=$STEPS model=qwen36-35b-a3b effort=high temperature=default timeout=360 harness=$ARM seal_upstream=$SEAL retention=cumulative interfaces=on_request,persist" > "$ROOT/progress.txt"
  # --rounds/--steps/--keep-expired-messages are written into the prompt; must match orchestrate.
  python3 multiagent_pro/aci/gen_solver_config.py --output "$ROOT" --instances "${INSTANCES[@]}" \
      --scaffold mini "${COMM[@]}" ${SEALARG[@]+"${SEALARG[@]}"} \
      --interface-sharing on_request --interface-persistence persist \
      --model openai/qwen36-35b-a3b --api-base "$OPENAI_BASE_URL" \
      --reasoning-effort high --request-timeout 360 \
      --price-per-million-tokens 0.0 --output-price-per-million-tokens 0.0 \
      --context-window 262144 --per-instance-cost-limit 2.0 \
      --rounds "$ROUNDS" --steps-per-round "$STEPS" --keep-expired-messages \
      > "$ROOT/logs/generate.log" 2>&1 \
  && python3 - "$ROOT" <<'PY' >> "$ROOT/logs/generate.log" 2>&1
import sys, pathlib, yaml
for f in pathlib.Path(sys.argv[1]).glob("instance_*/agent_*/mini.yaml"):
    c = yaml.safe_load(f.read_text()); c["environment"]["container_timeout"] = "48h"
    f.write_text(yaml.safe_dump(c, sort_keys=False, width=100))
PY
  if [ $? -ne 0 ]; then
    echo "DONE $(date -Is) rc=2 (config generation failed)" >> "$ROOT/progress.txt"; FINAL=2; continue
  fi
  for INST in "${INSTANCES[@]}"; do run_one "$INST" & sleep 5; done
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
  python3 multiagent_pro/metrics/upstream_leak_audit.py "$ROOT" > "$ROOT/logs/upstream_leak_audit.log" 2>&1
  echo "DONE $(date -Is) rc=$RC" >> "$ROOT/progress.txt"; [ $RC -ne 0 ] && FINAL=$RC
  [ "$GRADE" -eq 1 ] && (cd "$H50/dashboard" && python3 build_dashboard.py) > "$ROOT/logs/dashboard.log" 2>&1
done; done
exit $FINAL
