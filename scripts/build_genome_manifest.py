"""
Build a manifest of the genome FASTA files actually used by the deployed
models, including the exact assembly accession/version and SHA256.

Outputs:
  validation_results/test_genome_manifest.csv       (test split only)
  validation_results/all_metadata_genome_manifest.csv (all unique metadata accessions)

The split is reconstructed exactly as in scripts/regenerate_test_predictions.py:
dropna -> drop_duplicates(asm_acc) -> sample(frac=1, random_state=42)
-> drop genomes without readable FASTA -> train_test_split(test_size=0.25,
random_state=42, stratify=y).
"""
import os, hashlib
import pandas as pd
import numpy as np
from sklearn.model_selection import train_test_split

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
OUT = "validation_results"
DRUGS = ["meropenem", "ciprofloxacin", "cefotaxime"]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def genome_path(acc):
    for ext in (".fna", ".fna.gz"):
        p = os.path.join("data", "genomes", acc + ext)
        if os.path.exists(p) and os.path.getsize(p) > 0:
            return p
    return None


def split_for(ab):
    df = pd.read_csv(f"data/metadata_{ab}.csv")
    df = df.dropna(subset=["asm_acc", "resistant"]).drop_duplicates(subset="asm_acc").copy()
    df["resistant"] = df["resistant"].astype(int)
    df = df.sample(frac=1, random_state=42).reset_index(drop=True)
    df["genome_path"] = df.asm_acc.map(genome_path)
    usable = df[df.genome_path.notna()].reset_index(drop=True)
    y = usable.resistant.values
    idx = np.arange(len(usable))
    tr, te = train_test_split(idx, test_size=0.25, random_state=42, stratify=y)
    train = set(usable.iloc[tr].asm_acc)
    test = set(usable.iloc[te].asm_acc)
    dropped = set(df.asm_acc) - set(usable.asm_acc)
    return train, test, dropped


def main():
    split = {}
    for ab in DRUGS:
        split[ab] = split_for(ab)

    all_acc = set()
    for ab in DRUGS:
        all_acc |= set(pd.read_csv(f"data/metadata_{ab}.csv").asm_acc.dropna())

    rows = []
    for acc in sorted(all_acc):
        path = genome_path(acc)
        row = {
            "asm_acc": acc,
            "fasta_file": os.path.basename(path) if path else "",
            "file_exists": bool(path),
            "size_bytes": os.path.getsize(path) if path else None,
            "sha256": sha256(path) if path else None,
        }
        for ab in DRUGS:
            train, test, dropped = split[ab]
            row[f"{ab}_split"] = (
                "train" if acc in train else "test" if acc in test
                else "dropped" if acc in dropped else "not_in_metadata"
            )
        rows.append(row)

    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(OUT, "all_metadata_genome_manifest.csv"), index=False)

    test_mask = df[[f"{ab}_split" for ab in DRUGS]].eq("test").any(axis=1)
    df[test_mask].to_csv(os.path.join(OUT, "test_genome_manifest.csv"), index=False)

    print(f"all metadata accessions: {len(df)}")
    print(f"test accessions (any drug): {int(test_mask.sum())}")
    for ab in DRUGS:
        print(f"  {ab}: train={sum(df[f'{ab}_split']=='train')} "
              f"test={sum(df[f'{ab}_split']=='test')} dropped={sum(df[f'{ab}_split']=='dropped')}")
    print("WROTE validation_results/all_metadata_genome_manifest.csv")
    print("WROTE validation_results/test_genome_manifest.csv")


if __name__ == "__main__":
    main()
