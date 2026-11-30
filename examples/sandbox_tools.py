"""Tool implementations executed inside the sandbox by examples/sandboxed_agent.py."""

from typing import Any


def word_stats(args: dict[str, Any]) -> dict[str, int]:
    words = str(args["text"]).split()
    return {"words": len(words), "unique": len({w.lower() for w in words})}


def runaway(_: dict[str, Any]) -> None:
    while True:  # a buggy or hostile tool that never returns
        pass
