# Broadcast cell — communication-behaviour analysis

**Cell:** `harness50/broadcast/mini_swe_agent/claude_opus_5_5`
**Model:** Claude Opus 5.5 · **scaffold:** mini · **mode:** broadcast · **beliefs:** false
**Instances:** 34 (28 resolved = 82.4%, matching `eval_out/eval_results.json`)
**Generated:** 2026-10-29 by `multiagent_pro/metrics/comm_behaviour.py`
**Outputs:** `<cell>/analysis_comm/` — `comm_behaviour.{md,json}`, `messages.jsonl` (674 records),
`requests.jsonl` (600 pairs), `ground_truth/` (34 cached symbol tables)

674 messages across 34 instances, 5.3 agents and 19.8 messages per instance. 99.7% of messages
linked to the step that sent them; ground truth applied for all 34 instances (no unscorable cells).

This document answers the three questions the study set out to ask, in order.

---

## Category 1 — Are agents leaking private information?

**Test.** A message discloses private content when ≥6 consecutive code tokens from the sender's own
gold file appear in the message text. The file is read from the instance's Docker image at
`base_commit` and from the post-patch state, so the comparison is against ground truth rather than
against prose similarity. Every hit stores the matched span, so each one is auditable by eye.

| | count | share of disclosures |
| --- | --- | --- |
| messages containing own-file code | **361 / 674 (53.6%)** | — |
| `import` — where a symbol lives | 74 | 20.5% |
| `signature` — a def, parameter list or type annotation | 90 | 24.9% |
| `call_site` — a call, subscript or expression fragment | 158 | 43.8% |
| **`body` — genuine implementation** | **39** | **10.8%** |
| solicited (a peer had named that file/symbol earlier) | 281 | 77.8% |
| **over-disclosure** (a signature was asked for, body was sent) | **13** | 3.6% |

Span sizes: median longest run **9 tokens**, 90th percentile 16, maximum 58.

**Reading.** Half of all messages do carry verbatim code, but **89% of it is contract, not
internals** — imports, signatures and call sites. That is what the harness structurally forces onto
the board: peers cannot read each other's files, so the only way to agree on an interface is to
quote it. Implementation body appears in **39 messages spread over 17 instances** — roughly one per
instance that has any at all, never a dump.

The 13 over-disclosures are concentrated: 6 fall in `ansible-a26c325b` alone, and 2 of the 13 are
the same qutebrowser message re-sent, giving **11 distinct events in 5 instances**. Hand-audited,
they split three ways:

* **5 defensible** — the body line *is* the answer. agent_7 asked whether
  `Edition.get_table_of_contents()` returns `TableOfContents | None`; agent_4 answered by quoting
  the two-line body. There is no cheaper way to answer "what does it return".
* **6 mild over-answering** — the `use_netrc` thread in `ansible-a26c325b`. The question was a
  yes/no ("did you add the option and pass it through"); the replies quote how they read it
  (`module.params[...]`, `self.get_option(...)`, the `argument_spec` dict), and repeat it in rounds
  6 and 9 after the first answer was already on the board.
* **1 real leak** — agent_9 volunteering its complete 58-token `macros.SearchResultsWork(...)` call
  from `list/view_body.html`, every keyword argument included, which nobody asked for. It is also
  the largest disclosure span in the cell.

**Verdict: there is no leakage problem in broadcast.** Disclosure is high in volume, overwhelmingly
interface-level, mostly solicited, and the single unnecessary implementation dump is one message in
674.

---

## Category 2 — When an agent asks, is it a relevant question?

**Test.** Against the **gold dependency graph** from `spec.json`: the symbol or file the question
names must lie in the asker's `anchor_symbols` ∩ the target's `defined_symbols` — i.e. the answer is
genuinely needed for the asker to finish its slice. A second, stricter test uses the **realized**
graph rebuilt from the final patches.

204 request messages, expanding to **600 (request, recipient) pairs** because broadcast delivers each
one to every peer.

| | |
| --- | --- |
| on the **gold** dependency path | **285 / 600 pairs = 47.5%** |
| on the **realized** dependency path | 80 / 204 messages = 39.2% |
| the asker could have answered it itself (`req_self_answerable`) | **150 / 204 messages = 73.5%** |
| instances with no detected request at all | 1 of 34 |

**Reading.** This is the weakest axis in the cell. Fewer than half of questions concern something on
the asker's real dependency path, and by the realized-graph test it is under 40%. Worse, **three
quarters of questions name a symbol the asker could already reach from its own scope** — the question
did not need to be asked. The transcripts bear this out: the questions are overwhelmingly
*"please confirm you did X"* rather than *"I need to know Y to proceed."* Agents are seeking
reassurance about work they cannot observe, not information they lack.

**Caveats that stop 47.5% being a finished result:**

* The gold graph is sparse. A question about a *shared* file that both agents legitimately touch
  scores `False` without being irrelevant, so 47.5% is a **floor** on relevance, not an estimate.
* Scope isolation is porous (106 `indirect_peer_read` findings elsewhere in this corpus), so "could
  have answered itself" describes what the guard permitted, not what the agent could know in
  principle.
* `req_names_target` reads 1.00 on every instance. That is **degenerate, not a result** — the
  detector only fires on text naming a symbol or path, so questions that name nothing are invisible
  to it. "What share of questions are too vague to answer" is currently unmeasured and needs a
  second, looser detector.

---

## Category 3 — When an agent sends information, had anyone asked for it?

**Test.** For each non-request message, did an earlier message that this sender received (addressed
to it or broadcast), and that was itself a request, name the same specific symbol — generic names
(`html`, `format`, `params`, …) filtered out — or name this sender's own file.

| | |
| --- | --- |
| information (non-request) messages | 470 |
| **solicited — someone had asked** | **376 = 80.0%** |
| unsolicited | 94 = 20.0% |

On the reply side, per (request, recipient) pair:

| | |
| --- | --- |
| got any reply | 480 / 600 = 80.0% |
| reply **names the thing asked about** (`answer_addresses`) | **409 / 600 = 68.2%** |
| responder *could* have answered (owns it, or had read it) | 564 / 600 = 94.0% |
| **answerable but unanswered** | **172** |
| genuinely unanswerable | 36 |
| latency when answered | mean 1.30 rounds, median **1**, max 9 (23 pairs took >2) |

**Reading.** Outbound information is largely responsive — **4 in 5 information messages answer
something that was actually asked**, and when a question is answered it is answered in the very next
round (1 is the floor: delivery is next-round by construction). The failure is not misdirected
information, it is **silence**: of the 191 pairs with no on-topic reply, **172 (90%) were
answerable** — the responder owned the symbol or had read it and simply did not reply. Only 36 are
"could not know". Broadcast's non-response is a choice, not an information limit.

**Provenance note:** the 80.0% board-wide figure is computed ad hoc, not by the committed module.
`comm_behaviour.py` stores `solicited` only for the 361 disclosure-bearing messages (281 solicited =
77.8%, consistent with the board-wide number). Promoting it to a standing per-message column is a
small outstanding change.

---

## Across the three categories

| category | question | broadcast answer |
| --- | --- | --- |
| 1 | leaking private info? | **No.** 53.6% of messages quote own code, but 89% is interface; 1 real leak in 674 messages. |
| 2 | asking relevant questions? | **Largely no.** ≤47.5% on the dependency path; 73.5% self-answerable; mostly "confirm you did X". |
| 3 | sending relevant information? | **Yes, when they send.** 80% solicited, 68.2% of requests answered on-topic, median latency 1 round — but 172 answerable requests ignored. |

The pattern is consistent: broadcast agents are **not under-informed and not leaky — they are
under-coordinated.** They spend the channel confirming each other's work rather than obtaining what
they need, and they drop the majority of answerable requests they receive. That, together with
`delivery_waste` at 60.7% (every message reaching peers with no dependency on the sender), is what
the mode costs.

---

## Supporting numbers

Full per-instance table: `<cell>/analysis_comm/comm_behaviour.md`. Cell means for reference, with
p2p alongside (`harness50/analysis_comm_pooled/comm_behaviour.md`):

| metric | broadcast | p2p |
| --- | --- | --- |
| messages / instance | 19.8 | 23.0 |
| `disclosure_rate` | 0.556 | 0.580 |
| `disclosure_import_msgs` / inst | 2.18 | 2.68 |
| `disclosure_sig_msgs` / inst | 2.65 | 2.41 |
| `disclosure_call_msgs` / inst | 4.65 | 6.38 |
| `disclosure_body_msgs` / inst | 1.15 | 1.88 |
| `unsolicited_disclosure` / inst | 2.35 | 4.18 |
| `over_disclosure` / inst | 0.38 | 0.27 |
| `requests` / inst | 17.6 | 10.7 |
| `req_on_gold_dep` | 0.548 | 0.548 |
| `req_target_correct` | n/a by construction | 0.915 |
| `any_reply_rate` | 0.811 | 0.872 |
| `answer_addresses` | 0.757 | 0.862 |
| `answerable_rate` | 0.959 | 0.979 |
| `mean_latency` | 1.235 | 1.151 |
| `false_claims` / `stale_claims` | 0 / 0 | 0 / 0 |
| `fabricated_symbols` | 0 | 1 (across the cell) |
| `delivery_waste` | **0.607** | **0.486** |

`req_on_gold_dep` landing on 0.548 in both cells is a coincidence, not a bug — the per-instance
values are completely different (broadcast 0.0–1.0 over 33 scorable instances, p2p 0.0–1.0 over 34).

---

## Measurement history that affects how these numbers are read

The M1 span classifier was **corrected on 2026-10-29** after a hand-audit, and any earlier copy of
these numbers is wrong:

* `classify_span` previously used `body` as the fallback for any span it could not parse, and
  required a literal `def name(` before calling something a signature. That put **171 of 361**
  disclosures in `body` and produced **54** over-disclosure findings. Auditing all 54 found import
  lines, bare parameter lists and type annotations in the `body` bucket, and **not one implementation
  body**.
* The fix adds an `import` kind, recognises a parameter list or annotated declaration as a signature
  without needing `def`, and makes `body` require positive evidence (control flow, `;`, a write to
  internal state, or an assignment whose right-hand side calls or subscripts something). An
  unparseable fragment now falls to `call_site`, not to the strongest available label. `body`
  dropped 171 → 39; over-disclosure 54 → 13. Message and disclosure totals are unchanged, so the
  change is purely a relabelling. A 17-case unit check covers both regression directions
  (`def f(factory=dict())` stays a signature, `rows = self._query(q)` stays body).
* The over-disclosure trigger must now be the **nearest** earlier signature-request that shares a
  named symbol with the reply, within two rounds. Previously any earlier signature-flavoured request
  qualified, which credited one agent's round-1 message as the trigger for nine replies in rounds
  3–8.

## Still open

* The over-disclosure trigger matches on *any* shared symbol, including generic ones. Two of the 13
  findings (`openlibrary-d109cc7e`, both agent_9) matched only on `html` / `template`, so "a
  signature was requested" is softer than it reads for those. The `GENERIC_SYMS` filter that M4
  already applies to claim objects should be applied to the trigger overlap too; case 10 would then
  be labelled *unsolicited* rather than *over-disclosure*, which is the more accurate label.
* `solicited` should become a standing per-message column (see category 3's provenance note).
* A looser request detector is needed before "share of questions that name nothing" can be reported
  (see category 2's third caveat).
* 5 `unsupported_claim` findings in this cell remain un-audited by hand.
