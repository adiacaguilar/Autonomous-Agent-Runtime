import io
import json
import logging

from agent_runtime.logging_config import configure_logging


def test_json_formatter_includes_extra_fields_and_exceptions() -> None:
    stream = io.StringIO()
    configure_logging("debug", stream)
    log = logging.getLogger("agent_runtime.test")
    log.info("hello", extra={"run_id": "abc"})
    try:
        int("bad")
    except ValueError:
        log.exception("failed")
    first, second = (json.loads(line) for line in stream.getvalue().splitlines())
    assert first["msg"] == "hello"
    assert first["run_id"] == "abc"
    assert first["level"] == "INFO"
    assert "ValueError: invalid literal" in second["exc"]
