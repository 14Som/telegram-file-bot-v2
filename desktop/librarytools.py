"""Read-only comparison, auditing and upload classification for a scoped library."""

from collections import defaultdict
from itertools import groupby
from pathlib import PurePath

from . import filetypes


def compare_folders(items, left):
    buckets = defaultdict(lambda: [[], []])
    for item in items:
        side = 0 if item["folder"].casefold() == left.casefold() else 1
        buckets[item["name"].casefold()][side].append(item)
    rows = []
    for first, second in buckets.values():
        if len(first) > 1 or len(second) > 1:
            status = "multiple"
        elif not first:
            status = "right_only"
        elif not second:
            status = "left_only"
        elif first[0].get("part_num") or second[0].get("part_num"):
            status = "unverified"
        elif first[0]["size"] != second[0]["size"]:
            status = "different"
        elif first[0]["index_hash"] and second[0]["index_hash"]:
            status = "identical" if first[0]["index_hash"] == second[0]["index_hash"] else "different"
        else:
            status = "unverified"
        rows.append({"name": (first or second)[0]["name"], "status": status, "left": first, "right": second})
    return rows


def match_filing_rule(rules, name):
    suffix = PurePath(name).suffix.casefold().lstrip(".")
    kind = filetypes.classify(name)
    folded = name.casefold()
    for rule in rules:
        if not rule["enabled"]:
            continue
        if rule["contains"] and rule["contains"].casefold() not in folded:
            continue
        if rule["extension"] and rule["extension"] != suffix:
            continue
        if rule["kind"] and rule["kind"] != kind:
            continue
        return rule
    return None


def split_issues(items):
    key = lambda item: (item["part_base"], item["part_ext"])
    for _, entries in groupby(items, key):
        members = list(entries)
        numbers = {item["part_num"] for item in members}
        highest = max(numbers)
        gaps = highest - len(numbers)
        extra = len(members) - len(numbers)
        if gaps or extra:
            pieces = []
            if gaps:
                pieces.append(f"{gaps} missing between volumes 1 and {highest}")
            if extra:
                pieces.append(f"{extra} repeated volume numbers")
            yield {"type": "split", "item": members[0], "detail": "; ".join(pieces)}
