# Context for the next AI — read before changing anything

## What this is

BactoAI predicts antibiotic resistance (meropenem, ciprofloxacin, cefotaxime) from
assembled Gram-negative genomes. This workspace is the **v5 redesign** described in
`BactoAI v5 Redesign Brief for Willi.docx` (repository root). The v4 model was
audited: its headline AUC was inflated by species identity and a leaking random
split. v5 must be built on real gene/mutation evidence and an honest, leakage-free
split.

## Hard rules (from the brief — do not break)

1. `data/models_v4/` and its metadata are **frozen**. Never edit, retrain into, or
   overwrite them. All v5 work happens on the `v5-dev` branch.
2. `validation_results/numbers_v5.json` is the **only** source of metrics. Never
   retype a number into a document; generate it.
3. No unsupported claims (no "88% accuracy", no "under 10 minutes").
4. **Public NCBI data only.** Never upload Kenyan clinical, NPHL or partner-lab
   genomes to Colab or any third-party service.
5. Do not follow `PREDICTION_PIPELINE_FIX.md` (unapproved change).
6. Keep v4 deployable as the fallback.

## Where things stand(2026-12-04)

- **Task A (freeze v4): done.** Tag `v4-frozen` at commit `cb129ee`, pushed to
  `origin` and `bactoai-eng`. Manifests: `validation_results/v4_hash_manifest.txt`
  (35 entries) and `v4_hash_manifest_deployed.txt` (39). Report:
  `validation_results/v4_freeze_report.md`. Archive:
  `C:\Users\User\Documents\RESEARCH\v4-frozen\` (`SHA256SUMS.txt`). All three
  reproduction scripts exit 0; regenerated CSVs are byte-identical.
- **Branch:** `v5-dev`, created from the freeze commit.
- **Colab notebook:** `development_target/bactoai_v5_amrfinder_colab.ipynb`
  (generator: `development_target/make_amrfinder_notebook.py`). Installs
  AMRFinderPlus 4.2.7, restores the DB and corpus from Drive, runs the batch in
  chunks, parses to `amrfinder_gene_evidence.csv`, writes `amrfinder_run.json`.
- **Done in Colab:** install; DB downloaded and archived; 1,651 genomes downloaded
  and archived. Both tarballs are on Drive:
  `MyDrive/bactoai_v5/amrfinder_db.tar.gz`, `MyDrive/bactoai_v5/genomes_fna.tar.gz`.
  Smoke test passed (AMR genes + point mutations such as `parC_S80I`).
- **Not done:** the batch (0/300 so far), parse, manifest.
- **New batch (task B):** the NCBI pan-African enrichment added **565 AST records
  = 248 unique genomes** (meropenem +248, ciprofloxacin +239, cefotaxime +78
  accession×drug rows; the meropenem set is a superset). 565 is rows, not genomes.
  Full table: `validation_results/new_batch_provenance_and_overlap.csv`; recovered
  metadata: `validation_results/new_batch_ncbi_bigquery.csv`. **0 overlap** with the
  audited 1,673 by `asm_acc`, `target_acc` and genome SHA-256. **Not used in any
  deployed model.** The label method/breakpoint is not in the NCBI source.

## Key paths

| What | Path |
|---|---|
| Repo | `c:\Users\User\Documents\RESEARCH\Bacto_AI` |
| Brief | `BactoAI v5 Redesign Brief for Willi.docx` |
| Freeze evidence | `validation_results/v4_freeze_report.md` |
| Colab workspace | `/content/Bacto_AI` |
| Drive outputs | `/content/drive/MyDrive/bactoai_v5/` (`amrfinder_out/`, tarballs) |

## Environment gotchas (already diagnosed — do not rediscover)

- `.gitattributes` is an **LFS trap**: committing it turns models into 132-byte
  pointers and breaks Render. Do not commit it. A converted tree sits in `stash@{0}`.
- `.gitignore` line 35 `DOCS/` ignores `docs/*.md` on this case-insensitive
  checkout; line 58 `data/*.csv` ignores new metadata CSVs.
- Runtime scikit-learn is 1.8.0; v4 was pickled with 1.7.2 (warnings only).
- AMRFinderPlus 4.2.7 uses BLASTX/HMMER, **not Prodigal**. Point mutations come
  from `-O <organism>` (`Subtype` = `POINT` / `POINT_DISRUPT`). `--plus` only adds
  stress/virulence rows.
- 22 of 1,673 accessions failed the NCBI download (rate limits).

## What to do next

1. Run the Colab batch to completion (`done: 300 ok` per chunk), then parse and
   manifest.
2. Then Task C: Mash 99.9% ANI clustering, 70/15/15 cluster split, recompute
   frozen v4 on the new test partition.
3. Then Tasks D–K in the brief's order.

## Before you change anything

Read the brief, `v4_freeze_report.md`, and the notebook. State what you will change
and why. Do not silently change settings, split logic, or metric definitions.
