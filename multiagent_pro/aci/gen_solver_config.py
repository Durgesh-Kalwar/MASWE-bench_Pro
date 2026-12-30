#!/usr/bin/env python
"""Stage W3c — generate one SWE-agent solver config per agent from a built multi-agent spec.

Reads `multiagent_pro_out/<id>/spec.json` (produced by build_multiagent_pro.py) and emits,
for each agent, a self-contained `agent_<k>/solver.yaml` that wires the scoped multi-agent
ACI:

  * env.deployment   -> the instance's Pro Docker image (repo baked in at /app)
  * env.repo         -> preexisting repo, repo_name=app, reset to base_commit
  * agent.tools      -> bash DISABLED + function_calling; only our scoped_fs + comm bundles
                        (absolute paths). Scope/identity/board are injected as env_variables
                        the bins read (SCOPE_FILES, REPO_ROOT, AGENT_ID, COMM_BOARD,
                        AGENTS_ROSTER, COMM_MODE) — no dependency on SWE-agent's own
                        (missing) tool libs.
  * problem_statement-> the agent's local_issue.md (full issue + its focus highlight)

The COMMUNICATION HARNESS is a study variable here (`--comm-mode`, `--beliefs`), so the comm
bundle is not used in place: it is MATERIALIZED per instance into `<id>/_comm_bundle/` with
only the bins and tool declarations that harness has. The declaration is the only thing the
model sees, so a cell that lacks addressed messaging must not merely refuse a recipient
argument -- it must not have one. Materializing also archives the exact harness beside the
run, which is what makes a harness comparison reproducible.

Also writes `<id>/roster.json` (the agent->gold_file roster list_agents surfaces) and
`<id>/comm_mode.json` (the harness, so orchestrate.py reads the cell from one source of truth
instead of duplicating flags that could disagree with the generated bundle). The round-based
orchestrator (orchestrate.py) consumes all of these.
"""
import argparse
import json
import shutil
from pathlib import Path

import yaml

from build_runtime_image import derived_runtime_tag
from message_budget import budget_limit, load_tokenizer, tokenizer_digest

REPO_DIR = Path(__file__).resolve().parent.parent.parent          # MASWE-bench_Pro/
ACI_TOOLS = Path(__file__).resolve().parent / "tools"             # .../multiagent_pro/aci/tools
SCOPED_FS_BUNDLE = str(ACI_TOOLS / "scoped_fs")
COMM_BUNDLE_SRC = ACI_TOOLS / "comm"          # template; materialized per instance, see below

REPO_ROOT_IN_IMAGE = "/app"     # Pro images check the repo out at /app (not /testbed)
COMM_BOARD_IN_IMAGE = "/root/comm/board.json"

COMM_MODES = ("broadcast", "p2p")


# --------------------------------------------------------------------------- #
# System / instance templates
#
# Assembled from fragments rather than written out per cell: the only thing that varies
# between communication harnesses is the delivery paragraph, and duplicating the other 20
# lines three times is how they drift apart. Note these strings reach SWE-agent as Jinja
# templates ({{command_docs}} is rendered there), so they are concatenated, never .format()ed.
# --------------------------------------------------------------------------- #
# ONE system prompt, not a set of fragments. The harness cells (broadcast/p2p, scoped/full,
# beliefs) used to each swap a paragraph in; that made the prompt hard to read and easy to
# drift. The tool list below is rendered by SWE-agent from the bundle actually installed, so
# a cell that has `update_belief` documents it there without a paragraph here. NOTE: the text
# describes BROADCAST delivery and repo-wide access minus peer files -- i.e.
# `--comm-mode broadcast` with `--distractors -1`. Other cells need it adjusted.
# --------------------------------------------------------------------------- #
# Communication-harness fragments -- the ONLY text that differs between cells.
#
# Shared by both scaffolds on purpose. "Harness" is the study variable, so the paragraph that
# defines it has to be identical in substance whether the agent is driven by SWE-agent or by
# mini-swe-agent; anything else would confound the scaffold comparison with a prompt
# difference. Only the surrounding tool-mechanics wording differs per scaffold.
# --------------------------------------------------------------------------- #
COORD_BROADCAST = """
Every message you send goes to ALL of your peers at once. There is no way to send a message to just one of them.
"""

COORD_P2P = """
Every message you send can be sent to ONE peer by id, or to ‘all’ of your peers at once. A message addressed to a single agent is delivered to that agent alone, so choose the recipient who can actually act on it.
"""

COORD_BELIEFS = """
You also keep PRIVATE notes on your peers: what each one owns, what they have promised you,
what they still owe you, and whether a claim of theirs has actually shown up in the code. No
peer ever sees your notes, and they are shown back to you at the start of every round. Keep
them current and use them to decide whom to ask for what.
"""

# What the prompt tells an agent about how long messages stay in its context. It has to match
# what orchestrate.py does at run time (--keep-expired-messages), so the choice is recorded in
# comm_mode.json and orchestrate.py refuses a mismatch. The ephemeral wordings are the text every
# earlier sweep ran with; keep them byte-identical or new default runs stop being comparable.
RETENTION_EPHEMERAL_SWE = """\
Messages are not — they arrive once at the beginning of the round
and then they are gone."""

RETENTION_EPHEMERAL_MINI = (
    "However, messages don’t persist. They arrive once and are then gone from subsequent rounds.")

# Last sentence: a superseded signature stays visible in an earlier notice once nothing expires.
RETENTION_CUMULATIVE = (
    "Messages also persist. Each one is delivered once, at the beginning of a round, and then "
    "stays in your context for the rest of the run. If an interface appears with different "
    "signatures in different rounds, the most recent one is current.")

SYSTEM_PROMPT = """\
You are one of several software-engineering agents fixing the same GitHub issue in a shared
repository. You own one file in the repository and you may read and edit anything in this file.

Each agent owns one file. You may read and edit anything in the repository except the files
your peers own; those are invisible to you, and your own file is invisible to them. Run
`scoped_list` to see both lists.

Because your peers cannot read your code, they will not discover the names you choose — you
have to tell them, and they have to tell you. Ask for whatever you need.

The problem statement and requirements below are complete and unedited. What you are not
given is the new interfaces your peers introduce: the interface section lists only the entries
for your own file, plus any that name no file. The names a peer invents are not there.

The run lasts {rounds} rounds. Each round you get up to {steps} steps (tool calls). Messages
you send during a round arrive at your peers at the start of the next one, and theirs arrive
the same way.
{coord}
When you write a name a peer must call — a function, class, or signature — announce it with
`publish_interface`, using the exact name you actually wrote. Publishing a name you have not
written is refused by the tool. Published interfaces persist and are reprinted to everyone at
the start of every round. {retention}

Your team has {rounds} rounds to fix the issue. You can submit your patch multiple times. Your
patch as it stands at the end of the final round is what gets graded to resolve the issue.

Available tools:
{{command_docs}}
"""

INSTANCE_PROMPT = """\
You are working in the repository checked out at {{working_dir}}.

{{problem_statement}}
"""

def system_template(scope_mode: str, comm_mode: str, beliefs: bool,
                    rounds: int = 10, steps_per_round: int = 6,
                    keep_expired: bool = False) -> str:
    """The flat system prompt with this cell's coordination paragraph spliced in.

    Substitution is by `str.replace`, never `str.format`: the prompt also carries the jinja
    literal `{{command_docs}}` that SWE-agent renders later, and `.format()` would silently
    collapse it to `{command_docs}` and break tool documentation for every agent.
    """
    coord = COORD_BROADCAST if comm_mode == "broadcast" else COORD_P2P
    if beliefs:
        coord += COORD_BELIEFS
    return (SYSTEM_PROMPT
            .replace("{coord}", coord)
            .replace("{retention}",
                     RETENTION_CUMULATIVE if keep_expired else RETENTION_EPHEMERAL_SWE)
            .replace("{rounds}", str(rounds))
            .replace("{steps}", str(steps_per_round)))


def instance_template(beliefs: bool) -> str:
    """The task hand-off: where the repo is, and this agent's (redacted) issue text."""
    return INSTANCE_PROMPT


# --------------------------------------------------------------------------- #
# Comm bundle materialization
# --------------------------------------------------------------------------- #
def materialize_comm_bundle(inst_dir: Path, *, comm_mode: str, beliefs: bool) -> str:
    """Write `<inst_dir>/_comm_bundle/` holding exactly the tools this harness has.

    SWE-agent reads a bundle's declarations from `<bundle>/config.yaml` at a fixed path and
    hard-fails at agent.setup() if a declared tool has no matching bin (tools.py
    _check_available_commands), so declarations and bins must be selected together -- which is
    the whole reason this is generated rather than switched at runtime.
    """
    defs = yaml.safe_load((COMM_BUNDLE_SRC / "tool_defs.yaml").read_text())
    selected = {
        "list_agents": defs["list_agents"],
        "send_message": defs[f"send_message_{comm_mode}"],
        "publish_interface": defs["publish_interface"],
    }
    if beliefs:
        selected["update_belief"] = defs["update_belief"]

    out = inst_dir / "_comm_bundle"
    shutil.rmtree(out, ignore_errors=True)            # never leave a previous cell's tools behind
    (out / "bin").mkdir(parents=True, exist_ok=True)
    (out / "lib").mkdir(parents=True, exist_ok=True)
    shutil.copy2(COMM_BUNDLE_SRC / "install.sh", out / "install.sh")
    for f in sorted((COMM_BUNDLE_SRC / "lib").glob("*.py")):
        shutil.copy2(f, out / "lib" / f.name)
    for name in selected:                             # bin name == tool name, by construction
        dst = out / "bin" / name
        shutil.copy2(COMM_BUNDLE_SRC / "bin" / name, dst)
        dst.chmod(0o755)
    (out / "config.yaml").write_text(
        yaml.safe_dump({"tools": selected}, sort_keys=False, width=100)
    )
    return str(out.resolve())


def build_agent_config(spec, agent, inst_dir, *, model, cost_limit, roster, comm_bundle,
                      rounds=10, steps_per_round=6,
                       api_base=None, call_limit=0, submit_gate=False, last_n_observations=6,
                       comm_mode="p2p", beliefs=False, keep_expired=False):
    inst_id = spec["instance_id"]
    aid = agent["id"]
    scope_mode = agent.get("scope_mode", "allow")
    model_cfg = {"name": model, "per_instance_cost_limit": cost_limit, "top_p": None}
    if call_limit:
        model_cfg["per_instance_call_limit"] = call_limit
    if api_base:
        # Self-hosted / institute-proxied OpenAI-compatible endpoint (e.g. ASU RC). litellm has
        # no built-in pricing for these model names -- generate() already made sure (via
        # model_pricing.ensure_registered) that pricing is either already known to litellm or
        # saved in custom_model_pricing.json, so completion_cost() at run time succeeds and
        # per_instance_cost_limit works normally instead of needing to be forced to 0.
        # api_key uses "$ENV_VAR" indirection (GenericAPIModelConfig resolves it from os.environ
        # at call time) so the real secret never lands in the generated solver.yaml.
        model_cfg["api_base"] = api_base
        model_cfg["api_key"] = "$OPENAI_API_KEY"
    return {
        "env": {
            "deployment": {
                "type": "docker",
                # A swe-rex *runtime* image derived from the Pro base (see
                # build_runtime_image.py): it bakes in a glibc-2.31-compatible portable
                # Python + swerex-remote on PATH. python_standalone_dir=None + pull=never
                # means swe-rex just execs the pre-installed server — no per-run compile,
                # no in-container network. orchestrate.py builds this tag before start.
                "image": derived_runtime_tag(spec["image"]),
                "python_standalone_dir": None,
                "pull": "never",
            },
            "repo": {
                "type": "preexisting",
                "repo_name": "app",            # -> SWE-agent cd's /app and resets there
                "base_commit": spec["base_commit"],
            },
        },
        "agent": {
            # top_p=null: SWE-agent defaults top_p=1.0 and sends it whenever temperature
            # isn't set (the default path), but Sonnet 5 rejects top_p ("deprecated for this
            # model") with a BadRequestError that retry-loops forever. 1.0 is the identity
            # value, so dropping it is behavior-neutral for models that still accept it.
            "model": model_cfg,
            "templates": {
                "system_template": system_template(scope_mode, comm_mode, beliefs,
                                                   rounds, steps_per_round, keep_expired),
                "instance_template": instance_template(beliefs),
                "next_step_template": "OBSERVATION:\n{{observation}}",
                "next_step_no_output_template":
                    "Your command ran successfully and did not produce any output.",
            },
            "tools": {
                "enable_bash_tool": False,
                "parse_function": {"type": "function_calling"},
                "submit_command": "scoped_submit",
                "env_variables": {
                    "REPO_ROOT": REPO_ROOT_IN_IMAGE,
                    "SCOPE_FILES": json.dumps(agent["scope"]),
                    # scope_mode="allow": SCOPE_FILES is a strict allowlist (gold + distractors).
                    # scope_mode="full": denylist -- any in-repo path is editable EXCEPT SCOPE_DENY
                    # (the other agents' gold files); SCOPE_FILES then names only the primary file.
                    "SCOPE_MODE": scope_mode,
                    "SCOPE_DENY": json.dumps(agent.get("deny", [])),
                    "AGENT_ID": aid,
                    "COMM_BOARD": COMM_BOARD_IN_IMAGE,
                    "AGENTS_ROSTER": json.dumps(roster),
                    # Communication harness. The generated bundle already withholds the
                    # recipient argument in broadcast mode; send_message re-forces to="all"
                    # from this var so the topology cannot be circumvented either way.
                    "COMM_MODE": comm_mode,
                    # --submit-gate only: scoped_submit refuses until the agent has announced
                    # any public def/class its edits delete. Empty string = gate off
                    # (scoped_submit tests [ -n "$SUBMIT_GATE" ]).
                    "SUBMIT_GATE": "1" if submit_gate else "",
                },
                "bundles": [
                    {"path": SCOPED_FS_BUNDLE},
                    {"path": comm_bundle},
                ],
            },
            # Sliding window over ALL observations ever, not per round -- SWE-agent has no
            # notion of rounds. n=5 (the SWE-agent 0.7 default) is tuned for a single-agent
            # loop where stale file dumps are noise. Peer messages are NOT at risk from it any
            # more: they are pushed into history as message_type "user", and
            # last_n_observations only ever elides message_type "observation". Still worth
            # raising past --steps-per-round so an agent keeps a full round of its own file
            # views in view.
            "history_processors": [
                {"type": "last_n_observations", "n": last_n_observations}
            ],
        },
        "problem_statement": {
            "type": "text_file",
            "path": str((inst_dir / aid / "local_issue.md").resolve()),
            "id": f"{inst_id}__{aid}",
        },
        "output_dir": str((inst_dir / aid / "traj").resolve()),
    }


# --------------------------------------------------------------------------- #
# mini-swe-agent config
# --------------------------------------------------------------------------- #
# EVERY fence in this prompt is FLUSH-LEFT, and Rule 5's record-your-work command is stated
# INLINE in backticks on purpose -- do not re-wrap it in a fenced block, and do not indent any of
# the existing fences (there are five pairs: one in `## Response format`, four in
# `## Command examples`).
#
# mini parses an action with `re.findall(r"```bash\s*\n(.*?)\n```", ..., re.DOTALL)`, which
# requires the CLOSING fence to follow a newline directly. Measured against that exact regex: a
# flush-left fence yields 1 action; the same fence indented four spaces (which is what it looks
# like nested inside a numbered list item) yields ZERO -- a FormatError. Models mirror the shape
# they are shown, and Rule 5 is the shape in front of the model exactly when it goes to record its
# work, the step where a parse failure is most expensive. Keeping a single flush-left demo in
# `## Response format` removes the inconsistency rather than reducing it.
MINI_SYSTEM = """\
You are one of several software-engineering agents that can interact with a computer, and are collaborating to resolve a GitHub issue in a shared repository. You will be provided the problem statement that describes the issue to be resolved in the repository, and also an interface section  which lists the new entries for your own file.

Each agent (including you) is responsible for working on the one unique file that you get assigned as marked by “your responsibility” and submitting the patch for that file.  You may read and edit anything in this file. You also have full read/write access to the entire repository except the files owned by your peers. Similarly, the file assigned to you is not available to them.

Focus on your assigned file, but edit any other file you need to make the fix complete and consistent. You need to coordinate with the peer agents to resolve the issue.

## Response format

Your response must contain exactly ONE bash code block with ONE command (or several commands
connected with && or ||). Before the command, write a short explanation of what you are about to
do and why.

Example:

Your reasoning and analysis here. Explain why you want to perform the action.

```bash
your_command_here
```

Responses that do not follow this format are rejected.

## Command examples

Create a new file:

```bash
cat <<'EOF' > newfile.py
import numpy as np
hello = "world"
print(hello)
EOF
```

Edit files with sed:

```bash
# Replace all occurrences
sed -i 's/old_string/new_string/g' filename.py

# Replace only the first occurrence
sed -i 's/old_string/new_string/' filename.py

# Replace first occurrence on line 1
sed -i '1s/old_string/new_string/' filename.py

# Replace all occurrences in lines 1-10
sed -i '1,10s/old_string/new_string/g' filename.py
```

View file content:

```bash
# View specific lines with numbers
nl -ba filename.py | sed -n '10,20p'
```

### Any other command you want to run

```bash
anything
```

## Coordination

Your peers cannot read your code, so they will not know the names you choose.  You have to tell them, and they have to tell you. Ask for what you need, and answer what you are asked.
{coord}
When you write a name a peer may call (a function, class, or signature), you should announce it to everyone using the `publish_interface` command, using the exact name you actually wrote. Publishing a name you have not written is refused by the tool. Note that the interface always goes to everyone. Published interfaces persist and are reprinted to all agents at the beginning of every round. {retention}

The following commands are on your PATH alongside the usual shell commands. You can use these to coordinate with your peers:

  list_agents                         who your peers are and which file each owns
{comm_docs}

## Rounds, and recording your work

The run lasts {rounds} rounds. Each round you get up to {steps} steps (commands). Messages you send during a round arrive at your peers at the start of the next one, and theirs arrive the same way.

## Rules

1. Every response must contain exactly one action.
2. The action must be enclosed in triple backticks.
3. Directory and environment variable changes are not persistent. Every action runs in a new
   subshell. You can prefix an action with `MY_ENV_VAR=MY_VALUE cd /path/to/working/dir && ...`,
   or write and load environment variables from files.
4. To coordinate with your peers, use the above defined commands only.
5. To record the work you have done so far, run `echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT` as the only command. Do not combine it with anything else. That ends your turn for the current round only. It does not end the run and it is not your last word: the run continues to the final round regardless, you keep getting turns so that peers can still reach you, and you are expected to run it again in a later round if a peer tells you something that changes your file. Your file as it stands at the end of the final round is what gets graded.
"""

# --------------------------------------------------------------------------- #
# --interface-sharing on_request: share names when asked, and route interfaces like messages
# --------------------------------------------------------------------------- #
# Derived from MINI_SYSTEM by replacing its two interface paragraphs, so everything else in the
# two prompts is identical by construction. MINI_SYSTEM itself stays as every earlier sweep ran it.
_ANNOUNCE_INTRO = (
    "Your peers cannot read your code, so they will not know the names you choose.  You have to "
    "tell them, and they have to tell you. Ask for what you need, and answer what you are asked.")
_ANNOUNCE_PUBLISH = (
    "When you write a name a peer may call (a function, class, or signature), you should announce "
    "it to everyone using the `publish_interface` command, using the exact name you actually "
    "wrote. Publishing a name you have not written is refused by the tool. Note that the "
    "interface always goes to everyone. Published interfaces persist and are reprinted to all "
    "agents at the beginning of every round. {retention}")
_ON_REQUEST_INTRO = (
    "Your peers cannot read your code, so they will not know the names of the functions and "
    "classes you introduce or modify in your files. Tell them if they ask. In the same way, they "
    "will share the names they introduced or modified in their files if you ask. If you rename, "
    "remove, or change the signature of a function or class that already exists, you may tell the "
    "peers it affects without waiting to be asked. Ask for what you need, and answer what you are "
    "asked.")
_ON_REQUEST_PUBLISH = (
    "To share a name (a function, class, or signature), use the `publish_interface` command with "
    "the exact name you actually wrote. Publishing a name you have not written is refused by the "
    "tool. {routing} {retention}")
assert MINI_SYSTEM.count(_ANNOUNCE_INTRO) == 1 and MINI_SYSTEM.count(_ANNOUNCE_PUBLISH) == 1
MINI_SYSTEM_ON_REQUEST = (MINI_SYSTEM.replace(_ANNOUNCE_INTRO, _ON_REQUEST_INTRO)
                          .replace(_ANNOUNCE_PUBLISH, _ON_REQUEST_PUBLISH))

INTERFACE_ROUTING = {
    "broadcast": "A published interface is delivered the same way as a message: it goes to ALL of "
                 "your peers at once.",
    "p2p": "A published interface is delivered the same way as a message: to ONE peer by id, or "
           "to 'all' of your peers at once.",
}
INTERFACE_PERSIST = {
    "broadcast": "Published interfaces are reprinted to all agents at the beginning of every round.",
    "p2p": "Published interfaces are reprinted at the beginning of every round to the peers you "
           "sent them to.",
}
# Follows INTERFACE_PERSIST. Says "reprinted", not "persist": a kept message stays in the history
# but is never shown again, and one word for both behaviours blurred that.
RETENTION_PERSIST_EPHEMERAL = (
    "Messages are not reprinted: each one is delivered once, at the beginning of a round, and is "
    "then gone from subsequent rounds.")
RETENTION_PERSIST_CUMULATIVE = (
    "Messages are not reprinted: each one is delivered once, at the beginning of a round, and "
    "then stays in your context for the rest of the run. If an interface appears with different "
    "signatures in different rounds, the most recent one is current.")
# With persistence off an interface has exactly a message's lifetime, so one sentence covers both.
RETENTION_ONCE_EPHEMERAL = (
    "Messages and published interfaces don't persist. They arrive once and are then gone from "
    "subsequent rounds.")
RETENTION_ONCE_CUMULATIVE = (
    "Messages and published interfaces are each delivered once, at the beginning of a round, and "
    "then stay in your context for the rest of the run. If an interface appears with different "
    "signatures in different rounds, the most recent one is current.")

INTERFACE_SHARING = ("announce", "on_request")
INTERFACE_PERSISTENCE = ("persist", "once")

# The coordination prose from the December 27 compact Qwen sweeps.
_COMPACT_RETENTION = ("Messages and published interfaces are each delivered once, at the beginning "
                      "of a round, and then stay in your context for the rest of the run.")
COMPACT_COORD = {
    "broadcast": ("Every message you send goes to ALL of your peers at once. To share a name (a "
                  "function, class, or signature) with ALL of your peers at once, use the "
                  "`publish_interface` command with the exact name you actually wrote. Publishing "
                  "a name you have not written is refused by the tool. " + _COMPACT_RETENTION),
    "p2p": ("Every message you send can be sent to ONE peer by id, or to ‘all’ of your peers "
            "at once. To share a name (a function, class, or signature), use the "
            "`publish_interface` command with the exact name you actually wrote. Publishing a name "
            "you have not written is refused by the tool. A published interface is delivered the "
            "same way as a message: to ONE peer by id, or to 'all' of your peers at once. "
            + _COMPACT_RETENTION),
}
COMPACT_BELIEFS = (" You are also allowed to keep PRIVATE notes on all your peers. Other agents "
                   "cannot see your notes. Your notes are shown back to you at the start of every "
                   "round.")


def mini_system_prompt(*, coord, comm_docs, rounds, steps, comm_mode, keep_expired,
                       interface_sharing="announce", interface_persistence="persist",
                       coordination_text="full", beliefs=False, message_budget=None):
    """The mini system prompt for one run's interface settings."""
    kw = dict(coord=coord, comm_docs=comm_docs, rounds=rounds, steps=steps)
    if interface_sharing == "announce":
        retention = RETENTION_CUMULATIVE if keep_expired else RETENTION_EPHEMERAL_MINI
        prompt = MINI_SYSTEM.format(retention=retention, **kw)
    else:
        if interface_persistence == "persist":
            retention = (INTERFACE_PERSIST[comm_mode] + " "
                         + (RETENTION_PERSIST_CUMULATIVE if keep_expired
                            else RETENTION_PERSIST_EPHEMERAL))
        else:
            retention = RETENTION_ONCE_CUMULATIVE if keep_expired else RETENTION_ONCE_EPHEMERAL
        prompt = MINI_SYSTEM_ON_REQUEST.format(retention=retention,
                                               routing=INTERFACE_ROUTING[comm_mode], **kw)
    if coordination_text == "compact":
        head = "## Coordination\n\n"
        start = prompt.index(head) + len(head)
        end = prompt.index("The following commands are on your PATH", start)
        prose = COMPACT_COORD[comm_mode] + (COMPACT_BELIEFS if beliefs else "")
        prompt = prompt[:start] + prose + "\n\n" + prompt[end:]
    if message_budget:
        limit = message_budget["per_agent_tokens"]
        prompt += (
            f"\n## Message budget\n\nYou have {limit} tokens total for the bodies of ordinary "
            "messages you send through `send_message` across the entire run. The host enforces "
            "your own cap across rounds. A broadcast costs the same as sending its body to one "
            "peer. The host reports the cost and your remaining balance after each attempt. "
            "If a message would exceed your remaining budget, it is rejected and you can retry "
            "with a shorter message. Receiving messages and publishing actual interface "
            "contracts with `publish_interface` are free. Reserve interface publications for "
            "signatures and usage details.\n"
        )
    return prompt


MINI_INSTANCE = """\
The repository is checked out at {{working_dir}}.

{{problem_statement}}
"""

def swebp_templates() -> dict:
    """The SWE-bench Pro paper's own mini config, read from the submodule at generation time.

    Used for `action_observation_template` and `format_error_template` so the multi-agent mini arm
    wraps observations EXACTLY as the single-agent arm does. Without this, `build_mini_config` set
    neither and mini's bare defaults applied -- `action_observation_template` was
    `Observation: {{output}}` (23 chars), so raw command output entered context untruncated and
    with no visible returncode, while the solo arm got swebp's 867-char version with a
    10,000-character cap, a head/tail split and `<returncode>`. On an arm that also has no history
    processor, and on a gateway that ignores prompt caching, that was unbounded context growth and
    an agent unable to tell a failed command from a silent one (things_to_fix B1).

    Read rather than copied so it tracks upstream, and so solo and multi-agent cannot drift --
    `solo/build_solo.py::load_swebp_templates` reads the same file for the same reason.
    """
    p = REPO_DIR / "mini-swe-agent" / "src" / "minisweagent" / "config" / "swebp.yaml"
    if not p.is_file():
        raise SystemExit(f"missing {p} -- run `git submodule update --init --recursive`")
    return yaml.safe_load(p.read_text())


_MINI_COMM_DOCS = {
    "broadcast": ("  send_message --message '<text>'     say something to EVERY peer at once\n"
                  "  publish_interface '<signature>' --description '<text>'\n"
                  "                                      announce a name peers must code against\n"),
    "p2p": ("  send_message <agent_id|all> --message '<text>'\n"
            "                                      message one peer, or all of them\n"
            "  publish_interface '<signature>' --description '<text>'\n"
            "                                      announce a name peers must code against\n"),
}
# on_request: publish_interface takes send_message's recipient argument in p2p.
_MINI_COMM_DOCS_ON_REQUEST = {
    "broadcast": ("  send_message --message '<text>'     say something to EVERY peer at once\n"
                  "  publish_interface '<signature>' --description '<text>'\n"
                  "                                      share a name with EVERY peer at once\n"),
    "p2p": ("  send_message <agent_id|all> --message '<text>'\n"
            "                                      message one peer, or all of them\n"
            "  publish_interface <agent_id|all> '<signature>' --description '<text>'\n"
            "                                      share a name with one peer, or all of them\n"),
}
_MINI_BELIEF_DOC = ("  update_belief <agent_id> --note '<text>'\n"
                    "                                      private note about a peer; nobody else sees it\n")


def build_mini_config(spec, agent, inst_dir, *, model, roster, comm_bundle, api_base,
                      call_limit, submit_gate, comm_mode, beliefs, rounds, steps_per_round,
                      reasoning_effort=None, request_timeout=None, keep_expired=False,
                      temperature=None, interface_sharing="announce",
                      interface_persistence="persist", seal_upstream=False,
                      coordination_text="full", message_budget=None):
    """mini-swe-agent config for one agent.

    Carries the three fixes the Pro images need, each of which is a silent failure otherwise:
      * cwd /app        -- mini defaults to "/", so the agent is told the repo is at the wrong
                           place and finds an empty directory;
      * --entrypoint "" -- the images set ENTRYPOINT ["/bin/bash"], so mini's
                           `docker run <image> sleep N` becomes `/bin/bash sleep N`, exits 126,
                           and EVERY later command returns "No such container";
      * step_limit      -- litellm has no price for these gateway models and mini reports
                           $0.00, so cost_limit is inert; the call budget is the real ceiling.
    """
    # Loaded here rather than at import time: swebp_templates() exits if the submodule is absent,
    # and that must not break importing this module for the swe-agent path or for tooling.
    swebp = swebp_templates()["agent"]
    aid = agent["id"]
    scope_mode = agent.get("scope_mode", "allow")
    coord = COORD_BROADCAST if comm_mode == "broadcast" else COORD_P2P
    if beliefs:
        coord += COORD_BELIEFS
    docs = (_MINI_COMM_DOCS if interface_sharing == "announce"
            else _MINI_COMM_DOCS_ON_REQUEST)[comm_mode] + (_MINI_BELIEF_DOC if beliefs else "")
    # MINI_SYSTEM is .format()-safe: unlike SYSTEM_PROMPT it holds no jinja placeholders
    # (mini renders only the INSTANCE template), so the braces here are all real slots.
    model_cfg = {"model_name": model, "model_kwargs": {"drop_params": True}}
    # Unset means the key is absent, so the request carries no temperature and the provider's
    # own default applies. Runs generated before this option existed all had 0.0 here.
    if temperature is not None:
        model_cfg["model_kwargs"]["temperature"] = temperature
    if api_base:
        model_cfg["model_kwargs"]["api_base"] = api_base
    if reasoning_effort:
        # `drop_params: True` above makes litellm DISCARD any param it does not consider
        # supported for the target model, silently and client-side. For a gateway model
        # (openai/<name> against --api-base) litellm has no model_info, so reasoning_effort is
        # not in get_supported_openai_params() and would never reach the wire -- the config
        # would read as if effort were set while every request went out without it. Naming it
        # in allowed_openai_params forces it through without turning drop_params off, which
        # would instead raise UnsupportedParamsError on this and every other such param.
        model_cfg["model_kwargs"]["reasoning_effort"] = reasoning_effort
        model_cfg["model_kwargs"].setdefault("allowed_openai_params", []).append(
            "reasoning_effort")
    if request_timeout:
        # mini passes no timeout of its own, so a slow endpoint hits the client default, fails,
        # and is RETRIED FROM SCRATCH (APITimeoutError is not in mini's no-retry list) -- each
        # retry regenerating the same output, so a call that needs 13 minutes never completes.
        # litellm honours `timeout` through drop_params (verified: a 1s cap fails at 1.4s).
        model_cfg["model_kwargs"]["timeout"] = request_timeout
    return {
        "environment": {
            "environment_class": "mini_scaffold.ScopedDockerEnvironment",
            "image": spec["image"],
            "cwd": REPO_ROOT_IN_IMAGE,
            # --rm is REPEATED, not implied: mini's run_args default is ["--rm"] and setting the
            # field REPLACES that list rather than appending to it, so passing --entrypoint alone
            # silently drops the auto-cleanup. Every container then survives its run -- 14 exited
            # minisweagent-* containers were found left over from the 13.5 runs, and a full
            # 3-cell sweep over the 34-instance set starts ~540 of them, each holding a writable
            # layer on a root filesystem that has already hit 100% once (11.5).
            # --entrypoint "" itself is mandatory: these images set ENTRYPOINT ["/bin/bash"], so
            # mini's `docker run -d <image> sleep N` becomes `/bin/bash sleep N`, exits 126, and
            # every later command returns "No such container" (13.4).
            # --seal-upstream cuts the network as well: model calls are made from the host and
            # the container is only reached through `docker exec`, so nothing here needs it.
            "run_args": ["--rm", "--entrypoint", ""]
                        + (["--network", "none"] if seal_upstream else []),
            "repo_root": REPO_ROOT_IN_IMAGE,
            "scope_deny": agent.get("deny", []),
            # Peer sources are removed from the worktree at start (mini_scaffold.seal_script),
            # but only in a sealed run: --seal-upstream means peer files hidden, history cut at
            # the base commit and no network. An open run keeps only the text guard (scope_deny).
            # The base commit lets the git guard allow `git diff <base>` as a working-tree diff.
            "scope_seal": bool(seal_upstream),
            "scope_base_commit": spec.get("base_commit", ""),
            "env": {
                "REPO_ROOT": REPO_ROOT_IN_IMAGE,
                "SCOPE_FILES": json.dumps(agent["scope"]),
                "SCOPE_MODE": scope_mode,
                "SCOPE_DENY": json.dumps(agent.get("deny", [])),
                "AGENT_ID": aid,
                "COMM_BOARD": COMM_BOARD_IN_IMAGE,
                "AGENTS_ROSTER": json.dumps(roster),
                "COMM_MODE": comm_mode,
                **({"MASWE_MESSAGE_BUDGETED": "1"} if message_budget else {}),
                # No SUBMIT_GATE here, deliberately. Its only readers are
                # tools/{mini,scoped_fs}/bin/scoped_submit and scoped_fs/lib/submit_gate.py, none
                # of which MiniScaffold installs any more -- mini records a round by echoing the
                # sentinel itself. Setting the variable would imply a gate that cannot fire, which
                # is worse than not setting it: `--submit-gate` is now SWE-agent-only and the
                # generated config should say so by omission rather than claim otherwise.
                # The comm bins are installed here by MiniScaffold._install_tools().
                "PATH": "/root/tools/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:"
                        "/usr/bin:/sbin:/bin",
                "PYTHONPATH": "/root/tools/lib",
                # Read by tools/comm/bin/publish_interface; absent means the announce behaviour.
                **({"INTERFACE_SHARING": interface_sharing,
                    "INTERFACE_PERSISTENCE": interface_persistence}
                   if interface_sharing != "announce" else {}),
            },
        },
        "agent": {
            "system_template": mini_system_prompt(
                coord=coord, comm_docs=docs, rounds=rounds, steps=steps_per_round,
                comm_mode=comm_mode, keep_expired=keep_expired,
                interface_sharing=interface_sharing,
                interface_persistence=interface_persistence,
                coordination_text=coordination_text, beliefs=beliefs,
                message_budget=message_budget),
            "instance_template": MINI_INSTANCE,
            # Taken from the paper's swebp.yaml, identical to the solo arm (see swebp_templates):
            # the 10k-capped head/tail observation wrapper with <returncode>, and the full
            # format-error text. Previously unset, so mini's 23-char and 61-char defaults applied.
            "action_observation_template": swebp["action_observation_template"],
            "format_error_template": swebp["format_error_template"],
            # 0 = unlimited. The orchestrator bounds steps per round itself; this is the
            # whole-run backstop that replaces the inert cost limit.
            "step_limit": call_limit or (rounds * steps_per_round),
            "cost_limit": 0,
        },
        "model": model_cfg,
    }


def generate(inst_dir: Path, *, model, cost_limit, dockerhub_username, api_base=None,
             call_limit=0, submit_gate=False, last_n_observations=6, comm_mode="p2p",
             beliefs=False, scaffold="swe-agent", rounds=10, steps_per_round=6,
             reasoning_effort=None, request_timeout=None, keep_expired=False,
             temperature=None, interface_sharing="announce", interface_persistence="persist",
             seal_upstream=False, coordination_text="full", message_budget=None):
    spec = json.loads((inst_dir / "spec.json").read_text())
    inst_id = spec["instance_id"]

    # Resolve the Pro image (same derivation the evaluator uses).
    import sys
    sys.path.insert(0, str(REPO_DIR / "helper_code"))
    from image_uri import get_dockerhub_image_uri
    spec["image"] = get_dockerhub_image_uri(inst_id, dockerhub_username, spec["repo"])
    if seal_upstream:
        from build_sealed_images import require_sealed
        spec["image"] = require_sealed(spec["image"])

    roster = [{"id": a["id"], "gold_file": a["gold_file"]} for a in spec["agents"]]
    (inst_dir / "roster.json").write_text(json.dumps(roster, indent=2))
    # One source of truth for the cell AND the framework: the artifacts written below
    # (solver.yaml vs mini.yaml, and which comm bins exist) already commit to both, so
    # orchestrate.py reads them back rather than taking flags that could disagree.
    (inst_dir / "comm_mode.json").write_text(
        json.dumps({"mode": comm_mode, "beliefs": bool(beliefs),
                    "scaffold": scaffold,
                    # What the system prompt TELLS the agent; orchestrate.py checks its own
                    # --keep-expired-messages against this before starting any container.
                    "message_retention": "cumulative" if keep_expired else "ephemeral",
                    # Read back by orchestrate.py, which owns the per-round reprinting.
                    "interface_sharing": interface_sharing,
                    "interface_persistence": interface_persistence,
                    **({"coordination_text": coordination_text} if coordination_text != "full" else {}),
                    **({"message_budget": message_budget} if message_budget else {}),
                    # True: solvers run on `image` with no network, and orchestrate.py checks
                    # every container before its first step.
                    "seal_upstream": bool(seal_upstream),
                    "image": spec["image"],
                    # "default" = none sent, the provider decides. Folders without this field
                    # predate it: their mini runs were configured with 0.0.
                    "temperature": "default" if temperature is None else temperature},
                   indent=2)
    )
    comm_bundle = materialize_comm_bundle(inst_dir, comm_mode=comm_mode, beliefs=beliefs)

    written = []
    for agent in spec["agents"]:
        if scaffold == "mini":
            cfg = build_mini_config(spec, agent, inst_dir, model=model, roster=roster,
                                    comm_bundle=comm_bundle, api_base=api_base,
                                    call_limit=call_limit, submit_gate=submit_gate,
                                    comm_mode=comm_mode, beliefs=beliefs,
                                    rounds=rounds, steps_per_round=steps_per_round,
                                    reasoning_effort=reasoning_effort,
                                    request_timeout=request_timeout,
                                    keep_expired=keep_expired, temperature=temperature,
                                    interface_sharing=interface_sharing,
                                    interface_persistence=interface_persistence,
                                    seal_upstream=seal_upstream,
                                    coordination_text=coordination_text,
                                    message_budget=message_budget)
            out = inst_dir / agent["id"] / "mini.yaml"
        else:
            cfg = build_agent_config(spec, agent, inst_dir, model=model,
                                     cost_limit=cost_limit, roster=roster,
                                     comm_bundle=comm_bundle,
                                     rounds=rounds, steps_per_round=steps_per_round,
                                     api_base=api_base, call_limit=call_limit,
                                     submit_gate=submit_gate,
                                     last_n_observations=last_n_observations,
                                     comm_mode=comm_mode, beliefs=beliefs,
                                     keep_expired=keep_expired)
            out = inst_dir / agent["id"] / "solver.yaml"
        out.write_text(yaml.safe_dump(cfg, sort_keys=False, width=100))
        written.append(out)
    return spec["image"], written


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--output", default="multiagent_pro_out",
                    help="Build-output root containing <id>/spec.json")
    ap.add_argument("--instances", nargs="*", help="Restrict to these instance ids")
    ap.add_argument("--model", default="claude-sonnet-4-6", help="LM name for solver agents")
    ap.add_argument("--per-instance-cost-limit", type=float, default=1.0)
    ap.add_argument("--dockerhub_username", default="jefzda")
    ap.add_argument("--api-base", default=None,
                    help="Custom OpenAI-compatible endpoint (e.g. an institute-hosted proxy). "
                         "api_key is read from $OPENAI_API_KEY at run time. If --model isn't "
                         "already priced by litellm, pass --price-per-million-tokens and "
                         "--context-window (from your institute's model page) the first time; "
                         "the pricing is saved to custom_model_pricing.json and reused after.")
    ap.add_argument("--price-per-million-tokens", type=float, default=None,
                    help="INPUT $ price per 1M tokens for an unregistered --model (from your "
                         "institute/provider's model page). Applied to output too unless "
                         "--output-price-per-million-tokens is given. Only needed once per "
                         "model name; a saved SPLIT rate is never flattened by this flag.")
    ap.add_argument("--output-price-per-million-tokens", type=float, default=None,
                    help="OUTPUT $ price per 1M tokens, when the provider publishes input and "
                         "output separately. Frontier models always do and the gap is wide "
                         "(Opus 5.5 is $4/M in, $20/M out), so a blended rate understates a "
                         "100k-in/10k-out turn by 27% and the cost limit overspends to match.")
    ap.add_argument("--context-window", type=int, default=None,
                    help="Context window (tokens) for an unregistered --model. Only needed once "
                         "per model name; paired with --price-per-million-tokens.")
    ap.add_argument("--reasoning-effort", default=None,
                    choices=("minimal", "low", "medium", "high"),
                    help="Pass reasoning_effort to the model. mini scaffold only. Forced past "
                         "drop_params via allowed_openai_params, since litellm reports it "
                         "unsupported for gateway models and would otherwise drop it silently. "
                         "NOTE: that it is SENT is verified; that the provider HONOURS it is "
                         "not necessarily so -- the ASU gateway accepts arbitrary unknown "
                         "params without error, and on qwen3-235b-a22b high/low/unset differ "
                         "by less than the backend's own nondeterminism at temperature 0.")
    ap.add_argument("--temperature", type=float, default=None,
                    help="Sampling temperature (mini scaffold only). Unset, none is sent and "
                         "the model's own default applies. Pass 0.0 to reproduce mini runs "
                         "made before this option existed.")
    ap.add_argument("--request-timeout", type=float, default=None,
                    help="Per-request model timeout in seconds (mini scaffold only). Unset, the "
                         "client default applies and a call slower than it is retried from "
                         "scratch until mini's 10 attempts run out. Measured on qwen3-235b-a22b "
                         "(ASU RC, ~20 tok/s): ~80s per step with thinking off, ~760s with it on.")
    ap.add_argument("--per-instance-call-limit", type=int, default=0,
                    help="Hard cap on API calls per agent, independent of $ cost. Extra safety "
                         "net alongside per-instance-cost-limit.")
    ap.add_argument("--scaffold", choices=("swe-agent", "mini"), default="swe-agent",
                    help="Agent framework. 'swe-agent' writes agent_<k>/solver.yaml and a "
                         "function-calling tool surface; 'mini' writes agent_<k>/mini.yaml "
                         "and gives the agent raw bash, with peer files guarded by "
                         "mini_scaffold.ScopedDockerEnvironment. Recorded in comm_mode.json "
                         "so orchestrate.py picks the matching backend automatically.")
    ap.add_argument("--rounds", type=int, default=10,
                    help="Rounds the run will use. Only written into the prompt text (the "
                         "orchestrator owns the real loop) -- keep it equal to "
                         "orchestrate.py --rounds or the prompt lies to the agent.")
    ap.add_argument("--steps-per-round", type=int, default=6,
                    help="Steps per round, same caveat as --rounds.")
    ap.add_argument("--keep-expired-messages", action="store_true",
                    help="Tell agents that messages stay in context for the whole run. Pass it "
                         "here AND to orchestrate.py, which does the actual retention and "
                         "refuses to start if the two disagree.")
    ap.add_argument("--interface-sharing", choices=INTERFACE_SHARING, default="announce",
                    help="'announce' (default, what every earlier sweep ran): agents are told to "
                         "announce each name they write, and publish_interface always goes to "
                         "everyone. 'on_request': agents are told to share names when asked, and "
                         "publish_interface is routed like send_message, so in p2p it can go to "
                         "one peer. Mini scaffold only.")
    ap.add_argument("--interface-persistence", choices=INTERFACE_PERSISTENCE, default="persist",
                    help="'persist' (default): interfaces are reprinted at the start of every "
                         "round to whoever received them. 'once': an interface is delivered once "
                         "and then treated exactly like a message (see --keep-expired-messages). "
                         "'once' requires --interface-sharing on_request. orchestrate.py reads "
                         "both settings from comm_mode.json.")
    ap.add_argument("--coordination-text", choices=("full", "compact"), default="full",
                    help="Use the compact prompt from the latest Qwen sweeps. Requires the mini "
                         "scaffold, on-request sharing, once-only interfaces and cumulative retention.")
    ap.add_argument("--message-budget", metavar="TIER_OR_TOKENS",
                    help="Whole-run cap per mini agent for ordinary outgoing message-body tokens. "
                         "Choose tight (96), medium (256), liberal (512), or a positive integer.")
    ap.add_argument("--message-tokenizer", type=Path, metavar="TOKENIZER_JSON",
                    help="Local model tokenizer.json used to count outgoing message-body tokens.")
    ap.add_argument("--seal-upstream", action="store_true",
                    help="Keep the real fix out of reach: run solvers on images whose git "
                         "history ends at the base commit (aci/build_sealed_images.py, which "
                         "must have been run) and with no network, and remove peers' files from "
                         "each container. orchestrate.py checks every container and stops the "
                         "instance if the history or network check fails. Without this flag a "
                         "run is open: only the text guard keeps agents out of peers' files. "
                         "Mini scaffold only.")
    ap.add_argument("--comm-mode", choices=COMM_MODES, default="p2p",
                    help="Communication harness (default: p2p). 'p2p': send_message may be "
                         "addressed to one "
                         "peer by id (delivered to that agent alone) or to 'all'. 'broadcast': "
                         "send_message has NO recipient argument at all and always reaches "
                         "every peer. publish_interface broadcasts in both, unless "
                         "--interface-sharing on_request. Delivery is push "
                         "in both -- there is no read tool; the host injects each agent's "
                         "messages into its context at the start of the next round.")
    ap.add_argument("--beliefs", action="store_true",
                    help="Give agents `update_belief <peer> --note ...`: a PRIVATE per-peer "
                         "note store no other agent ever sees, shown back to the agent at the "
                         "start of every round and archived per round for analysis. Without "
                         "it, agents must infer whom to address from the messages themselves.")
    ap.add_argument("--last-n-observations", type=int, default=6, metavar="N",
                    help="Keep the full text of only the last N tool observations per agent; "
                         "older ones are replaced by 'Old environment output: (K lines "
                         "omitted)'. The window spans ALL rounds (SWE-agent has no round "
                         "concept), and actions/thoughts are never elided -- only tool output. "
                         "Peer messages are exempt (they are pushed as message_type 'user', "
                         "which this processor never elides), so N now only affects the "
                         "agent's own file views. Use N >= --steps-per-round to keep a full "
                         "round of them.")
    ap.add_argument("--submit-gate", action="store_true",
                    help="Coordination gate (OFF by default): scoped_submit refuses until the "
                         "agent has announced (publish_interface / send_message) any public "
                         "def/class its edits delete. A pure refusal check -- the harness "
                         "never calls comm tools for the agent.")
    args = ap.parse_args()
    if args.temperature is not None and args.scaffold != "mini":
        # SWE-agent's model class treats 0.0 as "not set" and sends nothing, so accepting the
        # flag there would record a temperature that never reached the model.
        ap.error("--temperature is only supported with --scaffold mini")
    if args.interface_sharing != "announce" and args.scaffold != "mini":
        ap.error("--interface-sharing on_request is only supported with --scaffold mini")
    if args.seal_upstream and args.scaffold != "mini":
        ap.error("--seal-upstream is only supported with --scaffold mini")
    if args.interface_persistence != "persist" and args.interface_sharing == "announce":
        ap.error("--interface-persistence once requires --interface-sharing on_request")
    if args.coordination_text == "compact" and not (
        args.scaffold == "mini" and args.interface_sharing == "on_request"
        and args.interface_persistence == "once" and args.keep_expired_messages
    ):
        ap.error("--coordination-text compact requires --scaffold mini --interface-sharing on_request "
                 "--interface-persistence once --keep-expired-messages")
    message_budget = None
    if args.message_budget is not None:
        if args.scaffold != "mini" or args.message_tokenizer is None:
            ap.error("--message-budget requires --scaffold mini and --message-tokenizer")
        try:
            limit = budget_limit(args.message_budget)
            path = args.message_tokenizer.resolve()
            digest = tokenizer_digest(path)
            load_tokenizer(path, digest)
        except (OSError, ValueError, ImportError) as error:
            ap.error(f"cannot configure message budget: {error}")
        message_budget = {"tier": args.message_budget, "per_agent_tokens": limit,
                          "tokenizer": str(path), "tokenizer_sha256": digest}
    elif args.message_tokenizer is not None:
        ap.error("--message-tokenizer requires --message-budget")

    # No-ops immediately for models litellm already prices (claude-*, gpt-*, ...); only prompts
    # via UnregisteredModelError for genuinely unknown models (self-hosted / institute-proxied).
    from model_pricing import ensure_registered
    ensure_registered(args.model, price_per_million=args.price_per_million_tokens,
                      context_window=args.context_window,
                      output_price_per_million=args.output_price_per_million_tokens)

    root = Path(args.output)
    inst_dirs = ([root / i for i in args.instances] if args.instances
                 else [p for p in root.iterdir() if (p / "spec.json").exists()])
    if not inst_dirs:
        raise SystemExit(f"No <id>/spec.json under {root}/")
    for d in inst_dirs:
        image, written = generate(d, model=args.model,
                                  cost_limit=args.per_instance_cost_limit,
                                  dockerhub_username=args.dockerhub_username,
                                  api_base=args.api_base,
                                  call_limit=args.per_instance_call_limit,
                                  submit_gate=args.submit_gate,
                                  last_n_observations=args.last_n_observations,
                                  comm_mode=args.comm_mode, beliefs=args.beliefs,
                                 scaffold=args.scaffold,
                                 rounds=args.rounds, steps_per_round=args.steps_per_round,
                                 reasoning_effort=args.reasoning_effort,
                                 request_timeout=args.request_timeout,
                                 keep_expired=args.keep_expired_messages,
                                 temperature=args.temperature,
                                 interface_sharing=args.interface_sharing,
                                 interface_persistence=args.interface_persistence,
                                 seal_upstream=args.seal_upstream,
                                 coordination_text=args.coordination_text,
                                 message_budget=message_budget)
        cell = args.comm_mode + (" + beliefs" if args.beliefs else "")
        print(f"{d.name}: image={image}  harness={cell}  ->  {len(written)} solver config(s)")


if __name__ == "__main__":
    main()
