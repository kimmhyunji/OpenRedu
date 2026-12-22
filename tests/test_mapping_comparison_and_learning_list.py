"""Offline tests for the mapping strategy comparison and the default learning list (invented data)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
import compare_mapping_strategies as cmp  # noqa: E402
import default_learning_list as dll  # noqa: E402


def case(cid, modality, diagnosis, cuis=()):
    return {"case_id": cid, "pmcid": cid.split("_")[0], "modality": modality, "diagnosis": diagnosis,
            "finding": "", "diagnosis_cuis": list(cuis), "demographics": {"age": 40}}


def test_five_strategies_differ_only_in_the_concept_match(tmp_path, monkeypatch):
    monkeypatch.setattr(cmp.cov, "TOPIC_KEYWORDS", {"t1": {"phrases": ["pneumothorax"]}})
    relations = tmp_path / "relations.json"
    relations.write_text(json.dumps({"C1": [{"related_cui": "C2", "label": "PAR"}]}))
    cases = [
        case("PMC1_F1", "CT_CHEST", "pneumothorax", ["C1"]),   # phrase and identifier
        case("PMC2_F1", "CT_CHEST", "collapsed lung"),          # UMLS synonym only
        case("PMC3_F1", "CT_CHEST", "hemopneumothorax", ["C2"]),  # descendant phrase and descendant identifier
        case("PMC4_F1", "CT_CHEST", "no pneumothorax"),         # ruled out: candidate, not retained
        case("PMC5_F1", "MRI_BRAIN", "pneumothorax"),           # outside the division
    ]
    topics = [{"sid": "t1", "division": "Chest", "keyword": "Pneumothorax", "phrases": ["pneumothorax"]}]
    syn = {"t1": {"umls_synonyms": ["collapsed lung"], "umls_narrower": ["hemopneumothorax"]}}
    assign = cmp.compare(cases, topics, {}, {"pneumothorax": "C1"}, syn, relations)
    kept = {m: sorted(k[0] for k, r in a.items() if r["keep"]) for m, a in assign.items()}
    assert kept == {
        "L": ["PMC1_F1"],
        "S": ["PMC1_F1", "PMC2_F1"],
        "SN": ["PMC1_F1", "PMC2_F1", "PMC3_F1"],
        "U": ["PMC1_F1"],
        "H": ["PMC1_F1", "PMC3_F1"],
    }
    assert ("PMC4_F1", "t1") in assign["L"] and not assign["L"][("PMC4_F1", "t1")]["keep"]
    assert all(("PMC5_F1", "t1") not in a for a in assign.values())
    s = cmp.summarize(assign, ["t1", "t2"])
    assert s["S"]["retained_links"] == 2 and s["S"]["linked_cases"] == 2
    assert s["S"]["represented_topics"] == 1 and s["S"]["eligible_topics"] == 2
    assert s["S"]["median_cases_per_eligible_topic"] == 1


def test_default_learning_list_keeps_cases_with_a_nonweak_link(tmp_path):
    links = [
        {"case_id": "A", "schedule_entry_id": "t1", "match_strength": "weak", "keep": True},
        {"case_id": "A", "schedule_entry_id": "t2", "match_strength": "strong", "keep": True},
        {"case_id": "B", "schedule_entry_id": "t3", "match_strength": "weak", "keep": True},
        {"case_id": "C", "schedule_entry_id": "t2", "match_strength": "moderate", "keep": True},
        {"case_id": "D", "schedule_entry_id": "t4", "match_strength": "strong", "keep": False},
    ]
    cases, summary = dll.default_learning_list(links)
    assert sorted(cases) == ["A", "C"]
    assert summary == {"links": 4, "linked_cases": 3, "default_learning_list_cases": 2, "nonweak_links": 2,
                       "represented_topics": 1, "weak_only_linked_cases": 1}
    cov = tmp_path / "coverage.json"
    cov.write_text(json.dumps({"topics": [{"status": "eligible"}, {"status": "excluded"}, {"status": "eligible"}]}))
    assert dll.eligible_topic_count(cov) == 2
