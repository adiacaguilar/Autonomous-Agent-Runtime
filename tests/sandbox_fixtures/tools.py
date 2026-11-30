"""Functions executed inside the sandbox by the tests."""

from __future__ import annotations

import os
import sys
import time
from typing import Any


def add(args: dict[str, Any]) -> float:
    return float(args["a"]) + float(args["b"])


def spin(_: dict[str, Any]) -> None:
    while True:
        pass


def sleep_forever(_: dict[str, Any]) -> None:
    time.sleep(60)


def allocate(args: dict[str, Any]) -> int:
    block = bytearray(int(args["mb"]) * 1024 * 1024)
    return len(block)


def environment(_: dict[str, Any]) -> list[str]:
    return sorted(os.environ)


def fail(_: dict[str, Any]) -> None:
    raise ValueError("tool failed on purpose")


def huge(_: dict[str, Any]) -> str:
    return "x" * 3_000_000


def unserialisable(_: dict[str, Any]) -> object:
    return {1, 2, 3}


def hard_exit(_: dict[str, Any]) -> None:
    os._exit(7)


def calls_exit(_: dict[str, Any]) -> None:
    sys.exit(3)
