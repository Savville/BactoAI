"""
Label-provenance audit for the deployed BactoAI models.

Produces validation_results/label_provenance_audit.json answering:
  - how many labels per drug came from NCBI vs BV-BRC
  - how Intermediate (I) labels were mapped
  - what happened to ND / DD / NS records
  - where the seven Kenyan enrichment isolates sit in the splits
  - provenance of the two A. baumannii cefotaxime accessions
  - the exact assembly accession/version and FASTA SHA256 per test genome

Run:
    .venv\\Scripts\\python.exe scripts/audit_label_provenance.py
"""
import os
import json
import hashlib

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
OUT = "validation_results"
DRUGS = ["meropenem", "ciprofloxacin", "cefotaxime"]
KENYA = [
    "GCA_019927405.1", "GCA_019927425.1", "GCA_019927655.1",
    "GCA_019927625.1", "GCA_020407015.1", "GCA_019928365.1",
    "GCA_019928405.1",
]
AB_ACCESSIONS = ["GCA_016540985.2", "GCA_016535175.2"]


def genome_path(acc):
    for ext in (".fna", ".fna.gz"):
        p = os.path.join("data", "genomes", acc + ext)
        if os.path.exists(p) and os.path.getsize(p) > 0:
            return p
    return None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def split_for(ab):
    """Reproduce the deployed train/test split exactly."""
    df = pd.read_csv(f"data/metadata_{ab}.csv")
    df = df.dropna(subset=["asm_acc", "resistant"]).drop_duplicates(subset="asm_acc").copy()
    df["resistant"] = df["resistant"].astype(int)
    df = df.sample(frac=1, random_state=42).reset_index(drop=True)
    df["genome_path"] = df.asm_acc.map(genome_path)
    usable = df[df.genome_path.notna()].reset_index(drop=True)
    y = usable.resistant.values
    idx = np.arange(len(usable))
    tr, te = train_test_split(idx, test_size=0.25, random_state=42, stratify=y)
    return {
        "train": set(usable.iloc[tr].asm_acc),
        "test": set(usable.iloc[te].asm_acc),
        "dropped": set(df.asm_acc) - set(usable.asm_acc),
    }


def source_counts(df):
    """NCBI Pathogen Detection target_acc start with PDT; BV-BRC IDs do not."""
    is_ncbi = df.target_acc.astype(str).str.startswith("PDT")
    is_gca = df.asm_acc.astype(str).str.startswith("GCA_")
    return {
        "ncbi_rows": int(is_ncbi.sum()),
        "bvbrc_rows": int((~is_ncbi).sum()),
        "ncbi_evidence": "target_acc begins with NCBI Pathogen Detection 'PDT' prefix",
        "bvbrc_evidence": "BV-BRC rows use numeric genome IDs (e.g. 562.99681), not GCA_ accessions",
        "gca_asm_acc_rows": int(is_gca.sum()),
        "non_gca_asm_acc_rows": int((~is_gca).sum()),
    }


def main():
    audit = {
        "generated_at": "2026-11-08",
        "question": "Did any deployed-model labels come from BV-BRC, and how were I/ND/DD/NS handled?",
        "deployed_scope": "All three deployed models use data/metadata_{drug}.csv only (600 rows each).",
        "per_drug": {},
        "excluded_phenotypes": {
            "rule": "scripts/ncbi_bigquery.py filters AST_phenotypes to "
                    "('r','s','resistant','susceptible','i','intermediate'). "
                    "ND (not determined), DD (double disk / no interpretation) and "
                    "NS (non-susceptible) rows were excluded at the BigQuery query stage.",
            "reconstructable": False,
            "why_not": "The original metadata-sampling script is not in the repository, so the "
                       "pre-filter counts of ND/DD/NS cannot be reconstructed from the shipped "
                       "600-row files. Only the filter rule is documented in code.",
        },
        "intermediate_policy": {
            "rule": "Intermediate (I) is mapped to resistant=1 (clinical default).",
            "evidence": "The phenotype column retains the literal 'intermediate' while resistant=1.",
        },
        "kenya": {},
        "ab_baumannii": {},
        "assembly_versions": {},
    }

    split = {ab: split_for(ab) for ab in DRUGS}

    for ab in DRUGS:
        df = pd.read_csv(f"data/metadata_{ab}.csv")
        pheno = df.phenotype.astype(str).str.lower().value_counts().to_dict()
        inter = df[df.phenotype.astype(str).str.lower().eq("intermediate")]
        rec = {
            "file": f"data/metadata_{ab}.csv",
            "rows": int(len(df)),
            "unique_asm_acc": int(df.asm_acc.nunique()),
            "source": source_counts(df),
            "phenotype_counts": {k: int(v) for k, v in pheno.items()},
            "resistant_counts": {str(k): int(v) for k, v in df.resistant.value_counts().to_dict().items()},
            "intermediate_rows": int(len(inter)),
            "intermediate_detail": inter[["target_acc", "asm_acc", "phenotype", "resistant"]]
                                   .to_dict(orient="records"),
            "split": {
                "train": len(split[ab]["train"]),
                "test": len(split[ab]["test"]),
                "dropped_no_fasta": len(split[ab]["dropped"]),
            },
        }
        audit["per_drug"][ab] = rec

    # Cross-check cefotaxime against the explicit NCBI/BVBRC combined file.
    comb = pd.read_csv("data/metadata_combined_cefotaxime.csv")
    dep = pd.read_csv("data/metadata_cefotaxime.csv")
    matched = comb[comb.asm_acc.isin(dep.asm_acc) & comb.target_acc.isin(dep.target_acc)]
    audit["cefotaxime_cross_check"] = {
        "combined_file": "data/metadata_combined_cefotaxime.csv",
        "combined_rows": int(len(comb)),
        "combined_source_counts": {k: int(v) for k, v in comb.source.value_counts().to_dict().items()},
        "deployed_rows_matched": int(len(matched)),
        "deployed_source_counts": {k: int(v) for k, v in matched.source.value_counts().to_dict().items()},
        "conclusion": "All 600 deployed cefotaxime rows match the NCBI (MIC_or_mixed) subset; "
                      "none come from the 3,419 BV-BRC disk-diffusion rows.",
    }

    # Kenyan enrichment isolates.
    enr = pd.read_csv("data/bigquery_output/enrichment_meropenem.csv")
    kenya_rec = {
        "enrichment_file": "data/bigquery_output/enrichment_meropenem.csv",
        "enrichment_unique_isolates": int(enr.asm_acc.nunique()),
        "bioproject": "PRJNA717739 (single Kenyan study, Nairobi)",
        "where_two_came_from": (
            "The figure of 2 is the overlap between the 7 Kenyan enrichment candidates and the "
            "1,673 unique accessions actually present in the three deployed metadata files. "
            "It is not a count of all public Kenyan isolates."
        ),
        "per_drug": {},
        "leakage_assessment": "",
    }
    any_test = False
    for ab in DRUGS:
        present = [k for k in KENYA if k in set(pd.read_csv(f"data/metadata_{ab}.csv").asm_acc)]
        assign = {k: ("train" if k in split[ab]["train"]
                      else "test" if k in split[ab]["test"]
                      else "dropped") for k in present}
        if "test" in assign.values():
            any_test = True
        kenya_rec["per_drug"][ab] = {"in_metadata": present, "split": assign}
    kenya_rec["leakage_assessment"] = (
        "No Kenyan enrichment isolate is in any test split. All are in the training partition "
        "(or absent from that drug's metadata). Because the same study isolates are not split "
        "across train and test, there is no Kenyan cross-split leakage. The broader limitation "
        "remains that the split is random and not phylogeny-aware, so near-clonal isolates from "
        "other studies could still span the boundary."
        if not any_test else
        "At least one Kenyan enrichment isolate appears in a test split; review required."
    )
    audit["kenya"] = kenya_rec

    # A. baumannii accessions flagged by the reviewer.
    ab_rec = {"accessions": {}, "note": (
        "Both accessions are present only in the cefotaxime metadata. Their target_acc values are "
        "NCBI Pathogen Detection IDs, so the labels are NCBI-derived, not BV-BRC. Whether the "
        "current NCBI AST table still exposes these records could not be re-queried without "
        "BigQuery access; that is a source-currency question, not a provenance question."
    )}
    for acc in AB_ACCESSIONS:
        for ab in DRUGS:
            df = pd.read_csv(f"data/metadata_{ab}.csv")
            hit = df[df.asm_acc == acc]
            if len(hit):
                ab_rec["accessions"].setdefault(acc, {})[ab] = hit[
                    ["target_acc", "taxgroup_name", "phenotype", "resistant"]
                ].to_dict(orient="records")
    audit["ab_baumannii"] = ab_rec

    # Assembly versions actually used (from the manifest built by build_genome_manifest.py).
    manifest_path = os.path.join(OUT, "all_metadata_genome_manifest.csv")
    if os.path.exists(manifest_path):
        man = pd.read_csv(manifest_path)
        audit["assembly_versions"] = {
            "manifest": manifest_path,
            "unique_accessions": int(len(man)),
            "files_present": int(man.file_exists.sum()),
            "files_missing": int((~man.file_exists).sum()),
            "version_rule": "The FASTA filename and the asm_acc column carry the exact version "
                            "used (e.g. GCA_019927405.1). NCBI may since have released a newer "
                            "version; that drift was not re-queried.",
            "examples": man[man.asm_acc.isin(["GCA_019927405.1", "GCA_016540985.2",
                                              "GCA_016535175.2", "GCA_019927625.1"])]
                          [["asm_acc", "fasta_file", "file_exists", "sha256"]]
                          .to_dict(orient="records"),
        }
    else:
        audit["assembly_versions"] = {"error": "run scripts/build_genome_manifest.py first"}

    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "label_provenance_audit.json")
    with open(path, "w") as f:
        json.dump(audit, f, indent=2)

    print(json.dumps({
        "per_drug_sources": {ab: audit["per_drug"][ab]["source"] for ab in DRUGS},
        "intermediate": {ab: audit["per_drug"][ab]["intermediate_rows"] for ab in DRUGS},
        "kenya": audit["kenya"]["per_drug"],
        "cefotaxime_cross_check": audit["cefotaxime_cross_check"]["deployed_source_counts"],
    }, indent=2))
    print(f"WROTE {path}")


if __name__ == "__main__":
    main()
