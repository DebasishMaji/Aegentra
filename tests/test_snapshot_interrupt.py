import asyncio
import os
import select
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from aegentra import Inspection, Operation, Runtime
from aegentra.sandbox import RefundLedger, RefundTool, Scenario


@pytest.mark.skipif(sys.platform not in ("linux", "darwin"), reason="POSIX Linux/macOS signal test")
@pytest.mark.parametrize("competing_destination", [False, True])
def test_sigint_during_backup_preserves_source_and_only_cleans_private_artifacts(
    tmp_path: Path, operation: Operation, competing_destination: bool
) -> None:
    source, target = tmp_path / "live.db", tmp_path / "archive.db"
    sentinel = tmp_path / ".inspection-unrelated"
    sentinel.write_bytes(b"unrelated capture-owner file")
    ledger = RefundLedger(tmp_path / "provider.db")
    with Runtime(source) as runtime:
        asyncio.run(
            runtime.perform(operation, tool=RefundTool(ledger, Scenario.LOST_ACKNOWLEDGMENT))
        )
    with Inspection(source) as reader:
        before_record = reader.inspect(operation.key)
        before_events = reader.events(operation.key).events
        before_status = reader.status()
    script = """
import os
import signal
import sqlite3
import sys
from aegentra import snapshot_database

original_connect = sqlite3.connect

class PausedBackup(sqlite3.Connection):
    def backup(self, target, *, pages=-1, progress=None, name="main", sleep=0.250):
        def barrier(status, remaining, total):
            progress(status, remaining, total)
            os.write(int(sys.argv[3]), b"ready")
            signal.pause()
        return super().backup(target, pages=pages, progress=barrier, name=name, sleep=sleep)

def connect(*args, **kwargs):
    return original_connect(*args, **kwargs, factory=PausedBackup)

sqlite3.connect = connect
try:
    receipt = snapshot_database(sys.argv[1], sys.argv[2], timeout_seconds=20)
except KeyboardInterrupt:
    print("interrupted", flush=True)
    sys.exit(130)
else:
    print("SUCCESS", receipt.as_dict(), flush=True)
"""
    ready, writer = os.pipe()
    try:
        try:
            child = subprocess.Popen(
                [sys.executable, "-c", script, str(source), str(target), str(writer)],
                pass_fds=(writer,),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        finally:
            os.close(writer)
        try:
            assert select.select([ready], [], [], 10)[0], "Child did not reach backup barrier."
            assert os.read(ready, 5) == b"ready"
            assert set(tmp_path.glob(".inspection-*")) != {sentinel}
            if competing_destination:
                target.write_bytes(b"competing publication")
            child.send_signal(signal.SIGINT)
            stdout, stderr = child.communicate(timeout=10)
            assert child.returncode == 130, stderr
            assert stdout.strip() == "interrupted"
            assert "SUCCESS" not in stdout
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate(timeout=5)
    finally:
        os.close(ready)
    assert sentinel.read_bytes() == b"unrelated capture-owner file"
    assert set(tmp_path.glob(".inspection-*")) == {sentinel}
    if competing_destination:
        assert target.read_bytes() == b"competing publication"
    else:
        assert not target.exists()
    with Inspection(source) as reader:
        assert reader.inspect(operation.key) == before_record
        assert reader.events(operation.key).events == before_events
        assert reader.status() == before_status
    assert len(ledger.refunds()) == 1
