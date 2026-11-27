"""Header overlays follow HTTP's case-insensitive field-name semantics."""
from __future__ import annotations


def merge_headers(*sources):
    """Return fresh headers; each later field removes all older case variants."""
    result, spelling = {}, {}
    for source in sources:
        for name, value in source.items():
            lowered = name.lower()
            previous = spelling.get(lowered)
            if previous is not None:
                del result[previous]
            result[name] = value
            spelling[lowered] = name
    return result
