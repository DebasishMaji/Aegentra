# Runnable operator recipes

These are disposable, offline examples for the research alpha. From a checkout,
run `uv sync --locked --extra langgraph`, then execute a complete Python block
with `uv run --locked --extra langgraph python`. Every block owns its temporary
files and requires no provider or model. They are not production repair scripts.

## Consume status without confusing failure classes

`status` exit 0 means structural checks passed; exit 3 emits a failed structural
report. Exit 1 is an operational error and exit 2 is invalid command arguments.
Parse JSON only for 0/3, and keep stderr separate. Neither a healthy report nor
a successful subprocess says that a provider applied an operation.

```python
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from aegentra import Runtime


def diagnose(path, *options):
    result = subprocess.run(
        [sys.executable, "-m", "aegentra", "status", str(path), *options],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    if result.returncode in (0, 3):
        report = json.loads(result.stdout)
        assert report["healthy"] is (result.returncode == 0)
        assert not result.stderr
        return result.returncode, report
    if result.returncode in (1, 2):
        assert not result.stdout and result.stderr
        return result.returncode, None
    raise RuntimeError(f"Unexpected status exit: {result.returncode}")


with TemporaryDirectory() as directory:
    root = Path(directory)
    path = root / "journal.db"
    with Runtime(path):
        pass
    assert diagnose(path)[0] == 0
    missing = root / "missing.db"
    assert diagnose(missing) == (1, None)
    assert not missing.exists()
    assert diagnose(path, "--timeout", "0") == (2, None)

    # Deliberately corrupt only this disposable fixture, never a live journal.
    with sqlite3.connect(path) as fixture:
        fixture.execute(
            "INSERT INTO events "
            "(tenant, account, operation_id, kind, reason, recorded_at) "
            "VALUES ('demo', 'demo', 'absent', 'fixture', 'synthetic', 'fixture')"
        )
    code, report = diagnose(path)
    assert code == 3 and "Foreign key check failed." in report["issues"]
    print("Observed distinct status exits: 0, 1, 2, 3.")
```

The intentional foreign-key violation exists only to exercise an error branch.
Do not use schema edits as an operational diagnosis or repair technique. This
recipe never retries dispatch, creates fallback state, or exports payloads.
Identifiers and reasons can still be sensitive even in default reports. See
[operations](operations.md) for storage protection and recovery boundaries.
