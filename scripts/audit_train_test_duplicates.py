"""
BactoAI - Train/Test Duplicate Audit
====================================
Checks that no genome appears in both the training and test partition of any
deployed drug model, and that no genome is silently counted twice.

Checks performed per drug
-------------------------
1. Exact accession overlap between train and test.
2. Version-insensitive (base accession) overlap, e.g. GCA_000123.1 vs GCA_000123.2.
3. Empty or missing genome files, which the split drops.
4. Identical file content across train and test (size prefilter, then SHA256).
5. Base-accession duplicates within the full genome pool.

Cross-drug check
----------------
6. A genome used as test for one drug and train for another. This is not leakage
   for a per-drug model, but it is reported because it constrains any claim that
   the test sets are globally independent.

Usage
-----
    .venv\\Scripts\\python.exe scripts/audit_train_test_duplicates.py

Writes
------
    validation_results/train_test_duplicate_audit.json
"""

import os
import re
import json
import hashlib
from collections import defaultdict

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
GEN = os.path.join(DATA, "genomes")
RESULTS = os.path.join(ROOT, "validation_results")
DRUGS = ["meropenem", "ciprofloxacin", "cefotaxime"]

os.makedirs(RESULTS, exist_ok=True)


def base_acc(acc):
    """Strip the assembly version suffix: GCA_000123.2 -> GCA_000123."""
    return re.sub(r"\.\d+$", "", str(acc))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def genome_path(acc):
    """Match the split logic: a genome is usable only if present and non-empty."""
    for ext in (".fna", ".fasta", ".fa"):
        p = os.path.join(GEN, acc + ext)
        if os.path.exists(p) and os.path.getsize(p) > 0:
            return p
    return None


def load_drug(drug):
    """Rebuild the exact train/test partition used by the deployed model."""
    df = pd.read_csv(os.path.join(DATA, f"metadata_{drug}.csv"))
    df = df.dropna(subset=["asm_acc", "resistant"]).drop_duplicates(subset="asm_acc").copy()
    df = df.sample(frac=1, random_state=42).reset_index(drop=True)
    df["genome_path"] = df.asm_acc.map(genome_path)

    missing = df[df.genome_path.isna()]
    usable = df[df.genome_path.notna()].reset_index(drop=True)

    test = pd.read_csv(os.path.join(RESULTS, f"test_split_{drug}.csv"))
    test_accs = set(test.asm_acc.astype(str))
    train_accs = set(usable.asm_acc.astype(str)) - test_accs

    return {
        "metadata_rows": len(pd.read_csv(os.path.join(DATA, f"metadata_{drug}.csv"))),
        "usable": len(usable),
        "train": train_accs,
        "test": test_accs,
        "unusable": set(missing.asm_acc.astype(str)),
        "paths": dict(zip(usable.asm_acc.astype(str), usable.genome_path.astype(str))),
    }


def main():
    per_drug = {d: load_drug(d) for d in DRUGS}
    report = {"drugs": {}, "cross_drug": {}, "global_pool": {}}
    problems = []

    # ---- per-drug checks -------------------------------------------------
    for drug, d in per_drug.items():
        tr, te = d["train"], d["test"]
        exact = tr & te
        tr_base = {base_acc(a) for a in tr}
        te_base = {base_acc(a) for a in te}
        base_overlap = tr_base & te_base

        # identical content across the train/test boundary
        size_map = defaultdict(list)
        for acc, p in d["paths"].items():
            if os.path.exists(p):
                size_map[os.path.getsize(p)].append((acc, p))
        content_dups = []
        for size, items in size_map.items():
            if len(items) < 2:
                continue
            hashes = defaultdict(list)
            for acc, p in items:
                hashes[sha256(p)].append(acc)
            for h, accs in hashes.items():
                if len(accs) > 1:
                    splits = {"train" if a in tr else "test" for a in accs}
                    content_dups.append({"accessions": sorted(accs), "splits": sorted(splits)})

        cross_content = [c for c in content_dups if len(c["splits"]) > 1]

        report["drugs"][drug] = {
            "metadata_rows": d["metadata_rows"],
            "usable": d["usable"],
            "train_n": len(tr),
            "test_n": len(te),
            "exact_accession_overlap": sorted(exact),
            "base_accession_overlap": sorted(base_overlap),
            "unusable_count": len(d["unusable"]),
            "unusable_accessions": sorted(d["unusable"]),
            "identical_content_groups": content_dups,
            "identical_content_across_split": cross_content,
        }

        if exact:
            problems.append(f"{drug}: {len(exact)} exact accession(s) in both train and test")
        if base_overlap:
            problems.append(f"{drug}: {len(base_overlap)} base accession(s) in both train and test")
        if cross_content:
            problems.append(f"{drug}: {len(cross_content)} identical-content group(s) across split")

    # ---- cross-drug check ------------------------------------------------
    all_train = set().union(*(d["train"] for d in per_drug.values()))
    all_test = set().union(*(d["test"] for d in per_drug.values()))
    reused = all_train & all_test

    detail = []
    for acc in sorted(reused):
        detail.append({
            "accession": acc,
            "test_for": [d for d in DRUGS if acc in per_drug[d]["test"]],
            "train_for": [d for d in DRUGS if acc in per_drug[d]["train"]],
        })

    report["cross_drug"] = {
        "unique_train_accessions": len(all_train),
        "unique_test_accessions": len(all_test),
        "accessions_in_both_roles": len(reused),
        "detail": detail,
    }

    # ---- global pool -----------------------------------------------------
    pool = [f for f in os.listdir(GEN) if f.lower().endswith((".fna", ".fasta", ".fa"))]
    pool_accs = [os.path.splitext(f)[0] for f in pool]
    by_base = defaultdict(list)
    for a in pool_accs:
        by_base[base_acc(a)].append(a)
    multi_version = {k: sorted(v) for k, v in by_base.items() if len(v) > 1}

    empty = [a for a in pool_accs if os.path.getsize(os.path.join(GEN, a + ".fna")) == 0]

    report["global_pool"] = {
        "genome_files": len(pool),
        "unique_accessions": len(set(pool_accs)),
        "base_accessions_with_multiple_versions": multi_version,
        "empty_genome_files": sorted(empty),
    }

    # ---- legacy folder consistency --------------------------------------
    # data/train_genomes and data/test_genomes are convenience copies, not the
    # source of truth. If they disagree with the real splits, anyone retraining
    # from them would leak test genomes.
    folder = {}
    for name in ("train_genomes", "test_genomes"):
        d = os.path.join(DATA, name)
        folder[name] = (
            {os.path.splitext(f)[0] for f in os.listdir(d) if f.lower().endswith(".fna")}
            if os.path.isdir(d) else set()
        )

    tr_folder, te_folder = folder["train_genomes"], folder["test_genomes"]
    leaky = sorted(tr_folder & all_test)

    report["legacy_folders"] = {
        "train_genomes_count": len(tr_folder),
        "test_genomes_count": len(te_folder),
        "train_folder_equals_real_train_union": tr_folder == all_train,
        "test_folder_equals_real_test_union": te_folder == all_test,
        "train_folder_overlaps_real_test": leaky,
        "train_folder_overlaps_real_test_count": len(leaky),
        "train_vs_test_folder_overlap": sorted(tr_folder & te_folder),
    }

    if leaky:
        problems.append(
            f"data/train_genomes contains {len(leaky)} genome(s) that are in the real test set"
        )

    # ---- per-genome manifest --------------------------------------------
    rows = []
    for acc in sorted(all_train | all_test | tr_folder | te_folder):
        rows.append({
            "accession": acc,
            "base_accession": base_acc(acc),
            "meropenem_role": ("test" if acc in per_drug["meropenem"]["test"]
                               else "train" if acc in per_drug["meropenem"]["train"]
                               else ""),
            "ciprofloxacin_role": ("test" if acc in per_drug["ciprofloxacin"]["test"]
                                   else "train" if acc in per_drug["ciprofloxacin"]["train"]
                                   else ""),
            "cefotaxime_role": ("test" if acc in per_drug["cefotaxime"]["test"]
                                else "train" if acc in per_drug["cefotaxime"]["train"]
                                else ""),
            "in_train_genomes_folder": acc in tr_folder,
            "in_test_genomes_folder": acc in te_folder,
            "genome_empty": acc in set(empty),
        })
    manifest = pd.DataFrame(rows)
    manifest.to_csv(os.path.join(RESULTS, "genome_split_manifest.csv"), index=False)
    report["manifest_rows"] = len(manifest)

    report["summary"] = {
        "PASS": not problems,
        "problems": problems,
    }

    out = os.path.join(RESULTS, "train_test_duplicate_audit.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    # ---- console summary ------------------------------------------------
    print("=" * 68)
    for drug, r in report["drugs"].items():
        print(f"{drug.upper():14s} usable={r['usable']:4d}  train={r['train_n']:4d}  test={r['test_n']:4d}")
        print(f"{'':14s} exact overlap={len(r['exact_accession_overlap'])}  "
              f"base-acc overlap={len(r['base_accession_overlap'])}  "
              f"content-dup across split={len(r['identical_content_across_split'])}  "
              f"unusable={r['unusable_count']}")
    cd = report["cross_drug"]
    print("-" * 68)
    print(f"cross-drug: {cd['unique_train_accessions']} unique train, "
          f"{cd['unique_test_accessions']} unique test, "
          f"{cd['accessions_in_both_roles']} in both roles")
    gp = report["global_pool"]
    print(f"genome pool: {gp['genome_files']} files, "
          f"{len(gp['base_accessions_with_multiple_versions'])} base accessions with >1 version, "
          f"{len(gp['empty_genome_files'])} empty")
    lf = report["legacy_folders"]
    print("-" * 68)
    print(f"legacy folders: train_genomes={lf['train_genomes_count']} "
          f"(matches real train union: {lf['train_folder_equals_real_train_union']}), "
          f"test_genomes={lf['test_genomes_count']} "
          f"(matches real test union: {lf['test_folder_equals_real_test_union']})")
    print(f"  train_genomes files that are in the REAL TEST set: "
          f"{lf['train_folder_overlaps_real_test_count']}")
    print("-" * 68)
    print("PASS" if report["summary"]["PASS"] else "PROBLEMS FOUND")
    for p in problems:
        print("  !", p)
    print("WROTE", os.path.relpath(out, ROOT))
    print("WROTE validation_results/genome_split_manifest.csv")


if __name__ == "__main__":
    main()
