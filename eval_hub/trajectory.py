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
    mode: MatchMode = "superset",
) -> tuple[bool, str]:
    """Compare actual tool-call sequence against expected tool list (AgentEvals 4 standard modes).

    - strict: actual == expected (exact order & multiplicity)
    - unordered: sorted(actual) == sorted(expected) (same multiset, any order)
    - subset: actual ⊆ expected AND actual is non-empty (only allowed tools used, no unapproved extras)
    - superset: expected ⊆ actual (all required tools invoked at least once, extra tools allowed)
    """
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
        if not actual:
            return False, f"subset failed: zero tools called (expected subset of {expected})"
        expected_set = set(expected)
        extra = [t for t in actual if t not in expected_set]
        ok = not extra
        return ok, "subset matched" if ok else f"unexpected tools called outside allowed set: {extra}"
    if mode == "superset":
        actual_set = set(actual)
        missing = [t for t in expected if t not in actual_set]
        ok = not missing
        return ok, "superset matched" if ok else f"missing required tools: {missing}"
    return False, f"unsupported trajectory mode: {mode}"


def detect_redundant_calls(actual_calls: list[dict[str, Any]], *, max_consecutive_same_tool: int = 3) -> list[str]:
    """Detect duplicate identical tool invocations (name + args) and repetitive tool loops."""
    seen: set[str] = set()
    duplicates: list[str] = []
    streak_tool = ""
    streak_count = 0

    for c in actual_calls:
        name = str(c.get("name") or c.get("tool") or "").strip()
        args = c.get("args") or c.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                pass
        sig = f"{name}:{json.dumps(args, sort_keys=True, ensure_ascii=False)}"
        if sig in seen:
            duplicates.append(name or "unknown_tool")
        else:
            seen.add(sig)

        if name and name == streak_tool:
            streak_count += 1
            if streak_count >= max_consecutive_same_tool:
                duplicates.append(f"loop:{name}x{streak_count}")
        else:
            streak_tool = name
            streak_count = 1

    return duplicates
