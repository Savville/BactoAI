"""
BactoAI — Build BVBRC Metadata CSV for Retraining
==================================================
Converts BVBRC_genome_amr.csv into the same format as the existing
metadata_cefotaxime.csv so the pipeline can retrain directly on it.

Output format (matches pipeline expectation):
  target_acc, taxgroup_name, antibiotic, phenotype, asm_acc, resistant

Where:
  asm_acc     = BVBRC Genome ID  (e.g. 562.99681)
  target_acc  = same as asm_acc  (BVBRC has no separate accession)
  taxgroup_name = derived from Genome Name
  resistant   = 1 (Resistant/Intermediate) | 0 (Susceptible)

Also derives labels from disk zone values using EUCAST v14.0 breakpoints
for cefotaxime 5 ug disc / Enterobacterales:
  zone < 17 mm   -> Resistant
  zone >= 20 mm  -> Susceptible
  17 <= zone < 20 -> Intermediate / ATU (handled by --intermediate policy)

Usage
-----
  # Labelled rows only (explicit S/R/I phenotypes):
  .venv\\Scripts\\python.exe scripts/build_bvbrc_metadata.py

  # Include zone-derived labels (triples the usable data):
  .venv\\Scripts\\python.exe scripts/build_bvbrc_metadata.py --use-zone-labels

  # Treat Intermediate as Susceptible instead of Resistant:
  .venv\\Scripts\\python.exe scripts/build_bvbrc_metadata.py --intermediate susceptible

  # Preview stats without writing files:
  .venv\\Scripts\\python.exe scripts/build_bvbrc_metadata.py --dry-run

Output
------
  data/metadata_bvbrc_cefotaxime.csv       — BVBRC-only metadata
  data/metadata_combined_cefotaxime.csv    — NCBI + BVBRC merged (for retraining)

Developer: BactoAI Team
Created:   2026-09-12
"""

import os
import sys
import csv
import argparse
from collections import Counter
from datetime import datetime

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR     = os.path.join(PROJECT_ROOT, "data")
BVBRC_CSV    = os.path.join(DATA_DIR, "BVBRC_genome_amr.csv")
NCBI_META    = os.path.join(DATA_DIR, "metadata_cefotaxime.csv")
OUT_BVBRC    = os.path.join(DATA_DIR, "metadata_bvbrc_cefotaxime.csv")
OUT_COMBINED = os.path.join(DATA_DIR, "metadata_combined_cefotaxime.csv")

# EUCAST v14.0 (2024) cefotaxime 5 ug disk diffusion breakpoints for Enterobacterales
# R < 17 mm (zone <= 16 mm -> Resistant); S >= 20 mm -> Susceptible; 17-19 mm -> Area of Technical Uncertainty
EUCAST_R = 17   # zone < 17 mm -> Resistant
EUCAST_S = 20   # zone >= 20 mm -> Susceptible

OUTPUT_COLS = ["target_acc", "taxgroup_name", "antibiotic",
               "phenotype", "asm_acc", "resistant", "source", "lab_method"]


def banner(text, width=62):
    print(f"\n{'='*width}\n  {text}\n{'='*width}")


def extract_species(genome_name):
    """Extract 'Genus species' from a BVBRC Genome Name string."""
    parts = genome_name.strip().split()
    if len(parts) >= 2:
        return parts[0] + " " + parts[1]
    return genome_name.strip()


def parse_bvbrc(bvbrc_csv, intermediate_policy="resistant", use_zone_labels=False):
    """
    Parse BVBRC CSV and return list of metadata dicts.
    Deduplicates by genome_id (keeps first occurrence).
    """
    records = []
    seen_ids = set()

    with open(bvbrc_csv, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            ab = row.get("Antibiotic", "").strip().lower()
            if ab != "cefotaxime":
                continue

            gid      = row.get("Genome ID", "").strip()
            gname    = row.get("Genome Name", "").strip()
            raw_ph   = row.get("Resistant Phenotype", "").strip()
            zone_str = row.get("Measurement Value", "").strip()
            zone_val = float(zone_str) if zone_str else None

            # Assign binary label
            if raw_ph == "Resistant":
                resistant = 1
                phenotype = "resistant"
                label_source = "explicit"
            elif raw_ph == "Susceptible":
                resistant = 0
                phenotype = "susceptible"
                label_source = "explicit"
            elif raw_ph == "Intermediate":
                if intermediate_policy == "resistant":
                    resistant = 1
                    phenotype = "resistant"
                elif intermediate_policy == "susceptible":
                    resistant = 0
                    phenotype = "susceptible"
                else:
                    continue  # drop
                label_source = "intermediate"
            elif use_zone_labels and zone_val is not None:
                if zone_val < EUCAST_R:
                    resistant = 1
                    phenotype = "resistant"
                    label_source = f"zone_derived ({zone_val:.0f}mm)"
                elif zone_val >= EUCAST_S:
                    resistant = 0
                    phenotype = "susceptible"
                    label_source = f"zone_derived ({zone_val:.0f}mm)"
                else:
                    continue  # intermediate / ATU zone (17-19 mm) — skip
            else:
                continue  # no usable label

            # Deduplicate by genome ID
            if gid in seen_ids:
                continue
            seen_ids.add(gid)

            records.append({
                "target_acc":    gid,
                "taxgroup_name": extract_species(gname),
                "antibiotic":    "cefotaxime",
                "phenotype":     phenotype,
                "asm_acc":       gid,
                "resistant":     resistant,
                "source":        "BVBRC",
                "lab_method":    "disk_diffusion",
            })

    return records


def load_ncbi_meta(meta_csv):
    """Load existing NCBI metadata and add source/lab_method columns."""
    records = []
    with open(meta_csv, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            records.append({
                "target_acc":    row.get("target_acc", ""),
                "taxgroup_name": row.get("taxgroup_name", ""),
                "antibiotic":    row.get("antibiotic", "cefotaxime"),
                "phenotype":     row.get("phenotype", ""),
                "asm_acc":       row.get("asm_acc", ""),
                "resistant":     int(row.get("resistant", 0)),
                "source":        "NCBI",
                "lab_method":    "MIC_or_mixed",
            })
    return records


def write_csv(records, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=OUTPUT_COLS)
        w.writeheader()
        w.writerows(records)


def print_stats(records, label):
    counts = Counter(r["resistant"] for r in records)
    orgs   = Counter(r["taxgroup_name"] for r in records)
    srcs   = Counter(r.get("source","?") for r in records)
    print(f"\n  {label}")
    print(f"  {'-'*50}")
    print(f"    Total rows:    {len(records)}")
    print(f"    Resistant (1): {counts[1]}")
    print(f"    Susceptible(0):{counts[0]}")
    print(f"    R:S ratio:     1:{counts[0]/counts[1]:.1f}" if counts[1] else "")
    print(f"    Sources:       {dict(srcs)}")
    print(f"    Top organisms:")
    for org, n in orgs.most_common(5):
        print(f"      {org}: {n}")


def main():
    parser = argparse.ArgumentParser(
        description="Build BVBRC metadata CSV for BactoAI retraining"
    )
    parser.add_argument(
        "--intermediate",
        choices=["resistant", "susceptible", "drop"],
        default="resistant",
        help="How to handle Intermediate phenotype (default: resistant)",
    )
    parser.add_argument(
        "--use-zone-labels",
        action="store_true",
        help="Derive labels from disk zone values using EUCAST breakpoints (~3x more data)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show stats without writing files",
    )
    args = parser.parse_args()

    banner("BactoAI — Build BVBRC Metadata CSV")
    print(f"  BVBRC CSV:         {BVBRC_CSV}")
    print(f"  NCBI metadata:     {NCBI_META}")
    print(f"  Intermediate:      {args.intermediate}")
    print(f"  Zone-derived labs: {args.use_zone_labels}")
    print(f"  Dry run:           {args.dry_run}")

    # Parse BVBRC
    banner("Step 1 — Parsing BVBRC CSV")
    bvbrc_records = parse_bvbrc(
        BVBRC_CSV,
        intermediate_policy = args.intermediate,
        use_zone_labels     = args.use_zone_labels,
    )
    print_stats(bvbrc_records, "BVBRC records")

    label_srcs = Counter(r.get("label_source", "?") for r in bvbrc_records
                         if "label_source" in r)

    # Load NCBI
    banner("Step 2 — Loading NCBI metadata")
    ncbi_records = load_ncbi_meta(NCBI_META)
    print_stats(ncbi_records, "NCBI records")

    # Merge
    banner("Step 3 — Merging datasets")
    # Deduplicate: BVBRC IDs vs NCBI accessions won't overlap (different ID spaces)
    combined = ncbi_records + bvbrc_records
    print_stats(combined, "Combined dataset")

    # Balance recommendation
    n_r = sum(1 for r in combined if r["resistant"] == 1)
    n_s = sum(1 for r in combined if r["resistant"] == 0)
    print(f"\n  Balance note:")
    if n_r < n_s * 0.3:
        print(f"    Imbalanced ({n_r} R vs {n_s} S). SMOTE will activate during training.")
        print(f"    Or downsample susceptible to {n_r} rows for 1:1 ratio.")
    else:
        print(f"    Reasonably balanced ({n_r} R vs {n_s} S).")

    if args.dry_run:
        banner("Dry run complete — no files written")
        return

    # Write outputs
    banner("Step 4 — Writing output files")
    write_csv(bvbrc_records, OUT_BVBRC)
    write_csv(combined, OUT_COMBINED)

    print(f"  BVBRC-only metadata  ->  {OUT_BVBRC}")
    print(f"  Combined metadata    ->  {OUT_COMBINED}")

    banner("Done")
    print("  Next steps:")
    print("  1. Wait for genome download to complete")
    print("  2. Retrain cefotaxime model with combined data:")
    print(f"     (Edit ANTIBIOTIC_FILES['cefotaxime'] in bactoai_pipeline.py")
    print(f"      to point to:  data/metadata_combined_cefotaxime.csv)")
    print(f"     .venv\\Scripts\\python.exe bactoai_pipeline.py --train --antibiotic cefotaxime")
    print()


if __name__ == "__main__":
    main()
