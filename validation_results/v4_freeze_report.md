# v4 Freeze Report

**Date:** 2026-12-03
**Frozen commit:** `2a01ec45c0d36588256b0249017899ffada47301` (`cdie/reproducible-evidence-2026-11-08`)
**Tag:** `v4-frozen` (`v4 model as audited 2026-11`)
**Manifest:** [`v4_hash_manifest.txt`](v4_hash_manifest.txt) — SHA-256 `834d2fc17fc1d689b1598035de9b3d50a3a4695e8aa3d75ea8d1f07093307e51`

---

## 1. What was frozen

The deployed v4 prediction assets, the audited labels/splits/predictions, and the
reproduction chain that regenerates them.

| Group | Files | Location |
|---|---:|---|
| Model ensembles (5 seeds x 3 drugs) | 15 | `data/models_v4/model_*_model*.joblib` |
| Calibration scores | 3 | `data/models_v4/calibration_scores_*.npy` |
| Centroids | 3 | `data/models_v4/centroid_*.npy` |
| Training summaries | 3 | `data/models_v4/summary_*.json` |
| Vectorisers + selectors | 6 | `data/transformers_v4/` |
| Audited metadata | 3 | `data/metadata_{meropenem,ciprofloxacin,cefotaxime}.csv` |
| Test splits | 3 | `validation_results/test_split_*.csv` |
| Test predictions | 3 | `validation_results/test_predictions_*_v4.csv` |

**Manifest scope note.** The brief says "v4 consists of 21 files" and gives the
command `sha256sum data/models_v4/* data/metadata_*.csv validation_results/test_split_*.csv
validation_results/test_predictions_*_v4.csv`. Run literally, that glob covers
**35 files**, not 21: 24 in `data/models_v4/`, 5 matching `data/metadata_*.csv`,
3 splits and 3 prediction CSVs. Two of the five metadata files
(`metadata_bvbrc_cefotaxime.csv`, `metadata_combined_cefotaxime.csv`) are **not**
part of deployed v4 — the deployed models use only the three NCBI metadata files.
Both manifests are committed:

- `v4_hash_manifest.txt` — the brief's literal command (35 entries).
- `v4_hash_manifest_deployed.txt` — the deployable set (39 entries: models, transformers, 3 NCBI metadata, splits, predictions).

## 2. Live service

- **Hostname:** `https://bactoai-kt0q.onrender.com` — confirmed live, `GET /health`
  returned HTTP 200 with `{"database_ok":true,"models_loaded":true,"startup_error":null,"status":"ok"}`.
- **Render service id:** `srv-daob3gv40ujc73ejs44g`.
- **Commit:** the service does not expose its deployed commit, so the exact hash
  cannot be read from the API. What can be verified is that the **v4 model and
  transformer blobs are byte-identical between `origin/main` (`5080f56`) and the
  frozen commit** (`git diff 5080f56..2a01ec4 -- data/models_v4 data/transformers_v4`
  shows only `summary_cefotaxime.json`, a training-count correction, no weight
  change). The freeze is therefore valid whichever of those two commits Render is
  running. **Action:** confirm the deployed commit in the Render dashboard and
  record it here.

## 3. Package versions

| Package | Training pin (`requirements-ml.txt`) | Training version used | Runtime (this freeze) |
|---|---|---|---|
| scikit-learn | 1.7.2 | **1.7.2** (from the serialized estimator) | **1.8.0** |
| xgboost | 3.2.0 | **3.2.0** | 3.2.0 |
| lightgbm | **>=4.0.0 (unpinned)** | **4.6.0–4.7.0, unpinned** | 4.7.0 |
| numpy | 2.4.2 | 2.4.2 | 2.4.2 |
| joblib | 1.5.3 | 1.5.3 | 1.5.3 |
| pandas | 2.3.3 | 2.3.3 | 2.3.3 |
| scipy | 1.17.1 | 1.17.1 | 1.17.1 |
| biopython | 1.86 | 1.86 | 1.86 |

**Finding:** the saved estimators unpickle from scikit-learn 1.7.2 while the
runtime is 1.8.0. Every load emits `InconsistentVersionWarning`. Predictions are
unaffected at the recorded tolerance (below), but the mismatch should be closed by
pinning the runtime to 1.7.2 or retraining under 1.8.0.

**LightGBM:** the pickled booster carries no version field (`booster_` is `None`;
the raw bytes hold only the tree-format `version=v4`), so the exact version is not
recoverable from the model files. The pin has been `>=4.0.0` since Aug 2026 and v4
was trained 2026-07-23, after 4.7.0 (2026-07-18) and 4.6.0 (2025-02-15). **Recorded
as 4.6.0–4.7.0, unpinned.** Pin it and retrain to make it exact.

## 4. Reproduction results

Commands (run from the repository root, in order), full output and exit codes in
[`v4_freeze_script_logs.txt`](v4_freeze_script_logs.txt):

```
python scripts/regenerate_test_predictions.py --workers 8
python scripts/verify_regenerated_predictions.py
python scripts/check_live_prediction_consistency.py
```

| Script | Exit | Result |
|---|---:|---|
| `regenerate_test_predictions.py` | 0 | meropenem AUC 0.942063, ciprofloxacin 0.877299, cefotaxime 0.872288; n = 124 / 143 / 145 |
| `verify_regenerated_predictions.py` | 0 | `ALL_DRUGS_PASS: true`; max calibration-score difference 4.99e-07 |
| `check_live_prediction_consistency.py` | 0 | `ALL_DRUGS_MATCH: true`; max probability difference 4.70e-07; 0 label mismatches |

**Reproducibility:** the regenerated `test_predictions_*_v4.csv`, `test_split_*.csv`
and `regenerated_predictions_manifest.json` are **byte-identical** to the
previously committed copies (verified with `cmp` against a pre-run backup). The
largest absolute prediction difference is 4.70e-07, well under the 1e-6 threshold
in the brief.

**Live-versus-offline:** the live prediction code path
(`bactoai.models.prediction.predict_single_antibiotic`) reproduces the frozen CSVs
to 4.70e-07 with zero label or confidence mismatches. The Render HTTP service
itself was not probed for prediction equivalence because no API key is held; only
its `/health` status was confirmed.

## 5. Archive

Stored outside the working repository, read-only, with SHA-256 beside them
(`SHA256SUMS.txt`):

| Archive | Contents | SHA-256 |
|---|---|---|
| `C:\Users\User\Documents\RESEARCH\v4-frozen\bactoai_models_v4.zip` | `data/models_v4/` | `e9c7627def1e6b91fe8a34593f1ef3623252c96301f5540c92eb63ca2673c279` |
| `C:\Users\User\Documents\RESEARCH\v4-frozen\bactoai_v4_deployable.zip` | models + transformers + 3 NCBI metadata | `66e17d82612854b30a7495208c761704eee04c9fe2c3d753dbeb833147b95518` |

## 6. Deviations and hazards

1. **Git LFS must not be committed.** `.gitattributes` (untracked) routes
   `*.joblib`, `*.npy`, `*.ubj` through Git LFS, but no files are actually in LFS
   (`git lfs ls-files` is empty). The `M` flags on model files are clean-filter
   artefacts — disk SHA-256 equals index SHA-256. Committing `.gitattributes` or
   `git add -A` would stage 132-byte pointers, and the Dockerfile has no
   `git lfs pull`, so Render would load pointers and fail. A converted tree is
   sitting in `stash@{0}`; do not pop it.
2. **`.gitignore` blocks v5 outputs.** `DOCS/` (line 35) ignores
   `docs/api_v5.md` and `docs/model_card_v5.md`; `data/*.csv` (line 58) ignores new
   metadata CSVs. Both must be fixed before tasks J and K.
3. **Unstaged working tree.** 27 tracked files are deleted in the working tree
   (0-byte placeholder docs and scripts retired to a temp archive) and
   `bactoai_pipeline.py`, `bactoai_features.py`, `prediction.py` carry uncommitted
   fast-k-mer work. None of this is in the freeze commit; the freeze is defined by
   the hashes above.
4. **Brief ambiguity:** "21 files" vs the 35-file glob — see section 1.

## 7. Done criteria

- [x] `v4_freeze_report.md` exists
- [x] All three scripts pass (exit 0)
- [x] Manifest committed
- [x] Archive stored outside the repository with SHA-256
- [x] Tag `v4-frozen` created and pushed
- [ ] Deployed Render commit hash confirmed in the dashboard
