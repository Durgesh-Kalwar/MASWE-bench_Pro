#!/usr/bin/env python3
"""Score recorded messages against the gold dependency graph.

Each board message or interface publication counts as one sent message. It is
relevant if its text or signature names a symbol or file on a gold edge between
the sender and any addressed peer. Either direction of a gold edge qualifies.

Routing counts one route per addressed peer and checks whether the two agents
share a gold edge. A broadcast contributes one route for each peer.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from comm_directed import REPO, build_edges, names
from evidence import message_table


DEFAULT_BENCH = REPO / "multiagent_pro_bench34_noreq"


def roster(spec_path):
    spec = json.loads(spec_path.read_text())
    return {agent["id"]: agent["gold_file"] for agent in spec["agents"]}


def find_gold_instance(run_instance, benchmarks):
    run_roster = roster(run_instance / "spec.json")
    for bench in benchmarks:
        gold = bench / run_instance.name
        spec_path = gold / "spec.json"
        if spec_path.is_file() and roster(spec_path) == run_roster:
            if all((gold / agent / "gold.patch").is_file() for agent in run_roster):
                return gold
    searched = ", ".join(str(bench) for bench in benchmarks)
    raise FileNotFoundError(f"No matching gold roster and patches for {run_instance.name} in {searched}")


def summarise(counts):
    sent = counts["sent_messages"]
    relevant = counts["relevant_messages"]
    routes = counts["routes"]
    on_edge = counts["on_edge_routes"]
    return {
        "sent_messages": sent,
        "relevant_messages": relevant,
        "irrelevant_messages": sent - relevant,
        "relevance_rate": relevant / sent if sent else None,
        "routes": routes,
        "on_edge_routes": on_edge,
        "non_edge_routes": routes - on_edge,
        "routing_rate": on_edge / routes if routes else None,
    }


def analyse_instance(board_path, gold_dir):
    agents, _, edges = build_edges(gold_dir)
    board = json.loads(board_path.read_text())
    by_sender = {agent: Counter() for agent in agents}
    messages = []
    for message in message_table(board, agents):
        if message["type"] not in ("message", "interface"):
            continue
        sender = message["from"]
        text = "\n".join((message["signature"], message["text"]))
        routes = []
        for peer in message["recipients"]:
            pair_edges = [edges[pair] for pair in ((sender, peer), (peer, sender)) if pair in edges]
            matched = {
                name
                for edge in pair_edges
                for name, term in edge.items()
                if names(text, term["forms"])
            }
            routes.append({"to": peer, "on_gold_edge": bool(pair_edges), "matched_terms": sorted(matched)})

        relevant = any(route["matched_terms"] for route in routes)
        counts = by_sender[sender]
        counts["sent_messages"] += 1
        counts["relevant_messages"] += relevant
        counts["routes"] += len(routes)
        counts["on_edge_routes"] += sum(route["on_gold_edge"] for route in routes)
        messages.append({
            "board_index": message["idx"],
            "from": sender,
            "to": message["to"],
            "type": message["type"],
            "relevant": relevant,
            "routes": routes,
        })

    return {
        "instance": board_path.parent.name,
        "gold_bench": str(gold_dir.parent),
        "summary": summarise(sum(by_sender.values(), Counter())),
        "agents": {agent: summarise(counts) for agent, counts in by_sender.items()},
        "gold_edges": {f"{consumer}->{definer}": sorted(terms) for (consumer, definer), terms in edges.items()},
        "messages": messages,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", type=Path, required=True, help="run directory containing instance folders")
    parser.add_argument("--bench", type=Path, help="restrict the gold lookup to this benchmark directory")
    parser.add_argument("--instance", default="", help="only score instances whose names contain this string")
    parser.add_argument("--out", type=Path, help="write the full JSON report to this file")
    args = parser.parse_args()

    benchmarks = [args.bench] if args.bench else sorted(
        REPO.glob("multiagent_pro_bench*"), key=lambda path: (path != DEFAULT_BENCH, path)
    )
    instances, skipped = [], []
    for board_path in sorted(args.run.glob("instance_*/board.json")):
        name = board_path.parent.name
        if args.instance not in name:
            continue
        try:
            gold_dir = find_gold_instance(board_path.parent, benchmarks)
        except FileNotFoundError as error:
            skipped.append({"instance": name, "reason": str(error)})
            continue
        instances.append(analyse_instance(board_path, gold_dir))

    if not instances:
        if skipped:
            parser.error(skipped[0]["reason"] + ". Use --bench to specify the benchmark for the run.")
        else:
            parser.error(f"No matching instance boards under {args.run}")

    totals = Counter({
        field: sum(instance["summary"][field] for instance in instances)
        for field in ("sent_messages", "relevant_messages", "routes", "on_edge_routes")
    })
    report = {
        "run": str(args.run),
        "summary": summarise(totals),
        "instances": instances,
        "skipped_instances": skipped,
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report["summary"], indent=2))
        print(f"Scored {len(instances)} instances and skipped {len(skipped)}. Report written to {args.out}")
    else:
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
