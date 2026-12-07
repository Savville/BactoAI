# Development Considerations — AMR Model Improvement

**Last updated:** 2026-11-26  
**Relates to:** KU IvE review findings; NPHL submission preparation

---

## Background: Very Major Errors (VMEs)

A Very Major Error (VME) is a resistant isolate predicted susceptible (False Negative). It is the most dangerous error class in clinical AMR prediction — the patient receives an antibiotic the pathogen can resist.

**Current VME rates (v4 holdout, threshold = 0.50):**

| Drug | VME rate | Count | 95% CI (Wilson) |
|:--|--:|:--|:--|
| Meropenem | 8.6% | 6 / 70 R missed | [4.0%, 17.5%] |
| Ciprofloxacin | **20.0%** | **14 / 70 R missed** | [12.3%, 30.8%] |
| Cefotaxime | 16.9% | 12 / 71 R missed | [9.9%, 27.3%] |

> **Note on statistical power:** 70–71 resistant isolates in the test set gives wide CIs. The true VME rate for ciprofloxacin is somewhere between ~12% and ~31%; we cannot pin it more precisely without a larger test set.

---

## Lever 1 — Threshold adjustment (immediate, no new data)

VME is partly a threshold problem. Lowering the decision cutoff from 0.50 makes the model more aggressive at calling R, reducing FNs at the cost of more FPs (Major Errors).

Run the included threshold sweep script:

```powershell
.venv\Scripts\python.exe development_target/vme_threshold_sweep.py
```

### Clinical decision context

EUCAST and CLSI accept asymmetric thresholds for clinical decision support when missing resistance causes greater patient harm than over-treatment. For meropenem (last-resort carbapenem), keeping VME low is critical.

**Recommended approach before NPHL:** Choose a threshold per drug that keeps VME below 10%, report both the threshold and the resulting ME, and state the rationale explicitly in the submission.

---

## Lever 2 — More training data (Kenyan and East African NCBI isolates)

VMEs occur because the model never learned the resistance mechanism of the missed isolates — either the mechanism is under-represented in training or absent from the k-mer feature space.

### 2a. Expand the training corpus from NCBI BigQuery

`scripts/ncbi_bigquery.py` and `scripts/enrich_kenya_genomes.py` query NCBI Pathogen Detection (`ncbi-pathogen-detect.pdbrowser.isolates`). As recorded in `deliverables/KU_IvE_Validation_Answers.md` (Q28):

| Region | Genomes with AST |
|:--|--:|
| Kenya | 8,462 |
| East Africa (5 countries) | 17,173 |
| All Africa (13 countries) | 33,483 |

**Data needed to get VME < 10% reliably:**
- Minimum ~500 resistant isolates per drug in training (currently ~300)
- Minimum ~150 resistant isolates in the test set (currently ~70) for the VME estimate to have tighter CIs

### 2b. Stratify by resistance mechanism

Current training mixes all mechanisms together. Group training isolates by mechanism (using AMRFinderPlus output), ensure each mechanism has representatives in both train and test, and report per-mechanism VME.

### 2c. Label harmonisation

Re-run `parse_resistance` on all MIC/zone values with a single locked EUCAST edition (v14.0). Do not mix disk diffusion and MIC breakpoints without explicit method separation.

---

## Lever 3 — Cost-sensitive learning

Tell the model that missing a resistant isolate is worse than a false alarm.

In `bactoai_pipeline.py` (when building the XGBoost and Random Forest estimators inside `train_deep_ensemble`):
- Set `scale_pos_weight=3` (or tune 2–5) on `xgb.XGBClassifier(...)` to penalise missed resistant isolates 3x heavier than false positives.
- Set `class_weight={0: 1, 1: 3}` on `RandomForestClassifier(...)`.

---

## Lever 4 — Richer resistance features

The current 18 AMR-marker proxies (`KNOWN_AMR_SIGNATURES` in `bactoai_pipeline.py`) are 6-mer proxies for gene presence, not full gene or mutation detection.

- Run NCBI AMRFinderPlus (`scripts/wsl_install_amrfinder.sh` and `scripts/amrfinder_baseline.py`) and add deterministic gene/mutation columns as features.
- For ciprofloxacin, QRDR point mutations (*gyrA* S83L/D87N, *parC*) matter more than gene presence alone.

---

## Lever 5 — External validation and prospective NPHL study

All current holdout results are from the same NCBI corpus as training (and BV-BRC is 100% in-corpus: 461/461 overlap). Only prospective validation at NPHL establishes real-world VME on Kenyan clinical isolates:
- 200–400 consecutive clinical isolates, minimum 100 resistant per drug
- Reference: broth microdilution (ISO 20776-1) under EUCAST v14.0
- Blinded predictions locked before lab AST results are accessed
- NACOSTI licence + institutional ethics clearance required
