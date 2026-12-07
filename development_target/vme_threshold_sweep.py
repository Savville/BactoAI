"""
vme_threshold_sweep.py
Sweeps decision thresholds on the regenerated v4 holdout prediction CSVs
to show the Very Major Error (VME) vs Major Error (ME) trade-off per drug.
"""
import os
import pandas as pd
from sklearn.metrics import confusion_matrix, roc_auc_score

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FILES = {
    "meropenem":     os.path.join(ROOT, "validation_results", "test_predictions_meropenem_v4.csv"),
    "ciprofloxacin": os.path.join(ROOT, "validation_results", "test_predictions_ciprofloxacin_v4.csv"),
    "cefotaxime":    os.path.join(ROOT, "validation_results", "test_predictions_cefotaxime_v4.csv"),
}

THRESHOLDS = [0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60]


def main():
    for drug, path in FILES.items():
        if not os.path.exists(path):
            print(f"[SKIP] {drug}: {path} not found")
            continue
        df = pd.read_csv(path)
        y = df["true_label"].to_numpy()
        p = df["predicted_prob"].to_numpy()
        auc = roc_auc_score(y, p)

        print(f"\n=== {drug.upper()} (n={len(df)}, R={int(y.sum())}, S={int((y == 0).sum())}, AUC={auc:.4f}) ===")
        print(f"{'Thresh':>6}  {'TP':>4}  {'FN':>4}  {'TN':>4}  {'FP':>4}  {'VME%':>6}  {'ME%':>6}  {'Sens%':>6}  {'Spec%':>6}")
        for t in THRESHOLDS:
            pred = (p >= t).astype(int)
            tn, fp, fn, tp = confusion_matrix(y, pred).ravel()
            vme = fn / (tp + fn) * 100.0
            me = fp / (tn + fp) * 100.0
            sens = tp / (tp + fn) * 100.0
            spec = tn / (tn + fp) * 100.0
            marker = " <-- VME < 10%" if vme < 10.0 else ""
            print(f"{t:6.2f}  {tp:4d}  {fn:4d}  {tn:4d}  {fp:4d}  {vme:6.1f}  {me:6.1f}  {sens:6.1f}  {spec:6.1f}{marker}")


if __name__ == "__main__":
    main()
