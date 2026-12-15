"""Programmatic IDF variant diff checker to prevent unintended drift."""
from __future__ import annotations

import re
from typing import Any

_COMMENT_RE = re.compile(r"!.*$")


def parse_idf_objects(idf_text: str) -> list[tuple[str, str, tuple[str, ...]]]:
    """Parse an EnergyPlus IDF string into normalized object tuples.

    Args:
        idf_text: Raw IDF text content.

    Returns:
        List of (object_type_upper, object_name_lower, fields_tuple) entries.
    """
    cleaned_lines = [_COMMENT_RE.sub("", line) for line in idf_text.splitlines()]
    joined = "\n".join(cleaned_lines)
    objects: list[tuple[str, str, tuple[str, ...]]] = []

    for chunk in joined.split(";"):
        raw = chunk.strip()
        if not raw:
            continue
        parts = [p.strip() for p in raw.split(",")]
        obj_type = parts[0].upper()
        fields = tuple(parts[1:])
        obj_name = fields[0].lower() if fields else ""
        objects.append((obj_type, obj_name, fields))
    return objects


def diff_idf_variants(
    base_idf_text: str,
    variant_idf_text: str,
    allowed_object_types: set[str] | frozenset[str],
) -> dict[str, Any]:
    """Compare a modified variant IDF against its baseline and flag unapproved diffs.

    Args:
        base_idf_text: Baseline IDF file content.
        variant_idf_text: Variant IDF file content.
        allowed_object_types: Set of EnergyPlus object types permitted to change
            (case-insensitive).

    Returns:
        Diff report dictionary with passed boolean, changed object counts by type,
        and list of unexpected_changed_types outside allowed_object_types.
    """
    allowed = {t.strip().upper() for t in allowed_object_types}
    base_objs = parse_idf_objects(base_idf_text)
    var_objs = parse_idf_objects(variant_idf_text)

    def _index(
        objs: list[tuple[str, str, tuple[str, ...]]],
    ) -> dict[tuple[str, str, int], tuple[str, ...]]:
        counts: dict[tuple[str, str], int] = {}
        mapped: dict[tuple[str, str, int], tuple[str, ...]] = {}
        for otype, oname, fields in objs:
            occ = counts.get((otype, oname), 0)
            counts[(otype, oname)] = occ + 1
            mapped[(otype, oname, occ)] = fields
        return mapped

    base_map = _index(base_objs)
    var_map = _index(var_objs)
    all_keys = sorted(set(base_map.keys()) | set(var_map.keys()))

    added_by_type: dict[str, int] = {}
    removed_by_type: dict[str, int] = {}
    modified_by_type: dict[str, int] = {}

    for key in all_keys:
        otype = key[0]
        in_b = key in base_map
        in_v = key in var_map
        if in_v and not in_b:
            added_by_type[otype] = added_by_type.get(otype, 0) + 1
        elif in_b and not in_v:
            removed_by_type[otype] = removed_by_type.get(otype, 0) + 1
        elif base_map[key] != var_map[key]:
            modified_by_type[otype] = modified_by_type.get(otype, 0) + 1

    changed_types = sorted(
        set(added_by_type) | set(removed_by_type) | set(modified_by_type)
    )
    unexpected = [t for t in changed_types if t not in allowed]

    return {
        "passed": len(unexpected) == 0,
        "allowed_object_types": sorted(allowed),
        "changed_object_types": changed_types,
        "unexpected_changed_types": unexpected,
        "added_by_type": added_by_type,
        "removed_by_type": removed_by_type,
        "modified_by_type": modified_by_type,
    }
