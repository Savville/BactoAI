# Regenerated metrics with 95% confidence intervals

**Generated:** 2026-11-07  
**Source:** `validation_results/test_predictions_{drug}_*.csv`  
**Method:** Wilson score interval for proportions; Hanley & McNeil (1982) delta-method approximation for AUC.  
**Machine-readable:** `validation_results/regenerated_metrics_ci.json`

These intervals supersede the `q24_ci_*` files, which were computed from the leaky `threshold_audit.py` split.

| Drug | n | AUC | 95% CI | Sensitivity | 95% CI | Specificity | 95% CI | PPV | NPV | VME | ME |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| Meropenem | 124 | 0.9421 | [0.9009, 0.9832] | 91.4% | [82.5%, 96.0%] | 87.0% | [75.6%, 93.6%] | 90.1% | 88.7% | 8.6% (6/70) | 13.0% (7/54) |
| Ciprofloxacin | 143 | 0.8773 | [0.8189, 0.9357] | 80.0% | [69.2%, 87.7%] | 83.6% | [73.4%, 90.3%] | 82.4% | 81.3% | 20.0% (14/70) | 16.4% (12/73) |
| Cefotaxime | 145 | 0.8723 | [0.8132, 0.9314] | 83.1% | [72.7%, 90.1%] | 74.3% | [63.4%, 82.9%] | 75.6% | 82.1% | 16.9% (12/71) | 25.7% (19/74) |

VME = very major error = FN / total resistant. ME = major error = FP / total susceptible.
