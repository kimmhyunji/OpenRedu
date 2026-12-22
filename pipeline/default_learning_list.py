#!/usr/bin/env python3
"""Build the default learning list from case-topic links (Methods 2.4; Supplementary Methods S3).

A link is weak when `match_strength` is "weak": the topic phrase matched only as a single word in the
extracted finding (`match_strength` in pipeline/step3_assertion_matching.py). The default learning list
contains the linked cases with at least one link that is not weak. Represented topics are the distinct
`schedule_entry_id` values among those non-weak links.

Input: the links written by `pipeline/build_library.py link` (or step3_assertion_matching.py); only rows
with `keep: true` are used. Optionally, the topic coverage file written by the same step
(`v1_rule/curriculum_mapping/apdr_schedule_coverage.json`) gives the number of eligible topics.
No model calls and no network.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path


def default_learning_list(links: list[dict]) -> tuple[list[str], dict]:
    by_case: dict[str, list[dict]] = defaultdict(list)
    for a in links:
        if a.get("keep", True):
            by_case[a["case_id"]].append(a)
    cases = [c for c, v in by_case.items() if any(a["match_strength"] != "weak" for a in v)]
    nonweak = [a for c in cases for a in by_case[c] if a["match_strength"] != "weak"]
    summary = {
        "links": sum(len(v) for v in by_case.values()),
        "linked_cases": len(by_case),
        "default_learning_list_cases": len(cases),
        "nonweak_links": len(nonweak),
        "represented_topics": len({a["schedule_entry_id"] for a in nonweak}),
        "weak_only_linked_cases": sum(1 for v in by_case.values() if all(a["match_strength"] == "weak" for a in v)),
    }
    return cases, summary


def eligible_topic_count(coverage_path: Path) -> int:
    topics = json.loads(coverage_path.read_text())["topics"]
    return sum(1 for t in topics if t["status"] != "excluded")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--links", type=Path, required=True, help="case-topic links (JSONL) with match_strength and keep")
    ap.add_argument("--coverage", type=Path, help="apdr_schedule_coverage.json, for the eligible-topic count")
    ap.add_argument("--out", type=Path, help="new output directory for the case list and summary")
    args = ap.parse_args()
    links = [json.loads(line) for line in args.links.read_text().splitlines() if line.strip()]
    cases, summary = default_learning_list(links)
    if args.coverage:
        summary["eligible_topics"] = eligible_topic_count(args.coverage)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / "default_learning_list_case_ids.txt").write_text("".join(c + "\n" for c in sorted(cases)))
        (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
