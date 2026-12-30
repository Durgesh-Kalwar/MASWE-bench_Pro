#!/usr/bin/env bash
# FULL SWEEP, sealed and open, on_request prompt with persistent interfaces, old messages kept,
# effort high, default temperature, over bench34_noreq. One model per invocation; its cells run one
# after another, all sealed cells first. The two models may run side by side.
#
#   run_mini_sweep34_sealed_vs_open.sh qwen36|deepseek sweep [CELL...]  34 instances x 10 rounds, graded, audited
#   run_mini_sweep34_sealed_vs_open.sh qwen36|deepseek trial [CELL...]  1 instance x 2 rounds, not graded
#   CELL = <setting>:<seal>, e.g. p2p:sealed. Settings: p2p broadcast p2p_beliefs. Seals: sealed open.
#   Default: all six for sweep, p2p:sealed for trial.
#
# sealed = --seal-upstream: no git history after the base commit, no network. open = original
# images with network. Results: harness50/<setting>_onreq_<seal>/mini_swe_agent/<model>.
#
# PERSIST=persist (default) reprints published interfaces every round to their recipients.
# PERSIST=once delivers each interface once, like a message; results go to
# harness50/<setting>_onreq_once_<seal>/mini_swe_agent/<model>.
#
# Runs the code it sits in, so launch it from a frozen copy of the repo: orchestrate.py is loaded
# afresh for every instance, and an edit during a sweep would change the later instances.
# SWEEP_PAR=N (env) overrides how many instances run at once.
# MESSAGE_BUDGET=tight|medium|liberal|TOKEN_COUNT|unlimited selects the compact budgeted runs.
# Budgeted runs use the active Python environment, exported API settings, and H50_ROOT.
# Set MESSAGE_TOKENIZER to a local tokenizer.json for all tiers except unlimited.
# Refuses any ROOT that already exists. Waits before each instance while the docker disk is low.
# Expect about 6 h per cell for qwen36 (PAR=5) and 39 h for deepseek (PAR=10).
set -u
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
SRC=$REPO/multiagent_pro_bench34_noreq
BUDGET=${MESSAGE_BUDGET:-}
H50=${H50_ROOT:-/media/data/dkalwar/harness50}
STEPS=6; MIN_FREE_GB=8
PERSIST=${PERSIST:-persist}
case "$PERSIST" in persist) TAG=onreq;; once) TAG=onreq_once;; *) echo "PERSIST must be persist or once"; exit 1;; esac
usage() { echo "usage: $0 qwen36|deepseek|kimi sweep|trial [p2p|broadcast|p2p_beliefs:sealed|open ...]"; exit 1; }
[ $# -ge 2 ] || usage
WHO=$1; KIND=$2; shift 2
EFFORT=high
case "$WHO" in
  qwen36)   MODEL=qwen36-35b-a3b;      CELL=mini_swe_agent/qwen36_35b_a3b_high; PAR=5;  TIMEOUT=360;;
  deepseek) MODEL=deepseek-v4-1-flash; CELL=mini_swe_agent/deepseek_v4_1_flash; PAR=10; TIMEOUT=1800;;
  kimi)     MODEL=kimi-k2-7-code; CELL=mini_swe_agent/kimi_k2_7_code; PAR=5; TIMEOUT=900; EFFORT=default;;
  *) usage;;
esac
if [ "$EFFORT" = high ]; then
  EFFORT_ARGS=(--reasoning-effort high)
else
  EFFORT_ARGS=()
fi
if [ "$WHO" = kimi ] && [ -z "$BUDGET" ]; then
  echo "The Kimi launcher uses the compact setup. Set MESSAGE_BUDGET, or use unlimited for the control."
  exit 1
fi
PAR=${SWEEP_PAR:-$PAR}   # SWEEP_PAR overrides instances run at once, e.g. several cells side by side
CELLS=("$@")
BUDGET_ARGS=()
if [ -n "$BUDGET" ]; then
  if ! [[ $BUDGET =~ ^(tight|medium|liberal|unlimited|[1-9][0-9]*)$ ]]; then
    echo "MESSAGE_BUDGET must be tight, medium, liberal, unlimited, or a positive integer."
    exit 1
  fi
  : "${H50_ROOT:?Set H50_ROOT to a writable run directory}"
  H50=$(realpath -m "$H50_ROOT")
  BUDGET_ARGS=(--coordination-text compact)
  if [ "$BUDGET" != unlimited ]; then
    : "${MESSAGE_TOKENIZER:?Set MESSAGE_TOKENIZER to a local tokenizer.json}"
    BUDGET_ARGS+=(--message-budget "$BUDGET" --message-tokenizer "$(realpath "$MESSAGE_TOKENIZER")")
  fi
  PERSIST=once
  TAG=onreq_once_compact
  if [ "$KIND" = sweep ] && [ "${#CELLS[@]}" -eq 0 ]; then
    CELLS=(p2p:sealed broadcast:sealed)
  fi
fi
case "$KIND" in
  trial) ROUNDS=2; GRADE=0; BASE=$H50/_trial_sweep34_sealed_vs_open
         [ ${#CELLS[@]} -eq 0 ] && CELLS=(p2p:sealed)
         INSTANCES=(instance_qutebrowser__qutebrowser-f7753550f2c1dcb2348e4779fd5287166754827e-v059c6fdc75567943479b23ebca7c07b5e9a7f34c);;
  sweep) ROUNDS=10; GRADE=1; BASE=$H50
         [ ${#CELLS[@]} -eq 0 ] && CELLS=({p2p,broadcast,p2p_beliefs}:sealed {p2p,broadcast,p2p_beliefs}:open)
         mapfile -t INSTANCES < <(for d in "$SRC"/instance_*/; do
             echo "$(ls -d "$d"agent_*/ | wc -l) $(basename "$d")"; done | sort -k1,1nr -k2 | cut -d' ' -f2)
         [ ${#INSTANCES[@]} -eq 34 ] || { echo "expected 34 instances, got ${#INSTANCES[@]}"; exit 1; };;
  *) usage;;
esac
if [ -n "$BUDGET" ]; then
  BASE=$H50/budgeted_runs/$KIND/$BUDGET
fi
root_of() { echo "$BASE/${1%%:*}_${TAG}_${1##*:}/$CELL"; }   # $1 = setting:seal
for C in "${CELLS[@]}"; do
  case "$C" in p2p:sealed|p2p:open|broadcast:sealed|broadcast:open|p2p_beliefs:sealed|p2p_beliefs:open) ;;
               *) echo "unknown cell: $C"; exit 1;; esac
  [ -e "$(root_of "$C")" ] && { echo "already exists: $(root_of "$C")"; exit 1; }
done
cd "$REPO" || exit 1

if [ -n "$BUDGET" ]; then
  : "${OPENAI_API_KEY:?Export the gateway API key before launching}"
  : "${OPENAI_BASE_URL:?Export the matching gateway base URL before launching}"
else
  source /media/data/dkalwar/miniconda3/etc/profile.d/conda.sh && conda activate maswe_bench
  eval "$(grep -m1 '^export OPENAI_API_KEY=' ~/.bashrc)"
  eval "$(grep -m1 '^export OPENAI_BASE_URL=' ~/.bashrc)"
fi
export MSWEA_COST_TRACKING=ignore_errors MSWEA_CONFIRM_EXIT=0 PYTHONUNBUFFERED=1
DOCKER_DISK=$(docker info -f '{{.DockerRootDir}}') || exit 1
[ -d "$DOCKER_DISK" ] || DOCKER_DISK=/
free_gb() { df -BG --output=avail "$DOCKER_DISK" 2>/dev/null | tail -1 | tr -dc 0-9; }

run_one() {   # $1 = instance id
  python3 multiagent_pro/aci/orchestrate.py --mode agents --output "$ROOT" \
    --instances "$1" --rounds "$ROUNDS" --steps-per-round "$STEPS" \
    --keep-expired-messages --dump-context > "$ROOT/logs/$1.log" 2>&1
  local rc=$?   # saved first: $(date) below would reset $?
  echo "INSTANCE $(date -Is) rc=$rc $1" >> "$ROOT/progress.txt"
}

FINAL=0
for C in "${CELLS[@]}"; do
  ARM=${C%%:*}; SEAL=${C##*:}; ROOT=$(root_of "$C"); RC=0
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
  echo "START $(date -Is) instances=${#INSTANCES[@]} rounds=$ROUNDS steps=$STEPS parallel=$PAR model=$MODEL effort=$EFFORT temperature=default timeout=$TIMEOUT harness=$ARM seal_upstream=$SEAL retention=cumulative interfaces=on_request,$PERSIST message_budget=${BUDGET:-off} code=$REPO" > "$ROOT/progress.txt"
  # --rounds/--steps/--keep-expired-messages are written into the prompt; must match orchestrate.
  python3 multiagent_pro/aci/gen_solver_config.py --output "$ROOT" --instances "${INSTANCES[@]}" \
      --scaffold mini "${COMM[@]}" ${SEALARG[@]+"${SEALARG[@]}"} \
      --interface-sharing on_request --interface-persistence "$PERSIST" \
      --model "openai/$MODEL" --api-base "$OPENAI_BASE_URL" \
      "${EFFORT_ARGS[@]}" --request-timeout "$TIMEOUT" "${BUDGET_ARGS[@]}" \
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
    if [ "$(free_gb)" -lt "$MIN_FREE_GB" ]; then
      echo "LOWDISK $(date -Is) $(free_gb) GB free; waiting for $MIN_FREE_GB" >> "$ROOT/progress.txt"
      while [ "$(free_gb)" -lt "$MIN_FREE_GB" ]; do sleep 60; done
    fi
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
  python3 multiagent_pro/metrics/upstream_leak_audit.py "$ROOT" > "$ROOT/logs/upstream_leak_audit.log" 2>&1
  echo "DONE $(date -Is) rc=$RC" >> "$ROOT/progress.txt"; [ $RC -ne 0 ] && FINAL=$RC
  # The lock keeps the two models' rebuilds from overlapping.
  if [ "$GRADE" -eq 1 ] && [ -z "$BUDGET" ]; then
    (cd "$H50/dashboard" && flock "$H50/.dashboard_build.lock" python3 build_dashboard.py) > "$ROOT/logs/dashboard.log" 2>&1
  fi
done
exit $FINAL
