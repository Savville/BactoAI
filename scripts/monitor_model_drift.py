"""
BactoAI — Model Drift Monitor
==============================
Reads lab-confirmed feedback from Supabase and reports whether the model
is still accurate in real clinical use, compared to the training baseline.

This is the correct use of the feedback table.
Clinician genome files are NOT stored (patient data privacy). The feedback
table only stores: prediction label vs confirmed lab label.

When this script reports drift, it means you should retrain offline using
fresh NCBI / BV-BRC public genomic data (not the clinician uploads).

Usage
-----
  .venv\\Scripts\\python.exe scripts/monitor_model_drift.py

  # Show only antibiotics with issues
  .venv\\Scripts\\python.exe scripts/monitor_model_drift.py --issues-only

  # Set a custom accuracy warning threshold (default 0.80)
  .venv\\Scripts\\python.exe scripts/monitor_model_drift.py --warn-at 0.75

Developer: BactoAI Team
Created:   2026-09-24
"""

import os
import sys
import json
import argparse
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR   = PROJECT_ROOT / "validation_results"
OUTPUT_DIR.mkdir(exist_ok=True)

# Training-set baseline accuracies (from models_v4 summary JSONs)
# Update these after each offline retrain.
BASELINES = {
    "meropenem":     {"accuracy": 0.786, "roc_auc": 0.872},
    "ciprofloxacin": {"accuracy": 0.786, "roc_auc": 0.872},
    "cefotaxime":    {"accuracy": 0.786, "roc_auc": 0.872},
}

WARN_AT_DEFAULT   = 0.80   # Warn if feedback accuracy drops below this
RETRAIN_AT_DEFAULT = 0.70  # Strongly recommend retrain below this


# ---------------------------------------------------------------------------
# Supabase
# ---------------------------------------------------------------------------

def get_supabase():
    from supabase import create_client
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    if not url or not key:
        print("ERROR: SUPABASE_URL and SUPABASE_KEY env vars must be set.")
        sys.exit(1)
    return create_client(url, key)


def fetch_feedback(sb):
    """Pull all feedback rows from Supabase."""
    result = sb.table("feedback").select(
        "id, antibiotic, predicted_label, actual_label, created_at"
    ).execute()
    return result.data or []


# ---------------------------------------------------------------------------
# Per-antibiotic stats
# ---------------------------------------------------------------------------

def compute_stats(rows):
    """
    Returns dict: antibiotic -> {total, correct, wrong, accuracy,
                                  false_positives, false_negatives}
    """
    stats = {}
    for row in rows:
        ab   = row["antibiotic"].lower()
        pred = row["predicted_label"]
        actual = row["actual_label"]

        if ab not in stats:
            stats[ab] = {
                "antibiotic": ab,
                "total":           0,
                "correct":         0,
                "wrong":           0,
                "false_positives": 0,  # model: RESISTANT, lab: SUSCEPTIBLE
                "false_negatives": 0,  # model: SUSCEPTIBLE, lab: RESISTANT
                "rows": [],
            }

        s = stats[ab]
        s["total"] += 1
        if pred == actual:
            s["correct"] += 1
        else:
            s["wrong"] += 1
            if pred == "RESISTANT" and actual == "SUSCEPTIBLE":
                s["false_positives"] += 1
            elif pred == "SUSCEPTIBLE" and actual == "RESISTANT":
                s["false_negatives"] += 1

        s["rows"].append(row)

    for s in stats.values():
        s["accuracy"] = s["correct"] / s["total"] if s["total"] else None

    return stats


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def print_report(stats, warn_at, retrain_at, baselines, issues_only=False):
    width = 62
    print(f"\n{'='*width}")
    print(f"  BactoAI — Model Drift Report")
    print(f"  Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"{'='*width}")

    if not stats:
        print("\n  No feedback data yet.")
        print("  Clinicians can submit confirmed lab results through the app.")
        print("  This script will flag drift once enough data is collected.\n")
        return []

    alerts = []

    for ab, s in sorted(stats.items()):
        total    = s["total"]
        correct  = s["correct"]
        wrong    = s["wrong"]
        fp       = s["false_positives"]
        fn       = s["false_negatives"]
        acc      = s["accuracy"]
        baseline = baselines.get(ab, {}).get("accuracy")

        # Determine status
        if acc is None:
            status = "NO DATA"
            flag   = "  "
        elif acc < retrain_at:
            status = "RETRAIN NEEDED"
            flag   = "!!"
            alerts.append((ab, acc, status))
        elif acc < warn_at:
            status = "WARNING"
            flag   = "! "
            alerts.append((ab, acc, status))
        else:
            status = "OK"
            flag   = "  "

        if issues_only and status == "OK":
            continue

        print(f"\n  {flag} {ab.upper()} — {status}")
        print(f"  {'-'*50}")
        print(f"    Confirmed feedback samples:  {total}")
        print(f"    Correct predictions:         {correct}  ({correct/total:.1%})" if total else "")
        print(f"    Wrong predictions:           {wrong}  ({wrong/total:.1%})" if total else "")
        print(f"      ↳ False positives (R→S):   {fp}  — overtreated?")
        print(f"      ↳ False negatives (S→R):   {fn}  — undertreated? (critical)")

        if acc is not None:
            print(f"\n    Feedback accuracy:   {acc:.1%}")
        if baseline is not None and acc is not None:
            delta = acc - baseline
            trend = "↑" if delta > 0 else "↓"
            print(f"    Training baseline:   {baseline:.1%}")
            print(f"    Drift:               {trend} {abs(delta):.1%}  ", end="")
            if abs(delta) < 0.03:
                print("(stable)")
            elif delta < 0:
                print("(model degraded in clinical use)")
            else:
                print("(model better than expected)")

        # Minimum sample size warning
        if total < 20:
            print(f"\n    NOTE: Only {total} confirmed samples — not statistically reliable yet.")
            print(f"    Need at least 20 samples for a meaningful drift estimate.")

    # Summary
    print(f"\n{'='*width}")
    if not alerts:
        print("  STATUS: All antibiotics within acceptable range.")
        print(f"  Next check: run this script again after more feedback accumulates.")
    else:
        print("  ALERTS:")
        for ab, acc, status in alerts:
            print(f"    {ab:15s}  {status}  (feedback accuracy: {acc:.1%})")
        print()
        print("  ACTION: Retrain with fresh NCBI/BV-BRC data. Run:")
        print("    python bactoai_pipeline.py --train")
        print("    (or target one antibiotic: --antibiotic cefotaxime)")
    print(f"{'='*width}\n")

    return alerts


# ---------------------------------------------------------------------------
# Save JSON report
# ---------------------------------------------------------------------------

def save_report(stats, alerts, warn_at, retrain_at):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report = {
        "generated_at": datetime.now().isoformat(),
        "warn_threshold":    warn_at,
        "retrain_threshold": retrain_at,
        "antibiotics": {
            ab: {
                "total":           s["total"],
                "correct":         s["correct"],
                "wrong":           s["wrong"],
                "false_positives": s["false_positives"],
                "false_negatives": s["false_negatives"],
                "accuracy":        round(s["accuracy"], 4) if s["accuracy"] is not None else None,
            }
            for ab, s in stats.items()
        },
        "alerts": [{"antibiotic": ab, "accuracy": acc, "status": status}
                   for ab, acc, status in alerts],
    }
    path = OUTPUT_DIR / f"drift_report_{timestamp}.json"
    with open(path, "w") as f:
        json.dump(report, f, indent=2)
    print(f"  Report saved -> {path}\n")
    return path


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="BactoAI — Check model accuracy from clinician feedback",
    )
    parser.add_argument(
        "--warn-at",
        type=float,
        default=WARN_AT_DEFAULT,
        help=f"Feedback accuracy below this triggers a warning (default: {WARN_AT_DEFAULT})",
    )
    parser.add_argument(
        "--retrain-at",
        type=float,
        default=RETRAIN_AT_DEFAULT,
        help=f"Feedback accuracy below this means retrain urgently (default: {RETRAIN_AT_DEFAULT})",
    )
    parser.add_argument(
        "--issues-only",
        action="store_true",
        help="Only print antibiotics with warnings or retrain alerts",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Do not save the JSON report file",
    )
    args = parser.parse_args()

    sb       = get_supabase()
    rows     = fetch_feedback(sb)
    stats    = compute_stats(rows)
    alerts   = print_report(stats, args.warn_at, args.retrain_at, BASELINES, args.issues_only)

    if not args.no_save and stats:
        save_report(stats, alerts, args.warn_at, args.retrain_at)


if __name__ == "__main__":
    main()
