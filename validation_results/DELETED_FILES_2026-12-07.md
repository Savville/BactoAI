# Deleted working files — 2026-12-07

Disk was at 100% (4.3 GB free). These working files were deleted. None are
tracked in git; the evidence they produced is kept, and each is re-creatable.
This manifest records what each set was and what it contributed.

| Path | Size | What it was | Why it can go |
|---|---:|---|---|
| `data/bvbrc_genomes/` | 4,494 MB | 3,419 BV-BRC FASTA genomes (cefotaxime/ciprofloxacin/meropenem) | Used for the **withdrawn** combined-cefotaxime v4 run and the in-corpus BV-BRC benchmark, both already summarised in `validation_results/bvbrc_validation_summary_*.json` and `corrected_metrics.json`. BV-BRC is **not** in the v5 brief's external-test list. Re-downloadable with `scripts/download_bvbrc_genomes.py`. Contribution recorded in `DATASET_ORGANISMS_AND_AMR_ACQUISITION_STRATEGY.md` and `deliverables/KU_IvE_Validation_Answers.md`. |
| `data/train_genomes/` | 1,862 MB | 388 FASTA, the old random-split training convenience copy | Legacy duplicate: every accession is present in `data/genomes/`. The v5 freeze reconstructs the split from `data/genomes/` (`scripts/regenerate_test_predictions.py`). |
| `data/genomes/` extras | ~850 MB | 173 FASTA whose accessions appear in **no** metadata file, manifest or enrichment table | Verified unreferenced against the 1,673 audited accessions, the 248 new-batch accessions and the enrichment table. |
| `.venv-wsl/` | 13 MB | WSL virtualenv | WSL is not installed; unused. |
| `bactoai_retrained_artifacts/data/models_v4/` | 73 MB | Model/transformer copies from the undeployed Colab retrain | Duplicates of `data/models_v4/`; the retrained models were never deployed. The metadata CSVs (the source for the new-batch provenance table) are **kept**. |
| `_archive/` | 1 MB | Superseded docs and duplicate deliverables | Gitignored; superseded material, index in `DOCUMENT_HISTORY.md`. |
| `*/__pycache__/` | <1 MB | Python bytecode caches | Regenerated on import. |

**Kept deliberately:**

- `data/genomes/` (the audited 1,524 + 248 new-batch genomes) — needed for the freeze and v5.
- `data/test_genomes/` (638 MB) — still read by `scripts/amrfinder_baseline.py`; delete only together with repointing that script.
- `.venv/` — required to run the pipeline.
- `bactoai/node_modules/` (350 MB) — website dependencies; reinstallable with `bun install`.
- `.git/` (1.3 GB) — history.

Re-create any of these with the scripts in `scripts/`; the audited evidence in
`validation_results/` is unaffected.
