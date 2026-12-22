#!/usr/bin/env python3
"""Compare five curriculum mapping strategies on one case library (Supplementary Table S3).

Strategies (code: label):
  L   lexical phrases alone
  S   phrases plus UMLS synonyms (the adopted strategy)
  SN  synonym expansion with direct descendants
  U   exact UMLS concept identifier matching
  H   hybrid of lexical phrases, concept identifiers and direct descendants

Every strategy uses the same division/modality and pediatric gates and the same diagnostic-status,
depiction and technique decision (`pipeline/step3_assertion_matching.py`); only the concept match
differs. For each strategy the output gives retained case-topic links, linked cases, represented
topics and cases per eligible topic. No model calls and no network.

Inputs you supply (not distributed; see docs/data_layout.md):
  - case library (JSONL) with `diagnosis_cuis` per case (written by the mapping agent)
  - verifier records (`pipeline/step2_verifier.py` output)
  - curriculum schedule and topic phrase file (`v1` section of config/pipeline.yaml)
  - UMLS-derived files made with your own UMLS license: topic phrase CUIs
    (`pipeline/step4_umls_topics.py`), concept relations and synonym/descendant phrases
    (`pipeline/step4_synonyms.py --narrower`)
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).parent))
import openredu.pipeline.report_apdr_schedule_coverage as cov  # noqa: E402
import step3_assertion_matching as s3  # noqa: E402

CFG = yaml.safe_load((ROOT / "config/pipeline.yaml").read_text())
S4 = CFG["step4_matching_compare"]
STRATEGIES = {
    "L": "Lexical phrases alone",
    "S": "Phrases plus UMLS synonyms",
    "SN": "Synonym expansion with direct descendants",
    "U": "Exact UMLS concept identifier matching",
    "H": "Hybrid of phrases, concept identifiers, and direct descendants",
}


class Pools:
    """Division/modality and pediatric candidate pools (as in report_apdr_schedule_coverage.main)."""

    def __init__(self, cases: list[dict]):
        self.peds = {i for i, c in enumerate(cases) if cov.peds_evidence(c)}
        self.by_div: dict[str, set[int]] = defaultdict(set)
        self.by_mod: dict[str, set[int]] = defaultdict(set)
        for i, c in enumerate(cases):
            mod = c.get("modality", "").upper()
            self.by_mod[mod].add(i)
            for d in cov.MODALITY_ALLOWED_DIVISIONS.get(mod, set()):
                self.by_div[d].add(i)

    def pool(self, sid: str, div: str) -> set[int]:
        tc = cov.TOPIC_KEYWORDS[sid]
        if div == "Peds":
            return self.peds
        if tc.get("requires_pediatric_evidence", False):
            return self.by_div.get(div, set()) & self.peds
        allowed = tc.get("allowed_modalities", [])
        if allowed:
            return set().union(*(self.by_mod.get(m.upper(), set()) for m in allowed))
        out = set(self.by_div.get(div, set()))
        for m in tc.get("extra_modalities", []):
            out |= self.by_mod.get(m.upper(), set())
        return out


def narrower_map(relations_path: Path, topic_cuis: set[str]) -> dict[str, set[str]]:
    rels = json.loads(relations_path.read_text()) if relations_path.exists() else {}
    labels = set(S4["narrower_labels"])
    return {cui: {r["related_cui"] for r in rels.get(cui, []) if r["label"] in labels} for cui in topic_cuis}


def eligible_topics(schedule_csv: Path) -> list[dict]:
    topics = []
    with schedule_csv.open(newline="") as f:
        for n, row in enumerate(csv.DictReader(f), 1):
            sid = f"apdr_sched_{n:04d}"
            if row["keyword"].lower().strip() in cov.TOPIC_EXCLUSIONS:
                continue
            topics.append({"sid": sid, "division": row["division"], "keyword": row["keyword"],
                           "phrases": cov.TOPIC_KEYWORDS[sid]["phrases"]})
    return topics


def compare(cases: list[dict], topics: list[dict], ver: dict, phrase_cui: dict, syn: dict,
            narrower_rel: Path) -> dict[str, dict[tuple, dict]]:
    texts = [cov.case_primary_text(c) for c in cases]
    for t in topics:
        t["syn_phrases"] = (syn.get(t["sid"]) or {}).get("umls_synonyms", [])
        t["nar_phrases"] = (syn.get(t["sid"]) or {}).get("umls_narrower", [])
    all_topic_cuis = {phrase_cui.get(p.lower().strip()) for t in topics for p in t["phrases"]} - {None}
    narrower = narrower_map(narrower_rel, all_topic_cuis)

    assign: dict[str, dict[tuple, dict]] = {m: {} for m in STRATEGIES}
    pools = Pools(cases)
    for t in topics:
        pool = pools.pool(t["sid"], t["division"])
        norm_ph = [cov.normalize(p) for p in t["phrases"]]
        norm_syn = [cov.normalize(p) for p in t["syn_phrases"]]
        norm_nar = [cov.normalize(p) for p in t["nar_phrases"]]
        all_ph = t["phrases"] + t["syn_phrases"]
        tcuis = {phrase_cui.get(p.lower().strip()) for p in t["phrases"]} - {None}
        tnarrow = set().union(*(narrower.get(c, set()) for c in tcuis)) if tcuis else set()
        for i in pool:
            c = cases[i]
            lex = any(cov.phrase_in_text(k, texts[i]) for k in norm_ph)
            syn_hit = (not lex) and any(cov.phrase_in_text(k, texts[i]) for k in norm_syn)
            nar_hit = (not lex) and (not syn_hit) and any(cov.phrase_in_text(k, texts[i]) for k in norm_nar)
            ccuis = set(c.get(S4["case_cui_field"]) or [])
            cui_hit = bool(ccuis & tcuis)
            hier_hit = bool(ccuis & tnarrow)
            if not (lex or syn_hit or nar_hit or cui_hit or hier_hit):
                continue
            tech, _ = s3.technique_ok(c, t["sid"])

            def judge(phrases: list[str], text_hit: bool) -> dict:
                """Step 3 decision with the phrase list of the strategy being evaluated."""
                rs = s3.rule_status(c, phrases) if text_hit else {"status": "confirmed", "occurrences": [],
                                                                  "all_negated": False}
                al = s3.align(ver[c["case_id"]], phrases) if c["case_id"] in ver else None
                if al is not None:
                    al["case_dx_in_figure"] = (ver[c["case_id"]].get("diagnosis_in_figure") or {}).get("verdict")
                if al is None and not text_hit and c["case_id"] in ver:
                    # a concept-identifier-only match comes from the diagnosis: use the verifier's diagnosis status
                    pv = ver[c["case_id"]]
                    dif = (pv.get("diagnosis_in_figure") or {}).get("verdict")
                    al = {"status": pv.get("diagnosis_status", "unclear"),
                          "depicted": {"shown": "true", "not_shown": "false", "unclear": "unclear"}.get(dif, "unknown"),
                          "name": "(diagnosis)", "n_aligned": 0, "case_dx_in_figure": dif}
                keep, status, depicted, why = s3.decide(rs, al, tech)
                return {"case_id": c["case_id"], "schedule_entry_id": t["sid"], "division": t["division"],
                        "keyword": t["keyword"], "modality": c.get("modality"),
                        "lexical": lex, "umls_synonym": syn_hit, "umls_narrower": nar_hit,
                        "cui_identity": cui_hit, "cui_hierarchy": hier_hit,
                        "final_status": status, "final_depicted": depicted, "keep": keep, "decision": why,
                        "match_strength": s3.match_strength(rs)}

            key = (c["case_id"], t["sid"])
            cur, syn_all, nar_all = t["phrases"], all_ph, all_ph + t["nar_phrases"]
            if lex:
                assign["L"][key] = {**judge(cur, True), "match_method": "L"}
            if lex or syn_hit:
                assign["S"][key] = {**judge(syn_all, True), "match_method": "S"}
            if lex or syn_hit or nar_hit:
                assign["SN"][key] = {**judge(nar_all, True), "match_method": "SN"}
            if cui_hit:
                assign["U"][key] = {**judge(cur, lex), "match_method": "U"}
            if lex or cui_hit or hier_hit:
                assign["H"][key] = {**judge(cur, lex), "match_method": "H"}
    return assign


def summarize(assign: dict[str, dict[tuple, dict]], topic_ids: list[str]) -> dict:
    out = {}
    for m, a in assign.items():
        kept = [k for k, r in a.items() if r["keep"]]
        per_topic = Counter(k[1] for k in kept)
        ns = [per_topic.get(sid, 0) for sid in topic_ids]
        out[m] = {"strategy": STRATEGIES[m], "candidates": len(a), "retained_links": len(kept),
                  "linked_cases": len({k[0] for k in kept}), "represented_topics": sum(n > 0 for n in ns),
                  "eligible_topics": len(topic_ids), "median_cases_per_eligible_topic": statistics.median(ns),
                  "min": min(ns), "max": max(ns)}
    return out


def path_arg(p: str) -> Path:
    return ROOT / p   # absolute paths stay absolute


def main() -> None:
    snap = CFG["snapshot_dir"]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corpus", required=True, help="case library JSONL")
    ap.add_argument("--verifier", default=CFG["step3_assertion"].get("verifier_run"),
                    help="verifier records, relative to data/outputs/step2 or absolute")
    ap.add_argument("--schedule", default=f"{snap}/{CFG['v1']['schedule_csv']}")
    ap.add_argument("--topic-phrases", default=f"{snap}/{CFG['v1']['topic_phrases']}")
    ap.add_argument("--topic-cuis", default=S4["topic_cui_file"])
    ap.add_argument("--relations", default=S4["relations_file"])
    ap.add_argument("--synonyms", default="data/outputs/step4/topic_synonym_phrases.json")
    ap.add_argument("--out", required=True, help="new output directory")
    args = ap.parse_args()

    cov.TOPIC_KEYWORDS = cov._load_topic_keywords(path_arg(args.topic_phrases))
    for sid, adds in (CFG["step3_assertion"].get("topic_phrase_additions") or {}).items():   # same additions as Step 3
        if sid in cov.TOPIC_KEYWORDS:
            tc = cov.TOPIC_KEYWORDS[sid]
            tc["phrases"] = list(tc["phrases"]) + [p for p in adds if p not in tc["phrases"]]
    cases = [json.loads(line) for line in path_arg(args.corpus).open() if line.strip()]
    ver = s3.load_verifier(args.verifier)
    pc = json.loads(path_arg(args.topic_cuis).read_text())
    phrase_cui = {p: v.get("cui") for p, v in pc["phrases"].items()}
    syn_p = path_arg(args.synonyms)
    syn = json.loads(syn_p.read_text()) if syn_p.exists() else {}
    topics = eligible_topics(path_arg(args.schedule))

    assign = compare(cases, topics, ver, phrase_cui, syn, path_arg(args.relations))
    out = path_arg(args.out)
    out.mkdir(parents=True, exist_ok=False)   # never overwrite an earlier comparison
    for m, a in assign.items():
        with (out / f"assignments_{m}.jsonl").open("w") as f:
            for r in a.values():
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    summary = {"cases": len(cases), "umls_release": pc.get("umls_release"),
               "strategies": summarize(assign, [t["sid"] for t in topics])}
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
