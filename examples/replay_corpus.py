"""Replay one existing-harness artifact against both targets from fresh state."""

import argparse
import asyncio
import json
from pathlib import Path

from aegentra.adversary import Target, load_case, run_trial
from aegentra.models import JSONValue


async def replay(path: Path) -> list[JSONValue]:
    case = load_case(path)
    return [(await run_trial(case, target=target)).as_dict() for target in Target]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    arguments = parser.parse_args()
    print(json.dumps(asyncio.run(replay(arguments.case)), indent=2, sort_keys=True))
