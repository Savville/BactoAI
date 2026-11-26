"""
BactoAI — External Validation Against BVBRC Dataset
=====================================================
Runs the existing, trained cefotaxime model (v4 deep ensemble) against
labelled genomes from BVBRC_genome_amr.csv and reports:

  * ROC-AUC / Accuracy / Sensitivity / Specificity / MCC
  * Confusion matrix
  * Calibration quality
  * Per-sample prediction CSV for further analysis

The BVBRC data are fully independent from the NCBI data the model was
trained on, making this a genuine external validation.

Usage
-----
  # Basic run (searches data/bvbrc_genomes/ for .fna files):
  .venv\\Scripts\\python.exe scripts/validate_bvbrc.py

  # Point to a custom genome folder:
  .venv\\Scripts\\python.exe scripts/validate_bvbrc.py --genome-dir path/to/genomes

  # Treat Intermediate phenotype as Resistant (conservative, clinical default):
  .venv\\Scripts\\python.exe scripts/validate_bvbrc.py --intermediate resistant

  # Use an imbalanced subset that mirrors real-world prevalence (9:1 S:R):
  .venv\\Scripts\\python.exe scripts/validate_bvbrc.py --real-world-ratio

  # Dry-run: check how many genomes are available without running inference:
  .venv\\Scripts\\python.exe scripts/validate_bvbrc.py --dry-run

Download genomes first (requires BV-BRC CLI):
  vbc-cli genome-download --ids missing_genome_ids.txt --output data/bvbrc_genomes/

Or individually from:
  https://www.bv-brc.org/view/Genome/<genome_id>#view_tab=overview

Developer: BactoAI Team
Created:   2026-09-12
"""

import os
import sys
import csv
import json
import argparse
import warnings
from datetime import datetime
from collections import Counter

import numpy as np
import joblib
from scipy.sparse import hstack, csr_matrix

warnings.filterwarnings("ignore")

# ---------------------------------------------------------------------------
# Paths (run this script from the project root)
# ---------------------------------------------------------------------------
PROJECT_ROOT       = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR           = os.path.join(PROJECT_ROOT, "data")
MODELS_DIR         = os.path.join(DATA_DIR, "models_v4")
TRANSFORMERS_DIR   = os.path.join(DATA_DIR, "transformers_v4")
BVBRC_CSV          = os.path.join(DATA_DIR, "BVBRC_genome_amr.csv")
DEFAULT_GENOME_DIR = os.path.join(DATA_DIR, "bvbrc_genomes")
OUTPUT_DIR         = os.path.join(PROJECT_ROOT, "validation_results")
os.makedirs(OUTPUT_DIR, exist_ok=True)

ANTIBIOTIC  = "cefotaxime"
NUM_MODELS  = 5

# EUCAST v14.0 (2024) disk diffusion breakpoints for cefotaxime 5 ug / Enterobacterales
# R < 17 mm (zone <= 16 mm -> Resistant); S >= 20 mm -> Susceptible; 17-19 mm -> ATU
EUCAST_R_BREAKPOINT = 17   # zone < 17 mm -> Resistant
EUCAST_S_BREAKPOINT = 20   # zone >= 20 mm -> Susceptible

# AMR gene signatures (mirror of pipeline — keep in sync with bactoai_pipeline.py)
KNOWN_AMR_SIGNATURES = {
    "blaKPC":    ["gggccc", "ccgacc", "gtttgc"],
    "blaNDM":    ["ctcgcc", "gaggtc", "cttgcc"],
    "blaVIM":    ["aacgtc", "gtacgc", "tccatc"],
    "blaIMP":    ["atgcca", "tggtac", "cgaatt"],
    "blaOXA-48": ["gatcaa", "ctttag", "gaaata"],
    "blaTEM":    ["atgatg", "cagatc", "ggatcg"],
    "blaSHV":    ["gacgcc", "cggtac", "ttcgat"],
    "blaCTX-M":  ["gatgct", "cagcat", "gttgac"],
    "blaPER":    ["aatggc", "gccatt", "taactg"],
    "blaACC":    ["gcaatg", "ttgcag", "cagcga"],
    "gyrA_mut":  ["ctgatg", "gagcgc", "tccgat"],
    "parC_mut":  ["aatcac", "ctgaga", "ggttac"],
    "acrAB":     ["gcctag", "tagcga", "cgatgc"],
    "ramA":      ["aatgca", "cgttac", "gtcgaat"],
    "ermB":      ["aatgct", "gctgat", "ctgcca"],
    "mphA":      ["gcgcat", "atgcat", "gcatgc"],
    "aac6I":     ["gacgat", "gatgac", "gatcga"],
    "aph3":      ["aacgat", "gatgat", "atgatg"],
}

# Training-set reference metrics (from data/models_v4/summary_cefotaxime.json)
TRAINING_ACCURACY = 0.7862068965517242
TRAINING_AUC      = 0.8722877807384849


# ---------------------------------------------------------------------------
# Helpers (self-contained, no dependency on bactoai_pipeline.py)
# ---------------------------------------------------------------------------

def read_fasta(path):
    """Read a FASTA/FASTA.gz file and return all contigs concatenated."""
    import gzip
    try:
        from Bio import SeqIO
    except ImportError:
        print("ERROR: Biopython not installed. Run: pip install biopython")
        sys.exit(1)
    seq = ""
    try:
        _open = gzip.open if path.endswith(".gz") else open
        with _open(path, "rt") as fh:
            for record in SeqIO.parse(fh, "fasta"):
                seq += str(record.seq).upper()
    except Exception as exc:
        print(f"  [WARN] Could not read {path}: {exc}")
    return seq


def build_kmers(seq, k=5):
    return " ".join(seq[i:i+k] for i in range(len(seq) - k + 1))


def extract_gene_signatures(seq):
    kmers_in_seq = set(seq[i:i+6] for i in range(len(seq) - 5))
    return {gene: int(any(s in kmers_in_seq for s in sigs))
            for gene, sigs in KNOWN_AMR_SIGNATURES.items()}


def load_models():
    """Load the 5-model ensemble + vectorizer + selector for cefotaxime."""
    models = []
    for i in range(NUM_MODELS):
        p = os.path.join(MODELS_DIR, f"model_{ANTIBIOTIC}_model{i}.joblib")
        if not os.path.exists(p):
            print(f"  [WARN] Model file not found: {p}")
            continue
        models.append(joblib.load(p))

    vec_path = os.path.join(TRANSFORMERS_DIR, f"vectorizer_{ANTIBIOTIC}.joblib")
    sel_path = os.path.join(TRANSFORMERS_DIR, f"selector_{ANTIBIOTIC}.joblib")
    if not os.path.exists(vec_path) or not os.path.exists(sel_path):
        print("ERROR: Transformers not found. Run --train first.")
        sys.exit(1)

    vec = joblib.load(vec_path)
    sel = joblib.load(sel_path)
    print(f"  Loaded {len(models)} ensemble models + vectorizer + selector.")
    return models, vec, sel


def predict_genome(fasta_path, models, vec, sel, threshold=0.20):
    """
    Return (mean_prob, std_prob, pred_label) for one genome,
    or None if the genome cannot be read.
    """
    seq = read_fasta(fasta_path)
    if not seq:
        return None

    kmer_str  = build_kmers(seq)
    gene_vals = np.array(list(extract_gene_signatures(seq).values()),
                         dtype=np.float64).reshape(1, -1)

    X_km      = vec.transform([kmer_str])
    X_combined = hstack([X_km, csr_matrix(gene_vals)])
    X         = sel.transform(X_combined)

    probs     = np.array([m.predict_proba(X)[0][1] for m in models])
    mean_prob = float(probs.mean())
    std_prob  = float(probs.std())

    # Adaptive threshold based on optimal threshold
    adaptive_thresh = threshold + min(std_prob * 0.5, 0.15)
    pred_label = 1 if mean_prob > adaptive_thresh else 0

    return mean_prob, std_prob, pred_label


def _predict_worker(args):
    """Parallel worker for one genome."""
    rec, models, vec, sel, threshold = args
    out = predict_genome(rec["fasta_path"], models, vec, sel, threshold=threshold)
    if out is None:
        return None
    mean_prob, std_prob, pred_label = out
    return {
        "genome_id":     rec["genome_id"],
        "genome_name":   rec["genome_name"],
        "true_label":    rec["phenotype"],
        "raw_phenotype": rec["raw_phenotype"],
        "zone_value":    rec["zone_value"],
        "mean_prob":     round(mean_prob, 4),
        "std_prob":      round(std_prob,  4),
        "pred_label":    pred_label,
        "correct":       int(pred_label == rec["phenotype"]),
    }


def mcc_score(tp, tn, fp, fn):
    denom = ((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn)) ** 0.5
    return (tp * tn - fp * fn) / denom if denom else 0.0


def roc_auc_score(y_true, y_score):
    from sklearn.metrics import roc_auc_score as _roc
    return float(_roc(y_true, y_score))


def banner(text, width=62):
    print(f"\n{'='*width}\n  {text}\n{'='*width}")


# ---------------------------------------------------------------------------
# Parse BVBRC CSV
# ---------------------------------------------------------------------------

def parse_bvbrc_csv(csv_path, intermediate_policy="resistant"):
    """
    Returns list of dicts:
      genome_id, genome_name, phenotype (0/1), zone_value (float|None), raw_phenotype
    """
    records = []
    with open(csv_path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("Antibiotic", "").strip().lower() != "cefotaxime":
                continue

            raw_ph   = row.get("Resistant Phenotype", "").strip()
            zone_str = row.get("Measurement Value", "").strip()
            zone_val = float(zone_str) if zone_str else None

            if raw_ph == "Resistant":
                phenotype = 1
            elif raw_ph == "Susceptible":
                phenotype = 0
            elif raw_ph == "Intermediate":
                if intermediate_policy == "resistant":
                    phenotype = 1
                elif intermediate_policy == "susceptible":
                    phenotype = 0
                else:
                    continue  # drop
            elif zone_val is not None:
                # Derive from disk zone using EUCAST breakpoints
                if zone_val < EUCAST_R_BREAKPOINT:
                    phenotype = 1
                    raw_ph = f"zone-derived-R ({zone_val:.0f}mm)"
                elif zone_val >= EUCAST_S_BREAKPOINT:
                    phenotype = 0
                    raw_ph = f"zone-derived-S ({zone_val:.0f}mm)"
                else:
                    continue  # zone in intermediate / ATU range (17-19 mm) — skip
            else:
                continue  # no label, no usable zone

            records.append({
                "genome_id":    row.get("Genome ID", "").strip(),
                "genome_name":  row.get("Genome Name", "").strip(),
                "phenotype":    phenotype,
                "zone_value":   zone_val,
                "raw_phenotype": raw_ph,
            })
    return records


def find_fasta(genome_id, genome_dir):
    """Search for a genome .fna file by BVBRC genome ID (e.g. '562.99681')."""
    for ext in (".fna", ".fasta", ".fa", ".fna.gz", ".fasta.gz"):
        p = os.path.join(genome_dir, genome_id + ext)
        if os.path.exists(p):
            return p
    return None


# ---------------------------------------------------------------------------
# Main validation
# ---------------------------------------------------------------------------

def run_validation(genome_dir, intermediate_policy, real_world_ratio, dry_run, limit=None, threshold=0.20):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    banner("BactoAI - BVBRC External Validation")
    print(f"  Antibiotic:            {ANTIBIOTIC}")
    print(f"  BVBRC CSV:             {BVBRC_CSV}")
    print(f"  Genome directory:      {genome_dir}")
    print(f"  Intermediate policy:   {intermediate_policy}")
    print(f"  Real-world ratio mode: {real_world_ratio}")
    print(f"  Limit / Sample size:   {limit if limit else 'All'}")
    print(f"  Decision Threshold:    {threshold:.2f}")
    print(f"  Dry run:               {dry_run}")

    # Step 1: Parse labels
    banner("Step 1 — Parsing BVBRC labels")
    all_records = parse_bvbrc_csv(BVBRC_CSV, intermediate_policy)
    ph_counts   = Counter(r["phenotype"] for r in all_records)
    print(f"  Total labelled records:  {len(all_records)}")
    print(f"  Resistant  (1):          {ph_counts[1]}")
    print(f"  Susceptible (0):         {ph_counts[0]}")

    # Step 2: Match genome files
    banner("Step 2 — Matching genome files")
    matched, missing_ids = [], []
    for rec in all_records:
        path = find_fasta(rec["genome_id"], genome_dir)
        if path:
            rec["fasta_path"] = path
            matched.append(rec)
        else:
            missing_ids.append(rec["genome_id"])

    print(f"  Matched to .fna files:   {len(matched)}")
    print(f"  Missing (no .fna yet):   {len(missing_ids)}")

    if missing_ids:
        missing_file = os.path.join(OUTPUT_DIR, f"missing_genome_ids_{timestamp}.txt")
        with open(missing_file, "w") as f:
            f.write("\n".join(missing_ids))
        print(f"\n  Missing IDs saved  ->  {missing_file}")
        print("  Download with BV-BRC CLI:")
        print("    vbc-cli genome-download --ids missing_genome_ids.txt --output data/bvbrc_genomes/")

    if dry_run:
        print("\n  [DRY RUN] Stopping here. Re-run without --dry-run to run inference.")
        return

    if not matched:
        print("\n  No genome .fna files found. Download them first (see missing IDs file).")
        print(f"  Expected location: {genome_dir}")
        return

    # Step 3: Optional downsampling / subsetting
    if limit and limit < len(matched):
        banner(f"Step 3 - Sampling subset ({limit} genomes)")
        resistant   = [r for r in matched if r["phenotype"] == 1]
        susceptible = [r for r in matched if r["phenotype"] == 0]
        n_r = min(len(resistant), limit // 2)
        n_s = limit - n_r
        rng = np.random.default_rng(42)
        sampled_r = list(rng.choice(resistant, size=n_r, replace=False))
        sampled_s = list(rng.choice(susceptible, size=n_s, replace=False))
        matched = sampled_r + sampled_s
        rng.shuffle(matched)
        print(f"  Sampled {len(sampled_r)} Resistant + {len(sampled_s)} Susceptible = {len(matched)} total")
    elif real_world_ratio:
        banner("Step 3 - Applying real-world imbalance (9:1 S:R)")
        resistant   = [r for r in matched if r["phenotype"] == 1]
        susceptible = [r for r in matched if r["phenotype"] == 0]
        n_r = len(resistant)
        n_s = min(len(susceptible), n_r * 9)
        rng = np.random.default_rng(42)
        susceptible = list(rng.choice(susceptible, size=n_s, replace=False))
        matched = resistant + susceptible
        rng.shuffle(matched)
        print(f"  Using {len(resistant)} R + {n_s} S = {len(matched)} total")
    else:
        banner("Step 3 - Using all matched genomes")
        print(f"  {len(matched)} genomes")

    # Step 4: Load models
    banner("Step 4 — Loading ensemble models")
    models, vec, sel = load_models()

    # Step 5: Inference
    banner("Step 5 - Running parallel inference (8 threads)")
    results = []
    n = len(matched)
    from concurrent.futures import ThreadPoolExecutor, as_completed
    tasks = [(rec, models, vec, sel, threshold) for rec in matched]
    completed = 0
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(_predict_worker, t) for t in tasks]
        for f in as_completed(futures):
            res = f.result()
            if res is not None:
                results.append(res)
            completed += 1
            if completed % 500 == 0 or completed == n:
                print(f"  [{completed}/{n}] genomes processed ({completed/n:.1%})...", flush=True)

    if not results:
        print("  No predictions could be made.")
        return

    # Step 6: Metrics
    banner("Step 6 — Computing metrics")
    y_true = np.array([r["true_label"]  for r in results])
    y_prob = np.array([r["mean_prob"]   for r in results])
    y_pred = np.array([r["pred_label"]  for r in results])

    tp = int(np.sum((y_pred == 1) & (y_true == 1)))
    tn = int(np.sum((y_pred == 0) & (y_true == 0)))
    fp = int(np.sum((y_pred == 1) & (y_true == 0)))
    fn = int(np.sum((y_pred == 0) & (y_true == 1)))

    accuracy    = (tp + tn) / len(y_true)
    sensitivity = tp / (tp + fn) if (tp + fn) else 0.0
    specificity = tn / (tn + fp) if (tn + fp) else 0.0
    ppv         = tp / (tp + fp) if (tp + fp) else 0.0
    npv         = tn / (tn + fn) if (tn + fn) else 0.0
    f1          = (2 * ppv * sensitivity / (ppv + sensitivity)
                   if (ppv + sensitivity) else 0.0)
    _mcc        = mcc_score(tp, tn, fp, fn)
    auc         = roc_auc_score(y_true, y_prob) if len(np.unique(y_true)) == 2 else None

    actual_prev    = float(y_true.mean())
    mean_pred_prev = float(y_prob.mean())
    cal_error      = abs(actual_prev - mean_pred_prev)

    stds      = np.array([r["std_prob"] for r in results])
    high_conf = int(np.sum(stds <= 0.05))
    med_conf  = int(np.sum((stds > 0.05) & (stds <= 0.15)))
    low_conf  = int(np.sum(stds > 0.15))

    # Step 7: Print report
    banner("EXTERNAL VALIDATION RESULTS - CEFOTAXIME")

    print(f"\n  Dataset")
    print(f"  {'-'*50}")
    print(f"    Evaluated genomes:     {len(results)}")
    print(f"    True Resistant (1):    {tp + fn}")
    print(f"    True Susceptible (0):  {tn + fp}")
    print(f"    Actual prevalence:     {actual_prev:.1%}")
    print(f"    Mean predicted P(R):   {mean_pred_prev:.1%}")

    print(f"\n  Confusion Matrix")
    print(f"  {'-'*50}")
    print(f"                   Predicted")
    print(f"                   R      S")
    print(f"    Actual R:   {tp:>5}  {fn:>5}")
    print(f"    Actual S:   {fp:>5}  {tn:>5}")

    print(f"\n  Classification Metrics")
    print(f"  {'-'*50}")
    print(f"    Accuracy:              {accuracy:.4f}  ({accuracy:.1%})")
    if auc is not None:
        print(f"    ROC-AUC:               {auc:.4f}")
    print(f"    Sensitivity (Recall):  {sensitivity:.4f}  ({sensitivity:.1%})")
    print(f"    Specificity:           {specificity:.4f}  ({specificity:.1%})")
    print(f"    Precision (PPV):       {ppv:.4f}  ({ppv:.1%})")
    print(f"    NPV:                   {npv:.4f}  ({npv:.1%})")
    print(f"    F1 Score:              {f1:.4f}")
    print(f"    MCC:                   {_mcc:.4f}")

    print(f"\n  vs Training Test Set")
    print(f"  {'-'*50}")
    print(f"    Training accuracy:     {TRAINING_ACCURACY:.4f}  ({TRAINING_ACCURACY:.1%})")
    print(f"    External accuracy:     {accuracy:.4f}  ({accuracy:.1%})")
    if auc is not None:
        delta = auc - TRAINING_AUC
        print(f"    Training AUC:          {TRAINING_AUC:.4f}")
        print(f"    External AUC:          {auc:.4f}")
        print(f"    AUC delta:             {delta:+.4f}  ", end="")
        if delta >= -0.03:
            print("OK - good generalisation")
        elif delta >= -0.08:
            print("WARN - moderate distribution shift")
        else:
            print("FAIL - significant distribution shift, consider retraining")

    print(f"\n  Calibration")
    print(f"  {'-'*50}")
    print(f"    Actual resistance rate:  {actual_prev:.3f}")
    print(f"    Mean predicted P(R):     {mean_pred_prev:.3f}")
    print(f"    Calibration error:       {cal_error:.3f}  "
          + ("OK" if cal_error < 0.05 else ("WARN" if cal_error < 0.10 else "FAIL")))

    print(f"\n  Uncertainty Distribution")
    print(f"  {'-'*50}")
    print(f"    High confidence (std <= 0.05):  {high_conf:>4}  ({high_conf/len(results):.1%})")
    print(f"    Medium confidence (0.05-0.15):  {med_conf:>4}  ({med_conf/len(results):.1%})")
    print(f"    Low confidence  (std > 0.15):   {low_conf:>4}  ({low_conf/len(results):.1%})")

    # Step 8: Save outputs
    banner("Step 8 - Saving outputs")

    pred_csv = os.path.join(OUTPUT_DIR, f"bvbrc_predictions_{timestamp}.csv")
    fieldnames = ["genome_id", "genome_name", "raw_phenotype", "true_label",
                  "zone_value", "mean_prob", "std_prob", "pred_label", "correct"]
    with open(pred_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(results)
    print(f"  Per-sample predictions ->  {pred_csv}")

    summary = {
        "run_at":              datetime.now().isoformat(),
        "antibiotic":          ANTIBIOTIC,
        "genome_dir":          genome_dir,
        "intermediate_policy": intermediate_policy,
        "real_world_ratio":    real_world_ratio,
        "n_evaluated":         len(results),
        "n_resistant":         int(tp + fn),
        "n_susceptible":       int(tn + fp),
        "accuracy":            round(accuracy, 6),
        "roc_auc":             round(auc, 6) if auc is not None else None,
        "sensitivity":         round(sensitivity, 6),
        "specificity":         round(specificity, 6),
        "ppv":                 round(ppv, 6),
        "npv":                 round(npv, 6),
        "f1":                  round(f1, 6),
        "mcc":                 round(_mcc, 6),
        "calibration_error":   round(cal_error, 6),
        "confusion_matrix":    {"tp": tp, "tn": tn, "fp": fp, "fn": fn},
        "training_reference":  {"accuracy": TRAINING_ACCURACY, "roc_auc": TRAINING_AUC},
        "uncertainty": {
            "high_confidence_pct":   round(high_conf / len(results), 4),
            "medium_confidence_pct": round(med_conf  / len(results), 4),
            "low_confidence_pct":    round(low_conf  / len(results), 4),
        },
    }
    summary_json = os.path.join(OUTPUT_DIR, f"bvbrc_validation_summary_{timestamp}.json")
    with open(summary_json, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"  Summary JSON           ->  {summary_json}")

    banner("Validation complete")
    print(f"  All results in: {OUTPUT_DIR}\n")
    return summary


# ---------------------------------------------------------------------------
# Side-by-side comparison: balanced vs real-world
# ---------------------------------------------------------------------------

def run_comparison(genome_dir, intermediate_policy, limit, threshold):
    """Run validation twice (balanced + real-world 9:1) and print a comparison table."""
    banner("COMPARISON MODE: Balanced vs Real-World Prevalence")
    print("  Running balanced split (50 / 50)...")
    s_balanced = run_validation(
        genome_dir=genome_dir,
        intermediate_policy=intermediate_policy,
        real_world_ratio=False,
        dry_run=False,
        limit=limit,
        threshold=threshold,
    )

    print("\n  Running real-world split (9:1 S:R)...")
    s_real = run_validation(
        genome_dir=genome_dir,
        intermediate_policy=intermediate_policy,
        real_world_ratio=True,
        dry_run=False,
        limit=limit,
        threshold=threshold,
    )

    if not s_balanced or not s_real:
        print("  Comparison aborted — one of the runs returned no results.")
        return

    banner("COMPARISON RESULTS")
    metrics = [
        ("accuracy",          "Accuracy"),
        ("roc_auc",           "ROC-AUC"),
        ("sensitivity",       "Sensitivity (recall)"),
        ("specificity",       "Specificity"),
        ("ppv",               "PPV (precision)"),
        ("npv",               "NPV"),
        ("f1",                "F1"),
        ("mcc",               "MCC"),
        ("calibration_error", "Calibration error"),
    ]
    col_w = 22
    print(f"\n  {'Metric':<{col_w}}  {'Balanced (50/50)':>16}  {'Real-world (9:1)':>16}  {'Delta':>10}")
    print(f"  {'-'*(col_w + 48)}")
    for key, label in metrics:
        v_bal  = s_balanced.get(key)
        v_real = s_real.get(key)
        if v_bal is None or v_real is None:
            print(f"  {label:<{col_w}}  {'N/A':>16}  {'N/A':>16}  {'':>10}")
            continue
        delta = v_real - v_bal
        flag  = "  " if abs(delta) < 0.03 else ("↑ " if delta > 0 else "↓ ")
        print(f"  {label:<{col_w}}  {v_bal:>16.4f}  {v_real:>16.4f}  {flag}{delta:+.4f}")

    print(f"\n  Sample sizes")
    print(f"  {'Balanced n':<{col_w}}  {s_balanced['n_evaluated']:>16}")
    print(f"  {'Real-world n':<{col_w}}  {s_real['n_evaluated']:>16}")
    print(f"  {'Balanced prevalence':<{col_w}}  {s_balanced['n_resistant'] / s_balanced['n_evaluated']:>15.1%}")
    print(f"  {'Real-world prevalence':<{col_w}}  {s_real['n_resistant'] / s_real['n_evaluated']:>15.1%}")
    print()
    print("  KEY TAKEAWAY:")
    ppv_drop = s_real["ppv"] - s_balanced["ppv"]
    npv_drop = s_real["npv"] - s_balanced["npv"]
    print(f"    PPV drop under real-world prevalence: {ppv_drop:+.3f}")
    print(f"    NPV change under real-world prevalence: {npv_drop:+.3f}")
    if s_real["ppv"] < 0.70:
        print("    WARNING: PPV < 70% at real-world prevalence — consider raising threshold.")
    else:
        print("    PPV acceptable at real-world prevalence.")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="BactoAI — External validation against BVBRC dataset",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--genome-dir",
        default=DEFAULT_GENOME_DIR,
        help=f"Folder containing BVBRC genome .fna files (default: {DEFAULT_GENOME_DIR})",
    )
    parser.add_argument(
        "--intermediate",
        choices=["resistant", "susceptible", "drop"],
        default="resistant",
        help="How to handle Intermediate phenotype rows (default: resistant)",
    )
    parser.add_argument(
        "--real-world-ratio",
        action="store_true",
        help="Downsample Susceptible to 9:1 S:R ratio to simulate real prevalence",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Sample N genomes for fast validation (e.g. 200)",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.20,
        help="Decision threshold for resistance call (default: 0.20 for Cefotaxime)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse labels and match files but skip inference",
    )
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Run BOTH balanced and real-world splits and print a side-by-side comparison",
    )
    args = parser.parse_args()

    if args.compare:
        run_comparison(
            genome_dir          = args.genome_dir,
            intermediate_policy = args.intermediate,
            limit               = args.limit,
            threshold           = args.threshold,
        )
    else:
        run_validation(
            genome_dir          = args.genome_dir,
            intermediate_policy = args.intermediate,
            real_world_ratio    = args.real_world_ratio,
            dry_run             = args.dry_run,
            limit               = args.limit,
            threshold           = args.threshold,
        )


if __name__ == "__main__":
    main()
