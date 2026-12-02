from __future__ import annotations

import json
from typing import Any, Literal

MatchMode = Literal["strict", "unordered", "subset", "superset"]


def _tool_names(calls: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for c in calls:
        name = str(c.get("name") or c.get("tool") or "").strip()
        if name:
            names.append(name)
    return names


def match_trajectory(
    actual_calls: list[dict[str, Any]],
    expected_tools: list[str],
    mode: MatchMode = "subset",
) -> tuple[bool, str]:
    """Compare actual tool-call sequence against expected tool list (AgentEvals 4 modes)."""
    actual = _tool_names(actual_calls)
    expected = [t.strip() for t in expected_tools if t and t.strip()]
    if not expected:
        return True, "No trajectory constraint"

    if mode == "strict":
        ok = actual == expected
        return ok, f"strict: actual={actual} expected={expected}"
    if mode == "unordered":
        ok = sorted(actual) == sorted(expected)
        return ok, f"unordered: actual={actual} expected={expected}"
    if mode == "subset":
        actual_set = set(actual)
        missing = [t for t in expected if t not in actual_set]
        ok = not missing
        return ok, "subset matched" if ok else f"missing expected tools: {missing}"
    if mode == "superset":
        expected_set = set(expected)
        extra = [t for t in actual if t not in expected_set]
        ok = not extra
        return ok, "superset matched" if ok else f"unexpected tools called: {extra}"
    return False, f"unsupported trajectory mode: {mode}"


def detect_redundant_calls(actual_calls: list[dict[str, Any]]) -> list[str]:
    """Detect duplicate identical tool invocations (name + args)."""
    seen: set[str] = set()
    duplicates: list[str] = []
    for c in actual_calls:
        name = str(c.get("name") or c.get("tool") or "").strip()
        args = c.get("args") or c.get("arguments") or {}
        sig = f"{name}:{json.dumps(args, sort_keys=True, ensure_ascii=False)}"
        if sig in seen:
            duplicates.append(name or "unknown_tool")
        else:
            seen.add(sig)
    return duplicates
