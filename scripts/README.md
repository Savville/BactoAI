# Scripts

This folder contains the **active** scripts used to acquire data, train/validate the models, reproduce the reported metrics, and monitor the deployed system.

Historical and one-off scripts were moved out on **26 November 2026** to:

`C:\Users\User\AppData\Local\Temp\opencode\bactoai_scripts_archive_2026-11-26`

They are preserved there for audit history. See the archive `README.md` for why each was retired.

---

## Reproduce the reported results

Run these from the repository root, in this order:

```bash
python scripts/regenerate_test_predictions.py --workers 8
python scripts/verify_regenerated_predictions.py
python scripts/check_live_prediction_consistency.py
python scripts/build_genome_manifest.py
python scripts/audit_label_provenance.py
```

| Script | What it does | Output |
|:---|:---|:---|
| `regenerate_test_predictions.py` | Rebuilds the exact 25% test split and runs the deployed five-model ensembles | `validation_results/test_split_*.csv`, `test_predictions_*.csv`, `regenerated_predictions_manifest.json` |
| `verify_regenerated_predictions.py` | Recomputes every metric from the CSVs only, and checks the live-rule columns | `validation_results/regenerated_predictions_verification.json` |
| `check_live_prediction_consistency.py` | Runs the live `predict_single_antibiotic()` path on test isolates and compares with the CSVs | `validation_results/live_predict_consistency_check.json` |
| `build_genome_manifest.py` | Records the exact assembly accession/version, file size and SHA256 | `validation_results/all_metadata_genome_manifest.csv`, `test_genome_manifest.csv` |
| `audit_label_provenance.py` | Audits NCBI vs BV-BRC labels, I/ND/DD/NS handling and Kenyan split assignments | `validation_results/label_provenance_audit.json` |

Expected status: `ALL_DRUGS_PASS: true` and `ALL_DRUGS_MATCH: true`.

---

## Data acquisition and model development

| Script | Purpose |
|:---|:---|
| `ncbi_bigquery.py` | Queries NCBI Pathogen Detection via BigQuery for geographic and AST data |
| `download_bvbrc_genomes.py` | Downloads BV-BRC genome FASTA files via the public REST API |
| `build_bvbrc_metadata.py` | Converts `BVBRC_genome_amr.csv` into pipeline-ready metadata; applies EUCAST v14.0 disk breakpoints |
| `validate_bvbrc.py` | Runs the cefotaxime model against the BV-BRC benchmark and reports AUC/sensitivity/specificity |
| `enrich_kenya_genomes.py` | Kenya/East Africa genome enrichment pipeline for future retraining |
| `audit_kenya_data_sources.py` | Audits public sources for Kenyan/East African genomes with linked AST |

---

## Baseline, operations and setup

| Script | Purpose |
|:---|:---|
| `amrfinder_baseline.py` | AMRFinderPlus rule-based baseline comparison (planned; requires AMRFinderPlus) |
| `monitor_model_drift.py` | Reads lab-confirmed feedback from Supabase and compares live accuracy with the training baseline |
| `wsl_install_amrfinder.sh` | WSL setup helper for AMRFinderPlus |

---

## Rules for adding scripts here

1. If a script produces a number that appears in a report, it belongs here and must be referenced in `REPRODUCIBILITY_GUIDE.md`.
2. One-off explorations, document fillers, and superseded metric scripts should go to the archive, not this folder.
3. Scripts that rewrite model artifacts (`joblib`) need explicit review before being run; re-saving changes hashes and breaks reproducibility.
4. Do not add scripts that read `threshold_audit_*.json` as a source of truth. That split is known to overlap training.
