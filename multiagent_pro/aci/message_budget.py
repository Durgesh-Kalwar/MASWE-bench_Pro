"""Host-side accounting for ordinary outgoing messages in budgeted runs."""

import hashlib
from collections import Counter
from functools import lru_cache
from pathlib import Path


PRESETS = {"tight": 96, "medium": 256, "liberal": 512}


def budget_limit(value):
    if value in PRESETS:
        return PRESETS[value]
    if value.isascii() and value.isdecimal() and int(value) > 0:
        return int(value)
    raise ValueError("choose tight, medium, liberal, or a positive token count")


def tokenizer_digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@lru_cache(maxsize=1)
def load_tokenizer(path, digest):
    try:
        from tokenizers import Tokenizer
    except ImportError as error:
        raise ImportError("budgeted runs require the tokenizers Python package") from error

    if tokenizer_digest(path) != digest:
        raise ValueError(f"message budget tokenizer changed: {path}; regenerate the run configs")
    try:
        return Tokenizer.from_file(str(path))
    except Exception as error:
        raise ValueError(f"cannot load message tokenizer {path}: {error}") from error


class MessageBudget:
    def __init__(self, limit, tokenizer):
        if type(limit) is not int or limit <= 0:
            raise ValueError("the per-agent message budget must be a positive integer")
        self.limit = limit
        self.tokenizer = tokenizer
        self.spent = Counter()
        self.rejected = Counter()

    def remaining(self, agent):
        return self.limit - self.spent[agent]

    def admit(self, agent, posts):
        """Admit a step's new posts in order, returning decisions for ordinary messages."""
        accepted, decisions = [], []
        for post in posts:
            if post["type"] == "interface":
                accepted.append(post)
                continue
            cost = len(self.tokenizer.encode(post["text"], add_special_tokens=False).ids)
            fits = cost <= self.remaining(agent)
            if fits:
                self.spent[agent] += cost
                accepted.append({**post, "message_tokens": cost})
            else:
                self.rejected[agent] += 1
            decisions.append({"to": post["to"], "tokens": cost, "accepted": fits,
                              "remaining": self.remaining(agent)})
        return accepted, decisions

    def summary(self, agents):
        return {agent: {"spent": self.spent[agent], "remaining": self.remaining(agent),
                        "rejected_messages": self.rejected[agent]} for agent in agents}
