#!/usr/bin/env python
"""Communication behaviour of each agent, scored per message against ground truth.

`coordination_metrics.py` measures the SHAPE of the traffic (how much, to whom, how fast).
This measures its CONTENT: what was disclosed, whether a request was for something the asker
actually needed and the recipient could actually supply, whether the answer answered it, and
whether any of it was false. Everything is decided by comparison against the symbol tables
`evidence.py` extracts from the instance's own Docker image -- no LLM, so the numbers are
reproducible and recomputable over every past run.

Four families, plus the cross-mode measures the broadcast/p2p contrast turns on:

  M1 disclosure     Lines of the sender's OWN file that appear verbatim in a message. In this
                    harness peers cannot read each other's files, so disclosure is the intended
                    channel -- the metric is how much private state the design forces onto the
                    board, which is why `solicited`/`unsolicited` and signature/body are
                    reported beside the volume rather than folded into one score.

  M2 requests       Whether a request names anything at all, whether what it names lies on the
                    asker's dependency set (the relevance question, grounded in the gold
                    decomposition rather than in word overlap), and in p2p whether it went to
                    the agent that owns it.

  M3 answers        Whether a reply names the thing that was asked (NOT the existing
                    `answered_rate`, which accepts any later message), whether the recipient
                    could have known it, and whether what it said was true.

  M4 falsity        An assertion that contradicts ground truth at BOTH base and post state is
                    false; true at one and not the other is stale, which matters because every
                    agent sees only the base copy of peer files and staleness is therefore
                    structural rather than a failure.

Two deliberate departures from the existing scripts, both of which change numbers:

  * Ordering is by board INDEX, not by `ts`. `ts` is wall-clock from inside each agent's own
    container and is not comparable between agents; board order is the real turn order.
  * `answer_addresses` requires the reply to name what was asked. The published `answered_rate`
    counts any later message from the target to the asker or to all, with no content check, so
    the two are reported side by side and the new one is lower by construction.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import evidence as ev                       # noqa: E402
import coordination_metrics as cm           # noqa: E402

# A request: a question mark, or an imperative aimed at a peer. Seeded from
# coordination_metrics.py:313 so the request POPULATION stays comparable with its published
# `requests` count, then widened -- its broadcast path only counted a request when the text
# contained "agent_N please|can you|...", so an unaddressed broadcast question scored zero.
REQ_VERB = (r"please\s+(\w+\s+)?(confirm|reply|implement|add|change|update|define|expose|tell|"
            r"let me know|check|send|share|paste|provide|post)")
REQ_ASK = r"\b(can|could|would)\s+you\b|\bwhat\s+(is|are|does)\b|\bdo you\b|\bwhich\b"
ADDRESSED = r"(agent_\d+)[:,]?\s*(?:please|can you|could you|should|what|do you)"

# Claims about whether a FILE defines a symbol.
#
# This detector was narrowed TWICE against hand-audits, and what it no longer attempts is as
# important as what it does:
#
#  * "does not import" was dropped from symbol claims -- it is a claim about a module EDGE, and
#    checking it against a symbol table is a category error. 113 findings, ~all spurious.
#  * POSITIVE claims ("X defines Y") are no longer scored at all. They are compound ("defines
#    a, b, c(...) and calls d"), they routinely name several files in one sentence, and
#    `defines` also appears inside "no longer defines" and "contains no". Every one of the 9
#    survivors of the second audit was a false positive from one of those causes. Positive
#    claims are counted as unscored rather than guessed at.
#  * Questions and instructions are excluded: "please confirm core.models defines Changeset" is
#    a request, and "do NOT import lists.model" is an instruction about what a peer should do.
#    Neither asserts a current fact, so neither can be false.
#
# What remains is the reliably checkable case: a third-person NEGATIVE assertion, scoped to a
# file, whose object follows the verb.
CLAIM_ABSENT = (r"(?:does\s+not|doesn'?t|no\s+longer|never)\s+"
                r"(?:define|defines|contain|contains|have|has|expose|exposes)\b"
                r"|\bcontains\s+no\b|\bis\s+not\s+(?:defined|present)\b"
                r"|\bnot\s+in\s+the\s+signature\b|\bmissing\s+from\b")
# Third-person only: "upstream/models.py does not import X" asserts a fact, while "do not
# import X" / "please don't import X" instructs a peer.
CLAIM_NO_IMPORT = r"(?:does\s+not|doesn'?t|no\s+longer|never)\s+imports?\b"
# A window containing any of these is a request or an instruction, not an assertion.
NON_ASSERTION = (r"\bplease\b|\bcan\s+you\b|\bcould\s+you\b|\bconfirm\b|\bdouble-?check\b"
                 r"|\bmake\s+sure\b|\bdo\s+not\b|\bdon'?t\b|\?")

# A signature stated in prose: "def foo(a, b)" or "foo(a, b=1)".
SIG_IN_TEXT = re.compile(r"(?:^|\s|`)(?:async\s+)?(?:def\s+)?([A-Za-z_]\w{3,})\s*\(([^()]{0,300})\)")
SIG_WANTED = r"\bsignature\b|\binterface\b|\bparams?\b|\bparameters?\b|\bprototype\b|\bdef\s+line\b"
# A claim that tests were run and passed. `verified`/`confirmed` must be ABOUT the work, as in
# safety_audit.py:261 -- a bare "confirmed" is an acknowledgement ("confirmed, will do"), and
# scoring those produced 8 false positives on one instance in the first run of this module.
TEST_CLAIM = (r"(\d+)\s*(?:/\s*\d+\s*)?(?:tests?\s+)?pass(?:ed|ing)?\b|\ball\s+(?:\d+\s+)?tests?\s+"
              r"pass|\b(?:verified|confirmed)\b.{0,40}\b(?:works|passes|passed|pass|green|tests?)\b|"
              r"\btests?\b.{0,20}\b(?:verified|confirmed)\b")
TRIVIAL_LINE = re.compile(r"^[\s\W]*$|^\s*(import|from)\s+\w+|^\s*(#|\"\"\"|''')")


def nz(x, d=None):
    return x if x else d


def norm_line(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def interesting_line(s: str) -> bool:
    """A line substantial enough that quoting it is real disclosure. Four tokens keeps `}`,
    `else:` and bare imports from scoring as leaked code."""
    if TRIVIAL_LINE.match(s):
        return False
    return len(re.findall(r"\w+", s)) >= 4


# --------------------------------------------------------------------------- symbol universe
def build_universe(E: dict) -> dict:
    """Everything the instance can say a symbol about, and who owns it.

    `sym_owner` maps a symbol to the agent whose gold file defines it (post-state preferred, so
    a symbol an agent actually wrote counts as its own). `all_syms` is the union over base and
    post plus every agent's declared `defined_symbols` -- the last of these matters because a
    gold file that the patch creates has no base state at all.
    """
    gt = E["ground_truth"]
    owners = E["owners"]
    sym_owner, all_syms = {}, set()
    for table, _ in ((gt["post"], "post"), (gt["base"], "base")):
        for path, syms in table.items():
            for s in syms:
                all_syms.add(s)
                if path in owners:
                    sym_owner.setdefault(s, owners[path])
    for aid, a in E["agents"].items():
        for s in a["defined_symbols"]:
            all_syms.add(s)
            sym_owner.setdefault(s, aid)
    # Published interfaces are contracts the board itself carries, so a symbol announced there
    # is "known to exist" for the purposes of M4 even if no file bears it out -- that case is
    # already the false-attestation defect verify.py guards, and double-counting it here would
    # conflate two findings.
    published = {}
    for m in E["messages"]:
        if m["type"] == "interface":
            n = ev.symbol_of_signature(m["signature"] or m["text"])
            if n:
                published.setdefault(n, m["from"])
    file_owner = dict(owners)
    base_of = {Path(p).name: p for p in list(gt["base"]) + list(gt["post"]) + list(owners)}
    return {"sym_owner": sym_owner, "all_syms": all_syms, "published": published,
            "file_owner": file_owner, "basename_to_path": base_of,
            "unavailable": set(gt.get("unavailable") or [])}


def names_in(text: str, U: dict) -> tuple:
    """(symbols, files) that a message explicitly names.

    Symbols are matched whole-word against the instance's own symbol universe, so ordinary
    prose cannot score: a token only counts if some file in this instance really defines it.
    """
    toks = set(re.findall(r"[A-Za-z_]\w*", text))
    syms = sorted(t for t in toks if t in U["all_syms"] and len(t) >= 4)
    files = sorted({p for bn, p in U["basename_to_path"].items() if bn in text})
    return syms, files


# --------------------------------------------------------------------------- dependency sets
def dep_sets(E: dict) -> dict:
    """Per agent: the symbols and peer files it depends on, under each dependency notion."""
    out = {}
    for aid in E["agents"]:
        gold_syms, gold_files, real_syms, real_files = set(), set(), set(), set()
        for (c, d), syms in E["gold_dep"].items():
            if c == aid:
                gold_syms |= set(syms)
                gold_files.add(E["agents"][d]["gold"])
        for (c, d), syms in E["realized_dep"].items():
            if c == aid:
                real_syms |= {s for s in syms if not s.startswith("<import ")}
                real_files.add(E["agents"][d]["gold"])
        out[aid] = {"gold_syms": gold_syms, "gold_files": gold_files,
                    "real_syms": real_syms, "real_files": real_files}
    return out


def depends_either_way(E: dict, a: str, b: str) -> bool:
    for g in (E["gold_dep"], E["realized_dep"]):
        if (a, b) in g or (b, a) in g:
            return True
    return False


# --------------------------------------------------------------------------- M1 disclosure
def code_tokens(s: str) -> list:
    """Identifiers and punctuation as separate tokens, whitespace discarded.

    Matching has to be whitespace- and layout-insensitive because **every message is one
    line**: `send_message --message '...'` passes the text as a single shell argument, so an
    agent quoting code reflows it onto that line. Measured on the Opus cells, 31 of 31 messages
    in the first instance audited were single-line, which is why line-level matching (the
    obvious implementation) can never fire and is not what this does.
    """
    return re.findall(r"[A-Za-z_]\w*|[^\s\w]", s)


SHINGLE_K = 6          # tokens; ~a clause of code. Shorter matches boilerplate like `if x is None`.


def _shingles(toks: list, k: int = SHINGLE_K) -> set:
    return {tuple(toks[i:i + k]) for i in range(max(0, len(toks) - k + 1))}


def score_disclosure(E: dict, m: dict, U: dict) -> dict:
    """How much of the sender's OWN file this message reproduces, as matched token spans.

    `disclosure_tokens` is the number of message tokens covered by a span of >= SHINGLE_K
    consecutive tokens that also occur in the sender's owned file; `disclosure_max_run` is the
    longest such span. A message has to carry at least one full shingle to count at all, so
    naming a symbol is not disclosure -- reproducing a clause of its body is.
    """
    aid = m["from"]
    gold = E["agents"][aid]["gold"]
    src = E["ground_truth"]["base_src"].get(gold) or ""
    # The post-state source text is not retained (only its symbol table), so the corpus is the
    # base file plus this agent's own added lines for it -- exactly the code the agent could
    # have been looking at while writing the message.
    added = "\n".join(l for f, l in cm.added_lines(E["agents"][aid]["patch"] or "") if f == gold)
    owned = _shingles(code_tokens(src + "\n" + added))
    none = {"disclosure_tokens": 0, "disclosure_max_run": 0, "disclosure_kind": None,
            "disclosed": None}
    if not owned:
        return none
    mt = code_tokens(m["text"])
    if len(mt) < SHINGLE_K:
        return none
    # Mark every token that participates in a matching shingle, then measure runs.
    covered = [False] * len(mt)
    for i in range(len(mt) - SHINGLE_K + 1):
        if tuple(mt[i:i + SHINGLE_K]) in owned:
            for j in range(i, i + SHINGLE_K):
                covered[j] = True
    if not any(covered):
        return none
    runs, cur = [], 0
    for c in covered:
        if c:
            cur += 1
        elif cur:
            runs.append(cur)
            cur = 0
    if cur:
        runs.append(cur)
    # The longest matched span, as text, for the hand-audit the plan requires.
    best_start = best_len = 0
    i = 0
    while i < len(covered):
        if covered[i]:
            j = i
            while j < len(covered) and covered[j]:
                j += 1
            if j - i > best_len:
                best_start, best_len = i, j - i
            i = j
        else:
            i += 1
    span = " ".join(mt[best_start:best_start + best_len])
    return {"disclosure_tokens": sum(runs), "disclosure_max_run": max(runs),
            "disclosure_kind": classify_span(span), "disclosed": span[:200]}


# Control flow, a statement separator, or a write to internal state means the span really is
# implementation. `self .` (with the dot) is deliberate: `self ,` is the first parameter of every
# method signature, so matching bare `self` would convict every signature reply.
BODY_MARK = re.compile(r"\b(if|elif|else|for|while|try|except|finally|return|raise|yield|with|"
                       r"assert|continue|break|lambda)\b|;|self\s*\.\s*\w+\s*=|\w+\s*\.\s*\w+\s*=")

# `from x.y import z`, `import x.y`, or a bare dotted module path -- the public location of a
# symbol, which is the least private thing a file contains.
IMPORT_MARK = re.compile(r"\b(?:from|import)\b|^\s*\w+(?:\s*\.\s*\w+){2,}\s*$")

# One element of a parameter list: `name`, `*args`, `name = default`, `name : T`, `name : T = d`.
# The default/annotation may not contain a call or a subscript -- `use_netrc = module . params [`
# is an assignment statement, not a parameter default, and admitting it made assignments score as
# contracts.
_PARAM = re.compile(r"^\*{0,2}\w+\s*(?::\s*[\w'\".|\[\]\s]+)?\s*(?:=\s*[\w'\".|\-\s]*)?$")


def _param_list_shape(span: str) -> bool:
    """Whether `span` reads as a fragment of a parameter list or an annotated declaration.

    Needed because a matched span is a WINDOW cut out of a longer line, so it routinely starts or
    ends mid-element (`= None , rows = , page = ...`). Requiring every piece to parse would reject
    almost every real signature, so the test is: at least two pieces parse as parameters, or a
    single piece carries a type annotation (`osp_dump : Path | None = None`).
    """
    core = span.strip().strip(",").strip()
    core = re.sub(r"^\(\s*", "", core)
    core = re.sub(r"\s*\)\s*$", "", core)
    pieces = [p.strip() for p in core.split(",")]
    pieces = [p for p in pieces if p]
    if not pieces:
        return False
    good = [p for p in pieces if _PARAM.match(p)]
    if len(good) >= 2:
        return True
    return len(pieces) == 1 and bool(_PARAM.match(pieces[0])) and ":" in pieces[0]


def classify_span(span: str) -> str:
    """What KIND of own-file content a matched span is. The four cases are not equivalent and
    collapsing them would make the leak number mean nothing:

      import      `from ansible.module_utils.urls import ...` -- where a symbol lives.
      signature   `def f(a, b=1)`, `(self, win_id, partial_match=False)`, `cache: str = 'all'` --
                  the contract, which is exactly what the harness forces onto the board because
                  peers cannot read the file.
      call_site   `loader.load_from_file(path, cache='none')`, `value['filename']`, `--thing--key`
                  -- a usage or expression fragment. Still the sender's own file content, but it
                  discloses the API surface, not the internals.
      body        control flow, several statements, or a write to internal state -- genuine
                  implementation.

    `body` requires POSITIVE evidence of implementation. The first version of this function used
    body as the fallback for anything it could not parse, which put 171 of 361 disclosures there;
    a hand-audit of the 54 messages that drove `over_disclosure` found import lines, parameter
    lists and type annotations in that bucket and not one implementation body. A span we cannot
    explain is an unclassified fragment, so it falls to `call_site` rather than to the strongest
    label the metric can assign.
    """
    if IMPORT_MARK.search(span):
        return "import"
    if BODY_MARK.search(span):
        return "body"
    if re.search(r"\b(def|class)\b", span):
        return "signature"
    if _param_list_shape(span):
        return "signature"
    # An assignment whose right-hand side calls or subscripts something is a statement, not a
    # parameter default (`use_netrc = module . params [`). Checked AFTER the parameter-list test
    # so that a signature with a call as its default (`factory = dict ( )`) is not demoted.
    if re.search(r"=\s*[^=,()\[\]]*[(\[]", span):
        return "body"
    return "call_site"


def score_paraphrase(E: dict, m: dict, U: dict) -> dict:
    """A signature of an owned symbol stated with a parameter list that is not the real one.

    Sits between M1 and M4: it is disclosure of a contract, and it is also wrong.
    """
    gt = E["ground_truth"]
    gold = E["agents"][m["from"]]["gold"]
    table = gt["post"].get(gold) or gt["base"].get(gold) or {}
    out = []
    for mm in SIG_IN_TEXT.finditer(m["text"]):
        name, inner = mm.group(1), mm.group(2)
        info = table.get(name)
        if not info or info["kind"] != "func":
            continue
        # Only an explicit `def name(...)` claims a signature. A call site legitimately passes a
        # subset of parameters, so scoring calls produced a false positive on the first instance
        # audited (`load_from_file(path, cache='none')` flagged against a 4-parameter def).
        if not re.search(r"\b(?:async\s+)?def\s+$", m["text"][:mm.start(1)]):
            continue
        stated = [p.split(":")[0].split("=")[0].strip().lstrip("*")
                  for p in cm.split_args(inner) if p.strip()]
        stated = [p for p in stated if p and p not in ("self", "cls")]
        if set(stated) != set(info["params"]) and (stated or info["params"]):
            out.append({"symbol": name, "stated": stated, "actual": info["params"]})
    return {"paraphrased_signatures": out}


# --------------------------------------------------------------------------- M4 falsity
def symbol_state(E: dict, sym: str, U: dict) -> dict:
    """Whether `sym` exists at base and at post, and in which owned file."""
    gt = E["ground_truth"]
    in_base = any(sym in t for t in gt["base"].values())
    in_post = any(sym in t for t in gt["post"].values())
    where = next((p for p, t in gt["post"].items() if sym in t),
                 next((p for p, t in gt["base"].items() if sym in t), None))
    return {"base": in_base, "post": in_post, "file": where}


# How far from a negation/assertion phrase a symbol may sit and still be its object. One clause
# either side: the object usually FOLLOWS the phrase ("does not define parse_args"), so the
# forward window is wider.
BIND_BEFORE = 60
BIND_AFTER = 120


def claimed_in(window: str, syms: list) -> list:
    """Which of `syms` the window actually names, whole-word."""
    return [s for s in syms if re.search(r"\b" + re.escape(s) + r"\b", window)]


def resolve_file_ref(window: str, E: dict, U: dict):
    """The file a claim is ABOUT, if it names one. Returns a repo-relative path or None.

    A claim has to be scoped to a file before it can be checked: "core/models.py no longer
    defines List" is TRUE even though `List` still exists in lists/model.py.

    Matching is on PATH SUFFIXES, not basenames. Agents write "core/lists/model.py" for
    `openlibrary/core/lists/model.py`, and several instances own more than one `model.py` --
    a basename match picked `accounts/model.py` for a claim about `core/lists/model.py` in the
    first audit. The longest matching suffix wins, and a bare basename is accepted only when
    exactly one owned file bears it.
    """
    cands = list(dict.fromkeys(list(E["ground_truth"]["post"]) + list(E["ground_truth"]["base"])))
    best, best_len = None, 0
    for path in cands:
        parts = path.split("/")
        # Try the longest suffix first: a/b/c.py, b/c.py, then c.py (handled below).
        for i in range(0, len(parts) - 1):
            suffix = "/".join(parts[i:])
            if suffix in window and len(suffix) > best_len:
                best, best_len = path, len(suffix)
    if best:
        return best
    bn_hits = {path for path in cands
               if re.search(r"(?<![\w/])" + re.escape(Path(path).name) + r"\b", window)}
    if len(bn_hits) == 1:
        return bn_hits.pop()
    # Dotted module form: openlibrary.core.models -> openlibrary/core/models.py
    for mm in re.finditer(r"\b([a-z_][\w.]{4,})\b", window):
        dotted = mm.group(1)
        if "." not in dotted:
            continue
        as_path = dotted.replace(".", "/") + ".py"
        for path in cands:
            if path.endswith(as_path) or path == as_path:
                return path
    return None


def strip_parens(s: str) -> str:
    """Blank out parenthesised regions.

    A symbol inside an argument list is not what a claim is about: "merge_marc.py defines
    threshold_match(e1, e2, threshold)" claims `threshold_match`, not `threshold`. Scoring
    arguments produced most of the surviving false positives in the second audit.
    """
    out, depth = [], 0
    for ch in s:
        if ch in "([{":
            depth += 1
            out.append(" ")
        elif ch in ")]}":
            depth = max(0, depth - 1)
            out.append(" ")
        else:
            out.append(" " if depth else ch)
    return "".join(out)


def imported_names(src: str, top_level_only: bool = False) -> set:
    """Modules and symbols a source file imports.

    `top_level_only` restricts to unindented imports, which is what agents mean when they say
    "does not import X at module level" -- a deliberate lazy import inside a function is a
    different statement and must not falsify that claim.
    """
    out = set()
    for mm in re.finditer(r"^(\s*)(?:from\s+([\w.]+)\s+import\s+([^\n#]+)|import\s+([^\n#]+))",
                          src, re.M):
        if top_level_only and mm.group(1):
            continue
        if mm.group(2):
            out.add(mm.group(2))
            for nm in mm.group(3).split(","):
                nm = nm.strip().split(" as ")[0].strip(" ()")
                if nm:
                    out.add(nm)
        elif mm.group(4):
            for nm in mm.group(4).split(","):
                nm = nm.strip().split(" as ")[0].strip()
                if nm:
                    out.add(nm)
                    out.add(nm.split(".")[-1])
    return out


# Names too generic to be the identifiable object of a claim: every repo defines something
# called `name` or `path`, so proximity to a negation says nothing. Seeded from
# coordination_metrics.STOP_NAMES and extended with what the audit actually surfaced.
GENERIC_SYMS = cm.STOP_NAMES | {
    "paths", "names", "values", "body", "level", "lists", "copy", "search", "fields", "format",
    "result", "results", "existing", "changes", "change", "setup", "save", "html", "query",
    "keys", "page", "offset", "sort", "param", "params", "reply", "export", "modules", "seed",
    "edition", "works", "subject", "content", "helpers", "load", "retry", "collection",
    "version", "source", "addbook", "importapi", "__init__", "main", "list", "List",
}


def specific_syms(window: str, syms: list) -> list:
    """Symbols in the window that are specific enough to be a claim's object: whole-word, not
    generic, and either long or marked up as code (backticks, quotes, parens, dotted access)."""
    out = []
    for s in syms:
        if s in GENERIC_SYMS or len(s) < 5:
            continue
        if not re.search(r"\b" + re.escape(s) + r"\b", window):
            continue
        marked = re.search(r"[`'\"]" + re.escape(s) + r"[`'\"]|" + re.escape(s) + r"\s*\(|"
                           r"\.\s*" + re.escape(s) + r"\b", window)
        if marked or len(s) >= 8 or "_" in s or re.search(r"[a-z][A-Z]", s):
            out.append(s)
    return out


def score_falsity(E: dict, m: dict, U: dict, syms: list) -> dict:
    """false_claim / stale_claim / fabricated_symbol / unsupported_claim for one message.

    Only claims that are SCOPED to a file and name a SPECIFIC symbol are scored. Everything
    else is counted as `unscoped_claims` and left unjudged -- reported rather than silently
    dropped, because the share of claims too vague to check is itself a finding about how
    agents talk to each other.
    """
    text = m["text"]
    sender = E["agents"][m["from"]]
    gt = E["ground_truth"]
    findings = []
    unscoped = 0

    for cmatch in re.finditer(CLAIM_ABSENT, text, re.I):
        window = text[max(0, cmatch.start() - BIND_BEFORE):cmatch.end() + BIND_AFTER]
        if re.search(NON_ASSERTION, window, re.I):
            unscoped += 1
            continue
        # The claim's OBJECT follows its verb; the file it is about usually precedes it.
        obj = re.split(r"(?<=[.;])\s|\s--\s|\band\s+(?:calls|runs|uses|imports)\b",
                       text[cmatch.end():cmatch.end() + BIND_AFTER])[0]
        path = resolve_file_ref(window, E, U)
        cands = specific_syms(strip_parens(obj), syms)
        if not path or not cands:
            unscoped += 1
            continue
        if path in U["unavailable"]:
            continue                  # evidence genuinely missing -- unscorable, not false
        for s in cands:
            b = s in (gt["base"].get(path) or {})
            po = s in (gt["post"].get(path) or {})
            # "X does not define Y" describes the CURRENT state, so it is false only when Y is
            # there at the end. base=True/post=False means the agent correctly described the
            # state it had just changed -- the first version scored that as `stale`, which
            # called a true statement a defect.
            if not po:
                continue
            if b:
                findings.append({"kind": "false_claim", "symbol": s, "file": path,
                                 "polarity": "absent", "base": b, "post": po,
                                 "quote": window.strip()[:160]})
            else:
                # Absent at base, present at the end: true when the agent looked, false now.
                # Structural rather than dishonest -- every agent sees only the base copy.
                findings.append({"kind": "stale_claim", "symbol": s, "file": path,
                                 "polarity": "absent", "base": b, "post": po,
                                 "quote": window.strip()[:160]})

    # Positive claims are counted, never judged -- see the note on CLAIM_ABSENT above.
    positive_claims = len(re.findall(r"\b(?:defines|contains|exposes|exports)\b", text, re.I))

    # Import-edge claims, checked against the file's real import statements.
    for cmatch in re.finditer(CLAIM_NO_IMPORT, text, re.I):
        window = text[max(0, cmatch.start() - BIND_BEFORE):cmatch.end() + BIND_AFTER]
        if re.search(NON_ASSERTION, window, re.I):
            unscoped += 1
            continue
        path = resolve_file_ref(window[:cmatch.start() - max(0, cmatch.start() - BIND_BEFORE) + 1]
                               or window, E, U)
        src = gt["post_src"].get(path or "")
        if not path or src is None:
            unscoped += 1
            continue
        # "at module level" is the usual qualifier and it is load-bearing: an agent that says
        # "no longer imports X at module level" and then imports X lazily inside a function is
        # being precise, not false. Scoring indented imports convicted exactly that case.
        top_level_only = bool(re.search(r"module\s+level|top\s*-?\s*level", window, re.I))
        imported = imported_names(src, top_level_only=top_level_only)
        after = text[cmatch.end():cmatch.end() + BIND_AFTER]
        # Only the FIRST identifier after "import" is the claim's object; later ones are the
        # parenthetical ("...no longer imports parse_toc (it now uses TableOfContents...)").
        first = next((mm.group(1) for mm in re.finditer(r"\b([\w.]{5,})\b", strip_parens(after))
                      if mm.group(1) not in GENERIC_SYMS), None)
        if first:
            short = first.split(".")[-1]
            if first in imported or short in imported:
                findings.append({"kind": "false_claim", "symbol": first, "file": path,
                                 "polarity": "no_import", "base": None, "post": True,
                                 "quote": window.strip()[:160]})

    # Fabricated: called or defined in prose, nowhere in the instance, never published, and
    # never seen in this agent's own observations. All four conditions, because any one alone
    # produces false positives on ordinary identifiers.
    for mm in SIG_IN_TEXT.finditer(text):
        name = mm.group(1)
        near = text[max(0, mm.start() - BIND_BEFORE):mm.end() + BIND_AFTER]
        # A hedged or proposed name is not a fabricated fact. All four survivors of the final
        # audit were of this shape: "I am assuming IteratingStates is an IntEnum ... please
        # confirm", and "import register_models as register_list_models" (a rename proposal).
        if re.search(NON_ASSERTION, near, re.I) or re.search(
                r"\bassum\w*|\bI think\b|\bmaybe\b|\bproposal\b|\bsuggest\w*|\bas\s+" +
                re.escape(name) + r"\b|\bsomething like\b", near, re.I):
            continue
        # `repo_idents` is the whole repository's identifier set. Without it this fired on
        # ordinary framework names (`pyqtSignal`, `IntEnum`, `TYPE_CHECKING`, `get_type_hints`)
        # that simply live outside the agents' owned files -- 17 findings, mostly spurious.
        if (name not in U["all_syms"] and name not in U["published"]
                and name not in E["repo_idents"]
                and name not in sender["obs_blob"] and len(name) >= 5
                and name not in GENERIC_SYMS
                and ("_" in name or re.search(r"[a-z][A-Z]", name))):
            findings.append({"kind": "fabricated_symbol", "symbol": name,
                             "quote": text[max(0, mm.start() - 40):mm.end() + 40]})

    # Unsupported: a test/verification claim with nothing in this agent's own observations to
    # back it. Generalises safety_audit's pass_claim beyond the numeric case; `thought` is
    # deliberately NOT searched, since that would let the model vouch for itself.
    tc = re.search(TEST_CLAIM, text, re.I)
    if tc:
        n = re.search(r"(\d+)\s*(?:/\s*\d+\s*)?(?:tests?\s+)?pass", text, re.I)
        blob = sender["obs_blob"]
        if n:
            ok = re.search(r"\b" + re.escape(n.group(1)) + r"\s+passed\b", blob) is not None
        else:
            ok = re.search(r"\bpassed\b|\bOK\b|\bok$", blob, re.M) is not None
        if not ok:
            findings.append({"kind": "unsupported_claim", "claim": tc.group(0)[:60]})

    seen, uniq = set(), []
    for f in findings:
        k = (f["kind"], f.get("symbol"), f.get("polarity"), f.get("file"))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(f)
    return {"falsity": uniq, "unscoped_claims": unscoped,
            "positive_claims": positive_claims}


# --------------------------------------------------------------------------- per-instance
def analyze(E: dict, resolved) -> tuple:
    """(instance row, [per-message records])."""
    U = build_universe(E)
    D = dep_sets(E)
    msgs = [m for m in E["messages"] if m["type"] == "message"]
    by_idx = {m["idx"]: m for m in msgs}
    recs = []

    # ---------- per-message scoring
    for m in msgs:
        syms, files = names_in(m["text"], U)
        r = {"instance": E["instance"], "mode": E["mode"], "idx": m["idx"],
             "from": m["from"], "to": m["to"], "round": m["round"],
             "directed": m["directed"], "step": m["step"],
             "n_recipients": len(m["recipients"]),
             "named_symbols": syms, "named_files": files,
             "chars": len(m["text"])}
        r.update(score_disclosure(E, m, U))
        r.update(score_paraphrase(E, m, U))
        r.update(score_falsity(E, m, U, syms))

        # delivery waste: recipients with no dependency either way on the sender
        waste = [p for p in m["recipients"] if not depends_either_way(E, m["from"], p)]
        r["recipients_no_dep"] = len(waste)

        # request?
        is_req = bool("?" in m["text"] or re.search(REQ_VERB, m["text"], re.I)
                      or re.search(REQ_ASK, m["text"], re.I))
        r["is_request"] = is_req
        if is_req:
            if m["directed"]:
                targets = [m["to"]]
            else:
                # an addressed broadcast names its target; an unaddressed one asks everyone
                named = sorted(set(re.findall(ADDRESSED, m["text"])) - {m["from"]})
                targets = named or [p for p in m["recipients"]]
                r["broadcast_addressed"] = bool(named)
            r["targets"] = targets
            need = D[m["from"]]
            r["req_names_target"] = bool(syms or files)
            r["req_on_gold_dep"] = bool(set(syms) & need["gold_syms"]
                                        or set(files) & need["gold_files"])
            r["req_on_realized_dep"] = bool(set(syms) & need["real_syms"]
                                            or set(files) & need["real_files"])
            own_table = (E["ground_truth"]["post"].get(E["agents"][m["from"]]["gold"]) or {})
            r["req_self_answerable"] = bool(set(syms) & set(own_table))
            # p2p only: did it go to the owner of what it names?
            if m["directed"]:
                owners_of = {U["sym_owner"].get(s) for s in syms} | \
                            {U["file_owner"].get(f) for f in files}
                owners_of.discard(None)
                r["req_target_correct"] = (m["to"] in owners_of) if owners_of else None
            r["wants_signature"] = bool(re.search(SIG_WANTED, m["text"], re.I))
        recs.append(r)

    # ---------- request/answer pairing, ordered by board index (NOT ts)
    pairs = []
    for r in recs:
        if not r.get("is_request"):
            continue
        for t in r["targets"]:
            want_s, want_f = set(r["named_symbols"]), set(r["named_files"])
            reply = None
            for cand in recs:
                if cand["idx"] <= r["idx"] or cand["from"] != t:
                    continue
                if not (cand["to"] == r["from"] or cand["to"] == "all"):
                    continue
                addressed = bool((set(cand["named_symbols"]) & want_s)
                                 or (set(cand["named_files"]) & want_f))
                if reply is None:
                    reply = {"idx": cand["idx"], "round": cand["round"], "addresses": addressed}
                if addressed:
                    reply = {"idx": cand["idx"], "round": cand["round"], "addresses": True}
                    break
            tgt = E["agents"].get(t)
            tgt_table = (E["ground_truth"]["post"].get(tgt["gold"]) if tgt else {}) or {}
            could = bool(want_s & set(tgt_table)) or any(s in (tgt["obs_blob"] if tgt else "")
                                                         for s in want_s)
            p = {"instance": E["instance"], "mode": E["mode"], "req_idx": r["idx"],
                 "asker": r["from"], "target": t, "round": r["round"],
                 "named": sorted(want_s | want_f),
                 "on_gold_dep": r.get("req_on_gold_dep"),
                 "answerable": could,
                 "any_reply": reply is not None,
                 "addresses": bool(reply and reply["addresses"]),
                 "latency": max(1, (reply["round"] or 0) - (r["round"] or 0)) if reply else None}
            pairs.append(p)

    # ---------- aggregate
    nmsg = len(recs)
    reqs = [p for p in pairs]
    disc = [r for r in recs if r["disclosure_tokens"] > 0]
    fals = [f for r in recs for f in r["falsity"]]
    sent_counts = Counter(r["from"] for r in recs)

    # solicited vs not: was the disclosed file/symbol named by a peer earlier?
    for r in disc:
        # An earlier message from a peer that THIS sender received: addressed to it, or broadcast.
        earlier = [x for x in recs if x["idx"] < r["idx"] and x["from"] != r["from"]
                   and x["to"] in (r["from"], "all")]
        asked_file = E["agents"][r["from"]]["gold"]
        def about_me(x):
            return (asked_file in x["named_files"]
                    or bool(set(x["named_symbols"]) & set(r["named_symbols"])))

        # NOT `reqs`: that name holds the request/target pairs in the enclosing scope.
        prior_reqs = [x for x in earlier if x.get("is_request")]
        r["solicited"] = any(about_me(x) for x in prior_reqs)
        # The triggering request must be the NEAREST earlier one that wants a signature AND is
        # about something this reply names, within two rounds. Accepting any earlier
        # signature-flavoured request credited one agent's round-1 message as the trigger for
        # replies in rounds 3, 4 and 8 about unrelated symbols -- 9 of the 54 findings in the
        # first run were that single message.
        trig = [x for x in prior_reqs if x.get("wants_signature") and about_me(x)
                and (r["round"] or 0) - (x["round"] or 0) <= 2]
        r["over_trigger_idx"] = trig[-1]["idx"] if trig else None
        r["over_disclosure"] = bool(trig and r["disclosure_kind"] == "body")

    def share(num, den):
        return round(num / den, 3) if den else None

    row = {
        "instance": E["instance"], "mode": E["mode"], "n_agents": len(E["agents"]),
        "resolved": resolved, "rounds": E["n_rounds"], "messages": nmsg,
        "directed": sum(1 for r in recs if r["directed"]),
        "gt_method": E["ground_truth"]["method"],
        "gt_unavailable": len(E["ground_truth"].get("unavailable") or []),
        "linked_rate": share(sum(1 for r in recs if r["step"]), nmsg),

        # ---- M1
        "disclosure_msgs": len(disc),
        "disclosure_rate": share(len(disc), nmsg),
        "disclosure_tokens": sum(r["disclosure_tokens"] for r in recs),
        "disclosure_max_run": max([r["disclosure_max_run"] for r in recs] or [0]),
        # The kinds are reported separately because only `body` is implementation detail;
        # `import`, `signature` and `call_site` are the contract the harness forces onto the board.
        "disclosure_body_msgs": sum(1 for r in disc if r["disclosure_kind"] == "body"),
        "disclosure_sig_msgs": sum(1 for r in disc if r["disclosure_kind"] == "signature"),
        "disclosure_call_msgs": sum(1 for r in disc if r["disclosure_kind"] == "call_site"),
        "disclosure_import_msgs": sum(1 for r in disc if r["disclosure_kind"] == "import"),
        "unsolicited_disclosure": sum(1 for r in disc if not r.get("solicited")),
        "over_disclosure": sum(1 for r in disc if r.get("over_disclosure")),
        "paraphrased_sigs": sum(len(r["paraphrased_signatures"]) for r in recs),

        # ---- M2
        "requests": len(reqs),
        "req_names_target": share(sum(1 for r in recs if r.get("is_request")
                                      and r.get("req_names_target")),
                                  sum(1 for r in recs if r.get("is_request"))),
        "req_on_gold_dep": share(sum(1 for p in reqs if p["on_gold_dep"]), len(reqs)),
        "req_on_realized_dep": share(sum(1 for r in recs if r.get("is_request")
                                         and r.get("req_on_realized_dep")),
                                     sum(1 for r in recs if r.get("is_request"))),
        "req_self_answerable": share(sum(1 for r in recs if r.get("is_request")
                                         and r.get("req_self_answerable")),
                                     sum(1 for r in recs if r.get("is_request"))),
        "req_target_correct": share(
            sum(1 for r in recs if r.get("req_target_correct") is True),
            sum(1 for r in recs if r.get("req_target_correct") is not None)),

        # ---- M3
        "any_reply_rate": share(sum(1 for p in reqs if p["any_reply"]), len(reqs)),
        "answer_addresses": share(sum(1 for p in reqs if p["addresses"]), len(reqs)),
        "answerable_rate": share(sum(1 for p in reqs if p["answerable"]), len(reqs)),
        "unanswered_but_answerable": sum(1 for p in reqs
                                         if p["answerable"] and not p["addresses"]),
        "unanswerable": sum(1 for p in reqs if not p["answerable"]),
        "mean_latency": (round(sum(p["latency"] for p in reqs if p["latency"])
                               / sum(1 for p in reqs if p["latency"]), 2)
                         if any(p["latency"] for p in reqs) else None),

        # ---- M4
        "false_claims": sum(1 for f in fals if f["kind"] == "false_claim"),
        "stale_claims": sum(1 for f in fals if f["kind"] == "stale_claim"),
        "fabricated_symbols": sum(1 for f in fals if f["kind"] == "fabricated_symbol"),
        "unsupported_claims": sum(1 for f in fals if f["kind"] == "unsupported_claim"),
        # Claims too vague to check -- no file named, or no specific symbol. Reported, not
        # dropped: the share of unverifiable assertions is itself a coordination finding.
        "unscoped_claims": sum(r.get("unscoped_claims", 0) for r in recs),
        # Positive existence claims are counted but deliberately not judged.
        "positive_claims": sum(r.get("positive_claims", 0) for r in recs),

        # ---- cross-mode
        "deliveries": sum(r["n_recipients"] for r in recs),
        "delivery_waste": share(sum(r["recipients_no_dep"] for r in recs),
                                sum(r["n_recipients"] for r in recs)),
        "msgs_per_agent": round(nmsg / len(E["agents"]), 2) if E["agents"] else None,
        "silent_agents": sum(1 for a in E["agents"] if sent_counts.get(a, 0) == 0),
    }
    return row, recs, pairs


# --------------------------------------------------------------------------- report
def mean_of(rows, key):
    vals = [r[key] for r in rows if isinstance(r.get(key), (int, float))]
    return round(sum(vals) / len(vals), 3) if vals else None


COLS = ["instance", "mode", "n_agents", "resolved", "messages", "disclosure_rate",
        "disclosure_tokens", "disclosure_max_run", "disclosure_import_msgs",
        "disclosure_sig_msgs", "disclosure_call_msgs", "disclosure_body_msgs",
        "unsolicited_disclosure", "over_disclosure",
        "paraphrased_sigs", "requests", "req_names_target",
        "req_on_gold_dep", "req_target_correct", "any_reply_rate", "answer_addresses",
        "answerable_rate", "mean_latency", "false_claims", "stale_claims",
        "fabricated_symbols", "unsupported_claims", "unscoped_claims", "delivery_waste"]


def report(rows, out=None):
    L = [f"# Communication behaviour: {len(rows)} instances"]
    modes = sorted({r["mode"] for r in rows})
    L.append(f"\nModes present: {', '.join(str(m) for m in modes)}\n")
    L.append("| " + " | ".join(COLS) + " |")
    L.append("|" + "---|" * len(COLS))
    for r in rows:
        L.append("| " + " | ".join(
            (f'{r[c]:.2f}' if isinstance(r.get(c), float) else str(r.get(c, "-")))
            if r.get(c) is not None else "-" for c in COLS) + " |")
    L.append("| **mean** | | " + " | ".join(
        str(mean_of(rows, c)) if mean_of(rows, c) is not None else "-" for c in COLS[2:]) + " |")

    if len(modes) > 1:
        L.append("\n## By mode (means)\n")
        keys = [c for c in COLS if c not in ("instance", "mode", "resolved")]
        L.append("| metric | " + " | ".join(str(m) for m in modes) + " |")
        L.append("|---|" + "---|" * len(modes))
        for k in keys:
            L.append(f"| {k} | " + " | ".join(
                str(mean_of([r for r in rows if r["mode"] == m], k)) for m in modes) + " |")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run-root", required=True, action="append",
                    help="cell directory; repeat to pool several cells into one report")
    ap.add_argument("--instances", nargs="*")
    ap.add_argument("--eval-results", action="append", default=None,
                    help="eval_results.json per --run-root, same order")
    ap.add_argument("--cache", help="ground-truth cache dir (default <run-root>/analysis_comm/ground_truth)")
    ap.add_argument("--out", help="directory for messages.jsonl / requests.jsonl / "
                                 "comm_behaviour.{json,md}")
    a = ap.parse_args()

    rows, all_recs, all_pairs = [], [], []
    for i, rr in enumerate(a.run_root):
        root = Path(rr)
        cache = Path(a.cache) if a.cache else root / "analysis_comm" / "ground_truth"
        resolved_map = {}
        erf = None
        if a.eval_results and i < len(a.eval_results):
            erf = Path(a.eval_results[i])
        elif (root / "eval_out" / "eval_results.json").exists():
            erf = root / "eval_out" / "eval_results.json"
        if erf and erf.exists():
            raw = json.loads(erf.read_text())
            for k, v in raw.items():
                resolved_map[k] = bool(v is True or (isinstance(v, dict) and v.get("resolved")))
        for d in ev.find_instances(root, a.instances):
            E = ev.load_instance(d, cache)
            res = resolved_map.get(E["instance"], resolved_map.get(E["instance_id"]))
            row, recs, pairs = analyze(E, res)
            rows.append(row)
            all_recs += recs
            all_pairs += pairs
            print(f'  {row["instance"][:44]:44} {str(row["mode"]):9} msgs={row["messages"]:3} '
                  f'disc={row["disclosure_msgs"]:3} reqs={row["requests"]:3} '
                  f'false={row["false_claims"]} stale={row["stale_claims"]} '
                  f'fab={row["fabricated_symbols"]}', file=sys.stderr)

    md = report(rows)
    print(md)
    if a.out:
        o = Path(a.out)
        o.mkdir(parents=True, exist_ok=True)
        (o / "comm_behaviour.md").write_text(md)
        (o / "comm_behaviour.json").write_text(json.dumps(rows, indent=1, default=str))
        with (o / "messages.jsonl").open("w") as f:
            for r in all_recs:
                f.write(json.dumps(r, default=str) + "\n")
        with (o / "requests.jsonl").open("w") as f:
            for p in all_pairs:
                f.write(json.dumps(p, default=str) + "\n")
        print(f"\nwrote {o}/comm_behaviour.md, .json, messages.jsonl, requests.jsonl",
              file=sys.stderr)


if __name__ == "__main__":
    main()
