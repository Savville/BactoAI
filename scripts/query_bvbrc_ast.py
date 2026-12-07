"""
BactoAI — Query BV-BRC for ciprofloxacin / meropenem AST phenotypes
====================================================================
BV-BRC (bv-brc.org) exposes AST phenotypes through the public ``genome_amr``
endpoint. The copy already in this repository (``data/BVBRC_genome_amr.csv``)
is cefotaxime-only, *E. coli*-only and European. This script pulls the missing
quinolone and carbapenem records for the target species, derives S/R labels
from explicit phenotypes or from EUCAST disk/MIC measurements, and writes
pipeline-ready metadata plus a genome-ID list for ``download_bvbrc_genomes.py``.

No login is required. Requests are rate-limited politely and resumable.

EUCAST breakpoints used (DATASET_ORGANISMS_AND_AMR_ACQUISITION_STRATEGY.md §5.2):
  meropenem     MIC  S <= 2 mg/L, R > 8      | disk  S >= 22 mm, R < 16 mm
  ciprofloxacin MIC  S <= 0.25 mg/L, R > 0.5 | disk  S >= 25 mm, R < 22 mm
  cefotaxime    disk S >= 20 mm, R < 17 mm   | MIC   S <= 1 mg/L, R > 2

Usage
-----
  python scripts/query_bvbrc_ast.py --antibiotic ciprofloxacin
  python scripts/query_bvbrc_ast.py --antibiotic meropenem --taxon-id 573
  python scripts/query_bvbrc_ast.py --antibiotic ciprofloxacin --dry-run
  python scripts/query_bvbrc_ast.py --antibiotic meropenem --max-records 20000
"""

import os
import sys
import time
import argparse
import urllib.parse
from datetime import datetime

import requests

# ---------------------------------------------------------------------------
# Paths / endpoints
# ---------------------------------------------------------------------------
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
OUT_DIR = os.path.join(DATA_DIR, "bvbrc_ast")
os.makedirs(OUT_DIR, exist_ok=True)

AMR_API = "https://www.bvbrc.org/api/genome_amr/"

# Target species (NCBI taxon IDs) from the acquisition strategy
TARGET_TAXA = {
    "562": "Escherichia coli",
    "573": "Klebsiella pneumoniae",
    "470": "Acinetobacter baumannii",
    "287": "Pseudomonas aeruginosa",
    "1387": "Salmonella enterica",
}

# EUCAST breakpoints
DISK_BP = {            # mm: (susceptible_if_ge, resistant_if_lt)
    "meropenem": (22.0, 16.0),
    "ciprofloxacin": (25.0, 22.0),
    "cefotaxime": (20.0, 17.0),
}
MIC_BP = {             # mg/L: (susceptible_if_le, resistant_if_gt)
    "meropenem": (2.0, 8.0),
    "ciprofloxacin": (0.25, 0.5),
    "cefotaxime": (1.0, 2.0),
}

OUTPUT_COLS = [
    "target_acc", "taxgroup_name", "antibiotic", "phenotype", "asm_acc",
    "resistant", "measurement_value", "measurement_unit",
    "laboratory_typing_method", "testing_standard", "pubmed", "label_source",
]


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
def fetch_page(antibiotic, taxon_id=None, limit=500, offset=0, timeout=60):
    """Fetch one page of genome_amr records."""
    query = f"eq(antibiotic,{antibiotic})"
    if taxon_id:
        query += f"&eq(taxon_id,{taxon_id})"
    query += f"&limit({limit})&offset({offset})"
    url = AMR_API + "?" + query
    r = requests.get(url, headers={"Accept": "application/json"}, timeout=timeout)
    if r.status_code == 429:
        wait = 10
        print(f"  [RATE LIMIT] waiting {wait}s", flush=True)
        time.sleep(wait)
        return fetch_page(antibiotic, taxon_id, limit, offset, timeout)
    r.raise_for_status()
    return r.json()


def normalise(record):
    """Lower-case keys and map BV-BRC field aliases to a stable set."""
    r = {str(k).strip().lower(): v for k, v in record.items()}

    def pick(*names):
        for n in names:
            if n in r and r[n] not in (None, ""):
                return r[n]
        return ""

    return {
        "genome_id": str(pick("genome_id", "genome id", "id")).strip(),
        "genome_name": str(pick("genome_name", "genome name", "name")).strip(),
        "taxon_id": str(pick("taxon_id", "taxon id")).strip(),
        "antibiotic": str(pick("antibiotic")).strip().lower(),
        "phenotype": str(pick("resistant_phenotype", "phenotype", "resistant phenotype")).strip(),
        "measurement": str(pick("measurement")).strip(),
        "measurement_sign": str(pick("measurement_sign", "measurement sign")).strip(),
        "measurement_value": str(pick("measurement_value", "measurement value")).strip(),
        "measurement_unit": str(pick("measurement_unit", "measurement unit")).strip(),
        "method": str(pick("laboratory_typing_method", "laboratory typing method")).strip(),
        "standard": str(pick("testing_standard", "testing standard")).strip(),
        "pubmed": str(pick("pubmed", "pubmed_id", "publication")).strip(),
    }


# ---------------------------------------------------------------------------
# Labelling
# ---------------------------------------------------------------------------
def _to_float(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def label_record(rec, antibiotic, intermediate="resistant", keep_atu=False):
    """Return (resistant, phenotype, label_source) or (None, None, reason)."""
    phen = (rec["phenotype"] or "").strip().lower()
    method = (rec["method"] or "").lower()
    unit = (rec["measurement_unit"] or "").lower()
    value = _to_float(rec["measurement_value"])

    # 1. Explicit phenotype wins
    if phen in ("resistant", "r"):
        return 1, "resistant", "explicit"
    if phen in ("susceptible", "s"):
        return 0, "susceptible", "explicit"
    if phen in ("intermediate", "i"):
        if intermediate == "resistant":
            return 1, "intermediate", "explicit"
        if intermediate == "susceptible":
            return 0, "intermediate", "explicit"
        return None, None, "intermediate-dropped"

    # 2. Derive from a measurement
    if value is None:
        return None, None, "no-measurement"

    is_disk = ("disk" in method) or ("disk" in unit) or ("zone" in method)
    if is_disk and antibiotic in DISK_BP:
        s_ge, r_lt = DISK_BP[antibiotic]
        if value >= s_ge:
            return 0, "susceptible", f"disk_{value:g}mm"
        if value < r_lt:
            return 1, "resistant", f"disk_{value:g}mm"
        # area of technical uncertainty
        if keep_atu:
            return 1, "intermediate", f"disk_{value:g}mm_ATU"
        return None, None, "disk-ATU"
    if (not is_disk) and antibiotic in MIC_BP:
        s_le, r_gt = MIC_BP[antibiotic]
        if value <= s_le:
            return 0, "susceptible", f"MIC_{value:g}mg/L"
        if value > r_gt:
            return 1, "resistant", f"MIC_{value:g}mg/L"
        if keep_atu:
            return 1, "intermediate", f"MIC_{value:g}mg_L_ATU"
        return None, None, "MIC-ATU"

    return None, None, "unmapped-method"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--antibiotic", required=True,
                    choices=["ciprofloxacin", "meropenem", "cefotaxime"])
    ap.add_argument("--taxon-id", default=None,
                    help="Restrict to one NCBI taxon ID (e.g. 562, 573, 470, 287, 1387)")
    ap.add_argument("--taxa", default=",".join(TARGET_TAXA.keys()),
                    help="Comma-separated taxon IDs (default: all target species)")
    ap.add_argument("--max-records", type=int, default=50000,
                    help="Stop after this many raw records (default 50000)")
    ap.add_argument("--page-size", type=int, default=500)
    ap.add_argument("--intermediate", choices=["resistant", "susceptible", "drop"],
                    default="resistant")
    ap.add_argument("--keep-atu", action="store_true",
                    help="Keep area-of-technical-uncertainty measurements as intermediate")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    print("=" * 70)
    print("  BACTOAI — BV-BRC AST QUERY")
    print(f"  {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print("=" * 70)
    print(f"  Antibiotic:    {args.antibiotic}")
    print(f"  Taxa:          {args.taxa}")
    print(f"  Max records:   {args.max_records}")

    taxa = [t.strip() for t in args.taxa.split(",") if t.strip()]
    if args.taxon_id:
        taxa = [args.taxon_id]

    rows, seen_ids = [], set()
    n_raw = 0
    reasons = {}

    for taxon in taxa:
        offset = 0
        while offset < args.max_records:
            try:
                data = fetch_page(args.antibiotic, taxon,
                                  limit=args.page_size, offset=offset)
            except Exception as exc:
                print(f"  [ERROR] taxon {taxon} offset {offset}: {exc}")
                break
            if not isinstance(data, list) or not data:
                break

            for raw in data:
                n_raw += 1
                rec = normalise(raw)
                rec["taxon_id"] = rec["taxon_id"] or taxon
                res, pheno, src = label_record(rec, args.antibiotic,
                                               intermediate=args.intermediate,
                                               keep_atu=args.keep_atu)
                if res is None:
                    reasons[src] = reasons.get(src, 0) + 1
                    continue
                gid = rec["genome_id"]
                if not gid or gid in seen_ids:
                    reasons["duplicate"] = reasons.get("duplicate", 0) + 1
                    continue
                seen_ids.add(gid)
                rows.append({
                    "target_acc": gid,
                    "taxgroup_name": TARGET_TAXA.get(taxon, rec["genome_name"]),
                    "antibiotic": args.antibiotic,
                    "phenotype": pheno,
                    "asm_acc": gid,
                    "resistant": res,
                    "measurement_value": rec["measurement_value"],
                    "measurement_unit": rec["measurement_unit"],
                    "laboratory_typing_method": rec["method"],
                    "testing_standard": rec["standard"],
                    "pubmed": rec["pubmed"],
                    "label_source": src,
                })

            offset += len(data)
            print(f"  taxon {taxon}: {n_raw} raw, {len(rows)} usable, "
                  f"offset {offset}", flush=True)
            if len(data) < args.page_size:
                break
            time.sleep(0.2)

    print(f"\n  Raw records:     {n_raw}")
    print(f"  Usable records:  {len(rows)}")
    print(f"  Dropped:         {reasons}")

    if not rows:
        print("  No usable records returned.")
        return 1

    import pandas as pd
    df = pd.DataFrame(rows)
    n_r = int((df.resistant == 1).sum())
    n_s = int((df.resistant == 0).sum())
    print(f"  Balance:         {n_r} resistant / {n_s} susceptible")
    print("  By species:")
    for sp, n in df.taxgroup_name.value_counts().items():
        print(f"    {sp}: {n}")

    if args.dry_run:
        print("\n  Dry run — no files written.")
        return 0

    os.makedirs(OUT_DIR, exist_ok=True)
    out_csv = os.path.join(OUT_DIR, f"bvbrc_{args.antibiotic}.csv")
    df.to_csv(out_csv, index=False)
    print(f"\n  [SAVED] {out_csv} ({len(df)} rows)")

    ids_file = os.path.join(OUT_DIR, f"bvbrc_{args.antibiotic}_genome_ids.txt")
    with open(ids_file, "w") as f:
        f.write("\n".join(df["asm_acc"].tolist()))
    print(f"  [SAVED] {ids_file} ({len(df)} genome IDs)")

    print("\n  Next: download the genomes, then copy them into data/genomes/")
    print(f"    python scripts/download_bvbrc_genomes.py --ids {ids_file} "
          f"--output-dir data/bvbrc_genomes_{args.antibiotic} --workers 8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
