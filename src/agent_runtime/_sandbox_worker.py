"""Child-process entry point for sandboxed tools. Not a public API.

Protocol: one JSON object on stdin -> one JSON object on stdout.
Limits are applied (soft = hard, so the tool cannot raise them) *before* the tool module is
imported, so module import code is constrained too.
"""

from __future__ import annotations

import importlib
import json
import sys
from typing import Any


def _apply_limits(limits: dict[str, int | None]) -> list[str]:
    import resource  # noqa: PLC0415 - POSIX only; imported in the child

    names = {
        "cpu_seconds": resource.RLIMIT_CPU,
        "memory_bytes": resource.RLIMIT_AS,
        "open_files": resource.RLIMIT_NOFILE,
        "file_size_bytes": resource.RLIMIT_FSIZE,
    }
    applied = []
    for key, rlimit in names.items():
        value = limits.get(key)
        if value is None:
            continue
        try:
            resource.setrlimit(rlimit, (value, value))
            applied.append(key)
        except (ValueError, OSError):
            pass  # unsupported on this platform (e.g. RLIMIT_AS on macOS)
    return applied


def main() -> None:
    payload: dict[str, Any] = json.loads(sys.stdin.read())
    applied = _apply_limits(payload["limits"])
    for entry in payload.get("python_path", []):
        sys.path.insert(0, entry)
    module_name, func_name = payload["target"].split(":")
    try:
        fn = getattr(importlib.import_module(module_name), func_name)
        result = {"ok": True, "output": fn(payload["args"]), "limits_applied": applied}
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - report tool failures and sys.exit()
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "limits_applied": applied}
    sys.stdout.write(json.dumps(result, default=str))


if __name__ == "__main__":  # pragma: no cover - exercised in a coverage-free child process
    main()
