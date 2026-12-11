# v5 Redesign Brief — Answers to the Six Questions (Section 4)

**Date:** 2026-12-07 (due 2026-12-02; late — see §7)
**Evidence convention:** `file:line`, commit hash, or log line. Anything not
verifiable from the repository is marked **unknown** and has an action.

---

## Q1. Which model version and test set produced the 27 Nov figures (~88%, VME 3–4%)?

**Answer: not reproducible from the audited artifacts. The likely source is a
pre-audit evaluation on a split that overlapped the training set.**

| Item           | Value                                                                                                  | Evidence                                                                                                                               |
| -------------- | ------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------- |
| Audited v4 AUC | 0.942 / 0.877 / 0.872                                                                                  | [corrected_metrics.json](corrected_metrics.json)                                                                                        |
| Audited v4 VME | **8.57% / 20.0% / 16.9%**                                                                        | [corrected_metrics.json](corrected_metrics.json)                                                                                        |
| "about 88%"    | ≈ ciprofloxacin AUC **0.877**; the partner brief itself says "AUC 0.94, 0.88 and 0.87"          | [PARTNER_SESSION_BRIEF_2026-11-26.md:11](../deliverables/PARTNER_SESSION_BRIEF_2026-11-26.md#L11)                                       |
| "VME 3–4%"    | ≈ **2.9%** in the superseded meropenem audit (n=125, fn=2/69) and **0.029** in `q24_ci` | [threshold_audit_20260912_165224.json](threshold_audit_20260912_165224.json), [q24_ci_20261030_070713.json](q24_ci_20261030_070713.json) |

Those two audits are **withdrawn**: their splits overlapped the training set
(92/125 and 103/140 rows) and gave inflated AUCs of 0.987 and 0.956.
[regenerated_metrics_ci.json](regenerated_metrics_ci.json) formally supersedes
them ("must not be used").

**Unknown:** the exact model version and test set used on the call. No file in the
repository contains "88%" as a claim or a 3–4% VME.


---

## Q2. Where did the new batch come from, how was each label obtained, and does it overlap the audited 1,673?

**Answer: it came from the NCBI pan-African enrichment (Step A), not BV-BRC. The
counts in the brief do not match what the pipeline actually produced.**

Provenance, as run:

- `scripts/enrich_kenya_genomes.py --download --report --africa` queried NCBI
  BigQuery (`ncbi-pathogen-detect.pdbrowser.isolates`, `AST_phenotypes`) for
  pan-African AST records and downloaded the genomes.
  ([scripts/enrich_kenya_genomes.py:67-79](../scripts/enrich_kenya_genomes.py#L67-L79))
- **BV-BRC contributed 0 records** — both the ciprofloxacin and meropenem queries
  failed (`[ERROR] taxon 562 offset 0: Expecting value...`), so the merge skipped
  them.
- Merge (notebook `cell-13`, [bactoai_kenya_retrain.ipynb](../development_target/bactoai_kenya_retrain.ipynb)):

| Drug          | Before | After |            New |
| ------------- | -----: | ----: | -------------: |
| Meropenem     |    600 |   848 | **+248** |
| Ciprofloxacin |    600 |   839 | **+239** |
| Cefotaxime    |    600 |   678 |  **+78** |

*New = accession×drug rows, not genomes. The unique genome count is 248.*

**565 is AST records, not genomes.** The BigQuery enrichment returned **565 AST
rows** — one per (genome, antibiotic) test — because a genome tested for several
drugs contributes several rows. Those 565 records map to **248 unique physical
genomes (assemblies)**, which is what the merge staged (`Staged 248 new FASTA files
into data/genomes/`). The meropenem set (248) is a superset of the ciprofloxacin
(239) and cefotaxime (78) sets. **The brief's 210 / 207 / 168 matches neither
figure.** Stored copies:
[bactoai_retrained_artifacts/data/metadata_*.csv](../bactoai_retrained_artifacts/data/metadata_meropenem.csv)
(848 / 839 / 678 rows).

**Label method:** NCBI Pathogen Detection AST phenotype (`r` / `s` / `i`),
**database-inferred**, with the project policy **`i` → resistant = 1`.** **The
method/breakpoint is not recoverable:** the source BigQuery table's
`AST_phenotypes` field contains only `phenotype` and `antibiotic` — no method,
breakpoint standard or year exists in the source (schema checked 2026-12-07).

**Accession list.** An accession list is the table of unique identifiers for each
isolate: the NCBI Pathogen Detection accession (`target_acc`, e.g. `PDT000107935.2`)
and the GenBank assembly accession (`asm_acc`, e.g. `GCA_016535115.2`), with the
metadata attached. The full per-isolate table is
**[new_batch_provenance_and_overlap.csv](new_batch_provenance_and_overlap.csv)** —
565 rows (248 unique genomes), one per new (accession, drug) pair, with
`target_acc`, `asm_acc`, species, phenotype, country, collection date, BioSample,
BioProject, label source, label method, genome presence, SHA-256 and verdict.

**Recovered locally (2026-12-07).** The empty `target_acc` and species fields were
filled by querying NCBI BigQuery for the 248 `asm_acc` values — all 248 were found,
with `target_acc`, species, collection date, geo location, BioSample and BioProject
([new_batch_ncbi_bigquery.csv](new_batch_ncbi_bigquery.csv)). The 248 genomes were
then downloaded from NCBI Datasets v2 for the hash check.

**Overlap with the audited 1,673** ([all_metadata_genome_manifest.csv](all_metadata_genome_manifest.csv)):

- **By `asm_acc`: 0 of 248.**
- **By `target_acc`: 0 of 248.**
- **By genome SHA-256: 0 of 248.** All 248 genomes were downloaded from NCBI
  Datasets v2 and hashed; none matches an audited genome hash.
- A separate small enrichment file (`data/enrichment_kenya/enrichment_metadata.csv`,
  7 unique accessions, 19 rows) also has **0** audited overlap; 2 of its accessions
  appear in the 248.

**Has this data been used to train or test a model?** **No — not in any deployed
model.** The deployed v4 models were trained on the NCBI-only 600-row metadata
(433 usable after dropping genomes without a readable FASTA):
[label_provenance_audit.json](label_provenance_audit.json) and
`data/models_v4/summary_*.json`. The enriched set was used only by the separate
Colab retrain experiment (`bactoai_retrained_artifacts/`), whose models were **never
deployed** and were scored on very small test sets (meropenem 26 R / 36 S,
ciprofloxacin 47 / 13, cefotaxime 16 / 4). v5 has not trained yet.

---

## Q3. Where does the website's 95% probability interval come from?

**Answer: it is the spread across the five ensemble seeds, presented as a 95%
interval. It is not a real uncertainty range — the brief is right.**

- Backend: `lower_bound = max(0, mean_prob − 1.96 × std)`,
  `upper_bound = min(1, mean_prob + 1.96 × std)` where `std` is the standard
  deviation over the five seeds ([bactoai/models/prediction.py:175-176](../bactoai/models/prediction.py#L175-L176)).
- Returned by the API and rendered as "(95% interval X% to Y%)"
  ([bactoai/src/lib/amr-summary.functions.ts:80-90](../bactoai/src/lib/amr-summary.functions.ts#L80-L90))
  and in the PDF ([results-report-pdf.ts:88-90](../bactoai/src/lib/results-report-pdf.ts#L88-L90)).
- The same `std` also drives the `HIGH/MEDIUM/LOW` confidence label and the
  adaptive threshold, so the same flaw propagates to two other fields.
- With seeds agreeing to ~0.001–0.003, the interval is roughly ±0.006 — it
  measures seed agreement, not predictive uncertainty.

**v5 must replace it** with the calibrated probability and the `uncertain` state.

---

## Q4. Can AMRFinderPlus run inside the Render service within its memory and time limits?

**Answer: no — not as the service is configured.**

- [Dockerfile](../Dockerfile) is `python:3.12-slim` + `pip install -r requirements-ml.txt`; [requirements-ml.txt](../requirements-ml.txt) contains no
  AMRFinderPlus, BLAST or HMMER. The bioconda package needs `blast>=2.9`,
  `hmmer>=3.2`, `curl` and a **~1–2 GB** database.
- Render plans (web services and background workers):
  - Free — **512 MB** RAM
  - $7/mo — 0.5 vCPU, **512 MB**
  - $25/mo — 1 vCPU, **2 GB**
  - $85/mo — 2 vCPU, **4 GB**
  - $135/mo — 2 vCPU, **8 GB**
  - larger tiers up to 96 GB.
- Render's filesystem is **ephemeral**, so the database would have to be bundled
  into the image or re-fetched on every deploy.
- **Time per genome (measured, Colab, 2 cores, ~5 Mb genome):** 40.5 s / 40.9 s /
  40.1 s with `--threads 2`; the batch uses `--threads 1` at ~50–60 s/genome.
- **Peak memory: not yet measured.** See §6 for the measurement command.

**Recommendation:** run AMRFinderPlus offline (Colab / a throwaway VM) and ship
the gene table to Render as data. Do not add it to the prediction service.

---

## Q5. Which exact XGBoost, LightGBM and scikit-learn versions trained v4, and the official repository?

| Package      | Training pin                 | Training version used | Runtime at freeze |
| ------------ | ---------------------------- | --------------------- | ----------------- |
| scikit-learn | **1.7.2**              | **1.7.2** (from the serialized estimator) | 1.8.0 |
| xgboost      | **3.2.0**              | **3.2.0**             | 3.2.0             |
| lightgbm     | **>=4.0.0 (unpinned)** | **4.6.0–4.7.0** (unpinned; see below) | 4.7.0 |

- Pins: [requirements-ml.txt](../requirements-ml.txt).
- Runtime and serialized-estimator evidence:
  [live_predict_consistency_check.json](live_predict_consistency_check.json)
  records scikit-learn **1.7.2** from the serialized estimator metadata, and
  flags xgboost as **not confirmed** (loading emits a compatibility warning).
- **LightGBM is not recoverable from the model files.** The pickled booster
  carries no version field (`booster_` is `None`; the raw bytes hold only the
  tree-format `version=v4`). The pin has been `>=4.0.0` since Aug 2026 and v4 was
  trained **2026-07-23**, after 4.7.0 (2026-07-18) and 4.6.0 (2025-02-15) — so the
  training version is **4.6.0 or 4.7.0, unpinned**. **Accepted as
  "4.6.0–4.7.0, unpinned"**; pin it and retrain to make it exact.
- **So: scikit-learn 1.7.2 and xgboost 3.2.0 are supported; the lightgbm training
  version is 4.6.0–4.7.0, unpinned.** Full analysis in
  [v4_freeze_report.md](v4_freeze_report.md).
- **Official repository:** `https://github.com/bactoai-eng/BACTOAI`
  (the `bactoai-eng` org remote). `v4-frozen` is pushed there; `main` is at
  `5080f56`.

---

## Q6. Is there any path where genomes or results are sent to a language model or other third-party service?

**Answer: no language-model path. One third-party service (Supabase) receives
results and metadata only — never raw sequence.**

- A repository-wide search over `.py`, `.ts`, `.tsx`, `.js` and `.md` finds **no**
  OpenAI / Anthropic / Gemini / LLM references. The only hit is a comment: "No
  language model is involved"
  ([bactoai/src/lib/amr-summary.functions.ts:7](../bactoai/src/lib/amr-summary.functions.ts#L7)).
- Flow: browser → self-hosted Flask API on Render
  ([bactoai/routes/api.py](../bactoai/routes/api.py)) → Supabase
  `genome_analyses` for saved history. The insert stores `file_name`,
  `file_size_bytes`, `sequence_stats` and the summary JSON — **no sequence**
  ([amr-summary.functions.ts:228-246](../bactoai/src/lib/amr-summary.functions.ts#L228-L246)).
- Backend logging records sample id and filename, not sequence.
- **Residual:** Supabase is a third party holding predictions and metadata. That
  is acceptable under the brief but should be declared in the model card.

---

## 6. AMRFinderPlus memory and timing (requested separately)

### What we know

| Quantity                                 | Value                                                                 | Source                      |
| ---------------------------------------- | --------------------------------------------------------------------- | --------------------------- |
| Render free-tier RAM                     | **512 MB**                                                      | Render pricing              |
| Render $7 tier                           | 512 MB / 0.5 vCPU                                                     | Render pricing              |
| Render $25 tier                          | 2 GB / 1 vCPU                                                         | Render pricing              |
| Render $85 tier                          | 4 GB / 2 vCPU                                                         | Render pricing              |
| AMRFinderPlus wall time per ~5 Mb genome | **40 s** (`--threads 2`, 2 cores); 50–60 s (`--threads 1`) | Colab smoke test, 3 genomes |
| AMRFinderPlus peak RAM                   | **not measured**                                                | —                          |
| Database size                            | ~1–2 GB on disk                                                      | bioconda recipe             |

### How to get the exact peak-RAM number (2 minutes)

In the Colab session, on one genome:

```bash
! /usr/bin/time -v amrfinder --plus -n data/genomes/GCA_000401195.1.fna \
    -O Klebsiella_pneumoniae --name test -o /tmp/mem_test.tsv \
    2>&1 | grep -E "Maximum resident set size|Elapsed \(wall"
```

`Maximum resident set size (kbytes)` is the peak RAM. Divide by 1,048,576 for GB.
Run it with and without `--plus`.

### Assessment

- The database is the dominant memory cost and is loaded per process. With one
  process at a time, expect roughly **1–2 GB peak RSS** — above the free tier's
  512 MB, and above the $7 tier.
- The current batch already runs **2 concurrent processes**, i.e. 2 × peak RSS.
  On a 512 MB or 2 GB instance that will swap or OOM.

### Options

| Option                                                             | Verdict                                                                       |
| ------------------------------------------------------------------ | ----------------------------------------------------------------------------- |
| Keep AMRFinderPlus off Render; run offline and ship the gene table | **Recommended.** Cheapest, no architecture change, matches the brief.   |
| Render 2 GB instance ($25/mo), one worker, no `--plus`           | Borderline; measure first.                                                    |
| Render 4–8 GB instance ($85–135/mo), one worker                  | Comfortable for one worker; 2 workers only on 8 GB.                           |
| Render background worker (always-on, monthly)                      | Only worth it if runs are frequent; for a one-off batch it is the wrong tool. |

**Bottom line:** the decision hinges on the measured peak RSS. Run the one command
above and the choice is arithmetic: `peak RSS × workers < plan RAM` with headroom.

---

## 7. Late delivery

These answers were due **Wed 2 Dec** and are delivered **7 Dec**. Reason: the
repository evidence for Q1/Q2 was incomplete and the AMRFinderPlus runtime work
(§6) was still in progress. **Action:** the caller should supply the 27 Nov source
for Q1; everything else is closed from the repository.
