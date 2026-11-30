"""Parser and matcher for firmware/conformance/scenarios.txt.

Used by tests/test_firmware_conformance.py (against SimTransport) and by
:mod:`microbithub.devtools.hwcheck` (against a real micro:bit). The Node
harness in firmware/host has its own copy of the same rules.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from microbithub.core.protocol import checksum

#: The scenario file in a source checkout (src/microbithub/devtools -> repo root).
DEFAULT_SCENARIOS = (
    Path(__file__).resolve().parents[3] / "firmware" / "conformance" / "scenarios.txt"
)


@dataclass
class Step:
    kind: str  # ">" send, "!" program changes a card, "~" time passes
    arg: str
    expected: list[str] = field(default_factory=list)


@dataclass
class Scenario:
    name: str
    steps: list[Step] = field(default_factory=list)


def parse_scenarios(text: str) -> list[Scenario]:
    scenarios: list[Scenario] = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("=== "):
            scenarios.append(Scenario(line[4:].strip()))
            continue
        if not scenarios:
            raise ValueError(f"line {number}: step before the first '==='")
        steps = scenarios[-1].steps
        if line.startswith("< "):
            if not steps:
                raise ValueError(f"line {number}: expected reply before any action")
            steps[-1].expected.append(line[2:])
        elif line.startswith(">> "):
            body = line[3:]
            steps.append(Step(">", f"{body}*{checksum(body)}"))
        elif line.startswith(("> ", "! ", "~ ")):
            steps.append(Step(line[0], line[2:]))
        else:
            raise ValueError(f"line {number}: cannot parse {line!r}")
    return scenarios


def load_scenarios(path: Path = DEFAULT_SCENARIOS) -> list[Scenario]:
    return parse_scenarios(path.read_text(encoding="utf-8"))


def matches(pattern: str, line: str) -> bool:
    """True if ``line`` equals ``pattern``, where ``{any}`` matches anything."""
    regex = ".*".join(re.escape(part) for part in pattern.split("{any}"))
    return re.fullmatch(regex, line, re.DOTALL) is not None


def compare(where: str, got: list[str], expected: list[str]) -> str | None:
    """Return an error message if ``got`` does not match ``expected``, else None."""
    if len(got) == len(expected) and all(
        matches(want, line) for want, line in zip(expected, got, strict=True)
    ):
        return None
    return f"{where}: got {got}, want {expected}"
