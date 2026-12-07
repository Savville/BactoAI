# Development Target: Kenya NCBI Enrichment, Retraining, and Low-VME Commands

**Target:**
1. Pull Kenyan and East African isolates with AST data from NCBI Pathogen Detection.
2. Merge with existing metadata cleanly (no train/test leakage or duplicate accessions).
3. Retrain the v4 deep ensembles with cost-sensitive weighting to reduce Very Major Errors (VME).
4. Evaluate VME/ME across thresholds and verify all metrics from saved prediction CSVs.

Run all commands from the repository root (`c:\Users\User\Documents\RESEARCH\Bacto_AI`) in PowerShell.

---

## Step 1 — Check current VME/ME trade-off on existing models (zero data changes)

See what thresholds already reduce VME below 10% on the current holdout CSVs:

```powershell
.venv\Scripts\python.exe development_target/vme_threshold_sweep.py
```

---

## Step 2 — Pull Kenyan & East African isolates from NCBI (BigQuery + Datasets API)

Prerequisite: `credentials.json` (GCP service account for project `bacto-ai`) in the repository root.

### 2a. Dry-run to inspect available Kenyan/East African isolates and overlap with existing training data

```powershell
.venv\Scripts\python.exe scripts/enrich_kenya_genomes.py --dry-run --limit 5000
```

### 2b. Download new Kenyan/East African genome FASTAs and save enrichment metadata

Downloads FASTAs into `data/enrichment_kenya/` and writes `data/enrichment_kenya/enrichment_metadata.csv`:

```powershell
.venv\Scripts\python.exe scripts/enrich_kenya_genomes.py --download --report --limit 5000 --workers 4
```

### 2c. Pull additional NCBI BigQuery AST enrichment & geographic resistance priors

Writes new files to `data/bigquery_output/` without modifying existing metadata:

```powershell
.venv\Scripts\python.exe scripts/ncbi_bigquery.py --all --country Kenya --limit 5000
```

Or per antibiotic:

```powershell
.venv\Scripts\python.exe scripts/ncbi_bigquery.py --ast-enrich --antibiotic meropenem --limit 2000
.venv\Scripts\python.exe scripts/ncbi_bigquery.py --ast-enrich --antibiotic ciprofloxacin --limit 2000
.venv\Scripts\python.exe scripts/ncbi_bigquery.py --ast-enrich --antibiotic cefotaxime --limit 2000
```

---

## Step 3 — Stage genomes, deduplicate, and check for train/test overlap

### 3a. Copy downloaded Kenyan FASTAs into `data/genomes/` (do not overwrite existing files)

```powershell
Copy-Item -Path "data\enrichment_kenya\*.fna*" -Destination "data\genomes\" -ErrorAction SilentlyContinue
```

### 3b. Merge `data/enrichment_kenya/enrichment_metadata.csv` into `data/metadata_{drug}.csv`

Before retraining, merge the new Kenyan rows per drug (`meropenem`, `ciprofloxacin`, `cefotaxime`), deduplicating on `asm_acc` and keeping only `resistant` / `susceptible` binary labels:

```powershell
.venv\Scripts\python.exe -c "
import pandas as pd
enrich = pd.read_csv('data/enrichment_kenya/enrichment_metadata.csv')
for ab in ['meropenem', 'ciprofloxacin', 'cefotaxime']:
    base_path = f'data/metadata_{ab}.csv'
    base = pd.read_csv(base_path)
    sub = enrich[enrich['ab'].str.lower() == ab].copy()
    if sub.empty:
        print(f'{ab}: 0 new rows')
        continue
    sub['antibiotic'] = ab
    sub['resistant'] = sub['pheno'].str.lower().isin(['r', 'resistant']).astype(int)
    merged = pd.concat([base, sub], ignore_index=True).drop_duplicates(subset=['asm_acc'], keep='first')
    merged.to_csv(base_path, index=False)
    print(f'{ab}: {len(base)} -> {len(merged)} rows')
"
```

### 3c. Audit genome folder overlap and train/test duplicates

```powershell
.venv\Scripts\python.exe scripts/check_genome_overlap.py
.venv\Scripts\python.exe scripts/audit_train_test_duplicates.py
```

---

## Step 4 — Retrain with low-VME settings

Before running `--train`, update `bactoai_pipeline.py` inside `train_deep_ensemble()` to penalise False Negatives (missed resistance):
- `xgb.XGBClassifier(..., scale_pos_weight=3)`
- `RandomForestClassifier(..., class_weight={0: 1, 1: 3})`

Then retrain all three antibiotics (or one at a time):

```powershell
.venv\Scripts\python.exe bactoai_pipeline.py --train
```

Or per antibiotic:

```powershell
.venv\Scripts\python.exe bactoai_pipeline.py --train --antibiotic meropenem
.venv\Scripts\python.exe bactoai_pipeline.py --train --antibiotic ciprofloxacin
.venv\Scripts\python.exe bactoai_pipeline.py --train --antibiotic cefotaxime
```

*(Note: verify `bactoai_pipeline.py` vs `bactoai_pipeline_v4.py` — `bactoai_pipeline.py` is the active v4 pipeline in this repository.)*

---

## Step 5 — Regenerate test-split CSVs, verify metrics, and tune operating threshold for VME < 10%

### 5a. Regenerate deterministic test-split prediction CSVs and verify integrity

```powershell
.venv\Scripts\python.exe scripts/regenerate_test_predictions.py
.venv\Scripts\python.exe scripts/verify_regenerated_predictions.py
```

### 5b. Sweep decision thresholds to verify VME < 10%

```powershell
.venv\Scripts\python.exe development_target/vme_threshold_sweep.py
```

### 5c. Check live prediction consistency and rebuild genome manifest

```powershell
.venv\Scripts\python.exe scripts/check_live_prediction_consistency.py
.venv\Scripts\python.exe scripts/build_genome_manifest.py
```

---

## Step 6 — Optional: AMRFinderPlus baseline & feature enrichment (WSL)

For mechanism-level gene and QRDR mutation features (*gyrA*, *parC*, *blaCTX-M*, *blaNDM*, *blaKPC*):

```bash
bash scripts/wsl_install_amrfinder.sh
python3 scripts/amrfinder_baseline.py
```
