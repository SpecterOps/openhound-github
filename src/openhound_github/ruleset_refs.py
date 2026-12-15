"""Match collected branches to the ref-name conditions of a GitHub ruleset."""

import re
from dataclasses import dataclass
from fnmatch import translate

_SPECIAL_REFS = {"~ALL", "~DEFAULT_BRANCH"}


@dataclass(frozen=True)
class _RefPattern:
    segments: tuple[re.Pattern[str] | None, ...]

    def matches(self, ref: list[str]) -> bool:
        positions = {0}
        for segment in self.segments:
            if not positions:
                return False
            if segment is None:
                positions = set(range(min(positions), len(ref) + 1))
            else:
                positions = {
                    i + 1
                    for i in positions
                    if i < len(ref) and segment.fullmatch(ref[i])
                }
        return len(ref) in positions


def _ref_patterns(values: object) -> tuple[set[str], tuple[_RefPattern, ...]] | None:
    if not isinstance(values, list):
        return None
    special = set()
    patterns = []
    for value in values:
        if not isinstance(value, str):
            return None
        if value in _SPECIAL_REFS:
            special.add(value)
            continue
        if not value.startswith("refs/heads/") or "\\" in value or "[^" in value:
            return None
        parts = value.split("/")
        # Match each segment separately. Only **/ can consume more than one segment.
        patterns.append(
            _RefPattern(
                tuple(
                    None
                    if part == "**" and i < len(parts) - 1
                    else re.compile(translate(part))
                    for i, part in enumerate(parts)
                )
            )
        )
    return special, tuple(patterns)


@dataclass(frozen=True)
class RulesetRefCondition:
    include: tuple[set[str], tuple[_RefPattern, ...]]
    exclude: tuple[set[str], tuple[_RefPattern, ...]]

    @classmethod
    def from_conditions(cls, conditions: object) -> "RulesetRefCondition | None":
        ref_name = conditions.get("ref_name") if isinstance(conditions, dict) else None
        if not isinstance(ref_name, dict):
            return None
        include = _ref_patterns(ref_name.get("include"))
        exclude = _ref_patterns(ref_name.get("exclude"))
        if include is None or exclude is None:
            return None
        return cls(include, exclude)

    def matches(self, branch: str, default_branch: str | None) -> bool:
        match_tokens = {"~ALL"}
        if default_branch is None and "~DEFAULT_BRANCH" in self.exclude[0]:
            return False
        if branch == default_branch:
            match_tokens.add("~DEFAULT_BRANCH")
        ref = ["refs", "heads", *branch.split("/")]
        include_tokens, include_patterns = self.include
        exclude_tokens, exclude_patterns = self.exclude
        return bool(
            match_tokens & include_tokens
            or any(p.matches(ref) for p in include_patterns)
        ) and not (
            match_tokens & exclude_tokens
            or any(p.matches(ref) for p in exclude_patterns)
        )
