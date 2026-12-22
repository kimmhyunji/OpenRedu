# OpenRedu: Open Radiology Education through an AI-Native Multi-Agent Framework for Building a Source-Traceable, Curriculum-Indexed Case Library

OpenRedu searches PubMed Central (PMC) for open-access radiology case reports, takes each radiologic figure as one case, extracts the finding and diagnosis that the article states for that figure, checks them against the source text with an independent verifier, and writes a case library in which every case links back to its source article. Cases can then be linked to the topics of a curriculum you supply.

This is the code of the article of the same title. The repository does not distribute article text, figure images or the assembled case library; you build the library yourself from PMC. It includes figure identifiers and recorded QC exclusion decisions for the article’s 1,138 removals (`docs/quality_control_removals.md`).

## What this repository covers

This repository holds the core code of the three agents (curation, mapping, tracking), with their prompts, model settings, dictionaries and processing rules, and the records of how the article's library was built. The web platform described in the article is a separate service: its web viewer, backend and accounts, and the assembled case library it serves, are not in this repository. The tracking agent's topic-state and topic-suggestion code is included; the viewer rules for viewing records and finding flashcards are described in `docs/tracking_and_flashcard_methods.md`. `docs/data_layout.md` lists the inputs you supply and the files each stage writes.

The commands below build a new library from PMC; they do not reproduce the article's library or its counts. Topic links identical to the article's need the original APDR curriculum files and topic phrase lists (not distributed) and UMLS access (a UMLS license) for the synonym step. `examples/` uses invented data to show the formats and run the code; it does not reproduce the article's counts.

## What you get

`data/library/library/cases.jsonl`, one JSON record per figure, with:

- `case_id` (PMCID + figure), `pmcid`, `source_url`, `article_title`, `journal`, `pub_date`, `license`
- `figure_label`, `figure_caption`, `image_paths` (figure files downloaded to `data/images/`)
- `modality`, `anatomy`, `finding`, `diagnosis`, `diagnosis_normalized`, `laterality`, `demographics`
- `verifier`: the independent verifier's judgments of category, finding, laterality and diagnosis

`manifest.json` in the same folder gives the counts, and `excluded.csv` lists the cases removed by the verifier or by the final image check. With a curriculum, `data/library/links/assignments.jsonl` holds the case–topic links (`keep: true`).

Only articles under the six Creative Commons licenses listed in `src/openredu/config.py` (`ALLOWED_LICENSES`) are kept. Each figure keeps its article's license; follow it, including attribution, if you share cases.

## Setup

Python 3.10 or later.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pip install -e .
cp .env.example .env        # then fill in the values
python -m pytest -q         # offline tests; no network, no keys
```

`.env` needs:

- `ENTREZ_EMAIL` and `ENTREZ_API_KEY` for the NCBI E-utilities (free)
- AWS credentials with Amazon Bedrock access in `AWS_REGION` (default `us-east-1`) to the models listed in `docs/models_and_inference_settings.md` (Claude Haiku 4.5, Mistral Large 3, Claude Sonnet 4.6, Amazon Nova Pro)
- `UMLS_API_KEY` for the UMLS step of diagnosis standardization and for UMLS synonyms (needs a UMLS license; without it that step is skipped)

## Build a library

Settings are in the `build` section of `config/pipeline.yaml`: the publication-date window, the categories to search (all 23 by default; queries in `docs/data/retrieval/queries.json`), and the output folder.

```bash
python pipeline/build_library.py search      # PMC search per category -> candidate articles
python pipeline/build_library.py extract     # figures, caption classification, finding/diagnosis extraction (Bedrock)
python pipeline/build_library.py assemble    # one record per figure, open licenses, article eligibility screening
python pipeline/build_library.py verify      # independent verifier (Bedrock); rerun to retry failed calls
python pipeline/build_library.py finalize    # remove cases whose category or finding the verifier judged not_supported
```

`extract` and `verify` can be stopped and restarted. Extraction skips terminal figure IDs, resumes unfinished checkpoints and revisits the requested articles to discover remaining figures; failed cases remain retryable. An extracted checkpoint resumes at mapping without repeating extraction. Verification skips cases with successful results. To try a small run first, use `extract --category CXR --limit 20`. As a guide, an update run of 1,431 candidate articles (891 cases in the end) took about 7.3 hours and about US$9 in model calls.

`assemble` keeps articles whose article-type label is listed in `step1_article_type.include_tiers` of `config/pipeline.yaml`. By default these are publisher-designated case reports, publisher-designated case reports carrying a flag (for example, a pictorial or study-design title), and possible case reports identified by headings, PubMed type or title (`pipeline/step1_label_article_types.py`).

`verify` checks the extracted fields against the source text only: the figure caption and the sentences citing the figure, with the title, keywords and abstract as context for the article-level diagnosis. The verifier does not inspect image pixels. `finalize` excludes a case when the verifier judged its category (`classification`) or its finding `not_supported` (`corpus_exclusion_fields` in `config/pipeline.yaml`): the text contradicts the extracted value, or the value belongs to a different figure, examination, modality, tracer or time point. A field judged `unclear` (not mentioned in the text) is not a reason for exclusion. See `docs/classification_extraction_verification.md`.

Image files are checked in a separate step. `assemble` excludes missing or undecodable images and records them in `assemble_image_excluded.jsonl`; `finalize` checks the image files again and records exclusions in `library/excluded.csv`. This check confirms that each image file exists and can be decoded. Restore or re-download excluded images and rerun these stages before including them. Downloads support WebP and are published only after the complete image can be decoded.

## Add newly published articles

Use the same commands with a new window. In the `build` section, set `date_filter` (for example `2026/10/20:2027/03/31[PDAT]`) and a new `out_dir` and `verifier_run_id`, and list the earlier library in `skip_articles_in` (for example `data/library/library/cases.jsonl`) so that articles already in it are skipped. Then run `search`, `extract`, `assemble`, `verify` and `finalize` again. The earlier library is not changed.

## Link cases to a curriculum (optional)

Put your curriculum topic table and topic phrase lists where `docs/data_layout.md` describes; `examples/fake_curriculum/` shows the formats with invented topics. Then:

```bash
python pipeline/build_library.py link          # phrase matching with diagnostic-status and depiction rules
python pipeline/build_library.py synonyms     # optional: UMLS synonyms of your topic phrases (UMLS_API_KEY)
python pipeline/build_library.py link --umls   # also match those synonyms
```

Custom curricula do not inherit the paper’s APDR row-specific technique gates. To require a technique for a topic, supply a JSON file mapping your topic IDs to allowed terms, e.g. `{"apdr_sched_0045": ["PET", "FDG", "SUV"]}`, and run `link --technique-terms path/to/terms.json`. At least one listed term must occur in the figure evidence. See `docs/data_layout.md` for using the paper’s APDR profile with its original curriculum.

A candidate link needs a topic phrase (with `--umls`, also a UMLS synonym) in the diagnosis or finding, a compatible division and modality, and, for pediatric topics, age 18 years or younger or explicit pediatric wording when age is missing. With the default settings (`step3_assertion` in `config/pipeline.yaml`), a candidate is linked when the matched condition is confirmed, a complication, or suspected (`include_suspected: true`) and passes the depiction rule. Conditions that are ruled out or resolved, listed only as a differential, or mentioned only as history are not linked. Status and depiction come from the verifier's condition list when the topic phrase aligns with a listed condition, and otherwise from cues in the same clause; explicit negation at every matching occurrence overrides the verifier. A condition the verifier marks as not depicted is removed only when the case-level judgment is also not shown. The rules are in `pipeline/step3_assertion_matching.py`.

Each link carries `match_strength`; a link is weak when the topic phrase matched only as a single word in the finding. To list the cases with at least one non-weak link (the default learning list):

```bash
python pipeline/default_learning_list.py --links data/library/links/assignments.jsonl \
    --coverage data/library/links/v1_rule/curriculum_mapping/apdr_schedule_coverage.json
```

## Where things are

```
pipeline/build_library.py   build a library (commands above)
src/openredu/               agents: curation (retrieval, classification, extraction, verification),
                            mapping (standardization, topic matching), tracking
prompts/                    extraction prompts (one per category), self-check, figure-scope rule, verifier
config/                     pipeline.yaml, model settings, caption dictionaries, normalization maps
docs/                       model settings, prompt texts, retrieval queries and counts, data layout
examples/, tests/           invented inputs, an offline example and offline tests
```

`python examples/run_offline_example.py` runs five invented cases through the caption rules, a stub verifier and topic matching without keys.

To check how the library in the article was built (its stage scripts, retrieval records and quality-control removals), see `docs/paper_reproducibility.md`. The same file describes a separate update run that is not part of the article's study.

Quality control removed 1,138 figure-level cases, reported in four categories in Supplementary Table S1 of the article: ineligible figure type, modality, or collection category (941); nonhuman subject (157); original image file unavailable (19); and unusable extraction (21). Quality control combined automated checks, manual review, and user-reported issues identified through the web platform. To validate all 1,138 QC decisions and reproduce the four Table S1 counts without private inputs or model calls:

```bash
python pipeline/replay_qc_exclusions.py
```

The output key `jms_table_s1` gives the four Table S1 counts. The ledger keeps five detailed groups (`table_s2_group` in the CSV and `table_s2` in the output; the names come from an earlier table numbering and are kept for compatibility), and `docs/quality_control_removals.md` separates manual review, automated checks and user reports within them. The case ledger preserves both the original reason codes and retrospective group categorization where detailed reasons were not retained. The command can also apply the recorded exclusions to a supplied extraction universe; see `docs/quality_control_removals.md`.

## License

Code: MIT (`LICENSE`). Articles and figures retrieved from PMC remain under their own licenses.
