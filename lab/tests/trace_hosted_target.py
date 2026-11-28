"""Trace startup stages for the synthetic baseline-import test, without editing Lab."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
import time

import psutil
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
target_argv = target.target_argv


def trace_launcher(binding):
    argv = target_argv(binding)
    if argv[1:] == ["-I", "-m", "evolution_lab.target.launch"]:
        return [argv[0], "-I", "-c", "import faulthandler, runpy; "
                "faulthandler.dump_traceback_later(4, repeat=True); "
                "runpy.run_module('evolution_lab.target.launch', run_name='__main__', alter_sys=True)"]
    return argv


async def sample_child(handle):
    await asyncio.sleep(5)
    children = psutil.Process(handle.process.pid).children()
    if len(children) != 1:
        return
    process = await asyncio.create_subprocess_exec(
        "/usr/bin/sample", str(children[0].pid), "1", "1", "-file", "/dev/stdout",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    async with asyncio.timeout(3):
        stdout, stderr = await process.communicate()
    print("Lab native sample:", stdout.decode(errors="replace")[:18000], stderr.decode(errors="replace")[:1000])


async def trace_read_ready(handle, config):
    sample = asyncio.create_task(sample_child(handle)) if sys.platform == "darwin" else None
    try:
        return await trace("target_ready_frame", read_ready)(handle, config)
    finally:
        if sample is not None:
            if not sample.done():
                sample.cancel()
            await asyncio.gather(sample, return_exceptions=True)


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
            if name == "stderr.log" and evidence[name + "_bytes"]:
                print("Lab synthetic target stderr:", path.read_text(errors="replace")[-10000:])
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
    patch.setattr(target, "target_argv", trace_launcher)
    patch.setattr(target, "read_ready", trace_read_ready)
    patch.setattr(target, "matched_health", trace("target_loopback_health", matched_health))
    try:
        exit_code = pytest.main(sys.argv[1:])
    finally:
        report()
raise SystemExit(exit_code)
