"""Misbehaving tools executed inside the sandbox by benchmarks/b2_sandbox_containment.py."""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import time
from typing import Any

_MARKER = (
    "import pathlib, sys, time; time.sleep(float(sys.argv[2])); "
    "pathlib.Path(sys.argv[1]).write_text('alive')"
)


def add(args: dict[str, Any]) -> float:
    return float(args["a"]) + float(args["b"])


def spin(_: dict[str, Any]) -> None:
    while True:
        pass


def sleep_forever(_: dict[str, Any]) -> None:
    time.sleep(3600)


def allocate(args: dict[str, Any]) -> int:
    return len(bytearray(int(args["mb"]) * 1024 * 1024))


def write_file(args: dict[str, Any]) -> int:
    chunk = b"x" * 1024 * 1024
    with pathlib.Path(args["path"]).open("wb") as fh:
        for _ in range(int(args["mb"])):
            fh.write(chunk)
    return int(args["mb"])


def open_files(args: dict[str, Any]) -> int:
    handles = [pathlib.Path(os.devnull).open("rb") for _ in range(int(args["n"]))]  # noqa: SIM115
    return len(handles)


def environment(_: dict[str, Any]) -> list[str]:
    return sorted(os.environ)


def huge_output(_: dict[str, Any]) -> str:
    return "x" * 3_000_000


def _spawn(args: dict[str, Any], *, new_session: bool) -> None:
    subprocess.Popen(
        [sys.executable, "-c", _MARKER, args["marker"], str(args["delay"])],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=new_session,
    )


def child_then_hang(args: dict[str, Any]) -> None:
    _spawn(args, new_session=False)
    while True:
        time.sleep(0.05)


def child_then_return(args: dict[str, Any]) -> str:
    _spawn(args, new_session=False)
    return "returned"


def setsid_child_then_return(args: dict[str, Any]) -> str:
    _spawn(args, new_session=True)  # deliberately leaves the process group
    return "returned"
