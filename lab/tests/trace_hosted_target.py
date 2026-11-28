"""Trace startup stages for the synthetic baseline-import test, without editing Lab."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import time

import pytest
from evolution_lab.owner import target
from evolution_lab.owner.protocol import HelperHandle

scopes = {}
targets = []
stages = []
start = time.monotonic()

launch = HelperHandle.launch
configure = HelperHandle.configure
read_ready = target.read_ready
matched_health = target.matched_health


def record(stage, outcome, error=None):
    event = {"at_seconds": round(time.monotonic() - start, 3), "stage": stage, "result": outcome}
    if error is not None:
        event["exception"] = type(error).__name__
        if getattr(error, "code", None):
            event["code"] = error.code
    stages.append(event)


@classmethod
def trace_launch(cls, executable, scope_directory, scope_id, owner_generation, *, ownership=None):
    handle = launch(executable, scope_directory, scope_id, owner_generation, ownership=ownership)
    scopes[handle] = Path(scope_directory)
    return handle


async def trace_configure(handle, **kwargs):
    if kwargs.get("role") == "target":
        targets.append(handle)
        record("target_configure", "started")
    return await configure(handle, **kwargs)


def trace(stage, operation):
    async def traced(*args, **kwargs):
        record(stage, "started")
        try:
            value = await operation(*args, **kwargs)
        except BaseException as error:
            record(stage, "failed", error)
            raise
        record(stage, "passed")
        return value

    return traced


def report():
    print("Lab startup stages:", json.dumps(stages))
    for number, handle in enumerate(targets, start=1):
        scope = scopes[handle]
        evidence = {
            "target_scope": number,
            "events": [event["kind"] for event in handle.events],
            "helper_exit_code": handle.process.poll(),
        }
        for name in ("stdout.log", "stderr.log"):
            path = scope / name
            evidence[name + "_bytes"] = path.stat().st_size if path.is_file() else None
        receipt = scope / "cleanup.receipt"
        if receipt.is_file():
            row = json.loads(receipt.read_text())
            evidence["receipt"] = {
                key: row[key] for key in ("ownership", "child_launched", "child_exit_code", "forced")
            }
        print("Lab startup evidence:", json.dumps(evidence))


with pytest.MonkeyPatch.context() as patch:
    patch.setattr(HelperHandle, "launch", trace_launch)
    patch.setattr(HelperHandle, "configure", trace_configure)
    patch.setattr(target, "read_ready", trace("target_ready_frame", read_ready))
    patch.setattr(target, "matched_health", trace("target_loopback_health", matched_health))
    try:
        exit_code = pytest.main(sys.argv[1:])
    finally:
        report()
raise SystemExit(exit_code)
