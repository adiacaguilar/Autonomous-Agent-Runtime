"""Runtime + JsonlSink against the real filesystem."""

import itertools
import pathlib
import threading

from agent_runtime import (
    AgentRuntime,
    CallTool,
    Event,
    Finish,
    JsonlSink,
    ScriptedPolicy,
    ToolRegistry,
)


def test_events_round_trip_through_jsonl(registry: ToolRegistry, tmp_path: pathlib.Path) -> None:
    sink = JsonlSink(tmp_path / "nested" / "events.jsonl")
    rt = AgentRuntime(registry, sink=sink)
    result = rt.run(
        ScriptedPolicy([CallTool(tool="add", args={"a": 1, "b": 2}), Finish(output=3)]), "t"
    )
    events = sink.read()
    assert [e.type for e in events][-1] == "run.finished"
    assert all(e.run_id == result.run_id for e in events)
    assert [e.seq for e in events] == sorted(e.seq for e in events)
    assert all(b.elapsed_s >= a.elapsed_s for a, b in itertools.pairwise(events))


def test_read_missing_file_returns_empty(tmp_path: pathlib.Path) -> None:
    sink = JsonlSink(tmp_path / "events.jsonl")
    assert sink.read() == []


def test_concurrent_runs_share_one_log_without_interleaving(
    registry: ToolRegistry, tmp_path: pathlib.Path
) -> None:
    sink = JsonlSink(tmp_path / "events.jsonl")
    rt = AgentRuntime(registry, sink=sink)

    def work() -> None:
        rt.run(ScriptedPolicy([CallTool(tool="add", args={"a": 1, "b": 1})] * 5), "t")

    threads = [threading.Thread(target=work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    events = sink.read()  # would raise on a torn/interleaved line
    by_run: dict[str, list[Event]] = {}
    for e in events:
        by_run.setdefault(e.run_id, []).append(e)
    assert len(by_run) == 8
    for run_events in by_run.values():
        assert [e.seq for e in run_events] == list(range(len(run_events)))
