"""
BactoAI — Download the baseline NCBI genome corpus in-cloud
=============================================================
The deployed models were trained on the 600-row NCBI metadata files. To
retrain in Colab/cloud without uploading ~8 GB of FASTAs, this script reads
the accessions from data/metadata_{meropenem,ciprofloxacin,cefotaxime}.csv
and downloads each assembly directly from the NCBI Datasets v2 API into
data/genomes/{asm_acc}.fna.

Run this BEFORE enrich_kenya_genomes.py / bactoai_pipeline.py --train so the
full baseline corpus is present alongside any newly downloaded isolates.

Usage
-----
  python scripts/download_baseline_genomes.py                 # all accessions
  python scripts/download_baseline_genomes.py --workers 8
  python scripts/download_baseline_genomes.py --limit 20      # smoke test
  python scripts/download_baseline_genomes.py --dry-run       # list accessions

Notes
-----
* Resumable: existing non-empty .fna files are skipped.
* NCBI Datasets v2 endpoint:
    GET /datasets/v2/genome/accession/{asm_acc}/download?include_annotation_type=GENOME_FASTA
  returns a zip; the first FASTA member is written out as {asm_acc}.fna.
* The metadata references ~1,673 unique accessions across the three drugs
  (1,524 are present locally, 149 are missing even on the local disk), so a
  full cloud download is the only way to guarantee the training corpus is
  complete and reproducible.
"""

import os
import io
import sys
import time
import zipfile
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
GENOMES_DIR = os.path.join(DATA_DIR, "genomes")
METADATA_FILES = [
    os.path.join(DATA_DIR, "metadata_meropenem.csv"),
    os.path.join(DATA_DIR, "metadata_ciprofloxacin.csv"),
    os.path.join(DATA_DIR, "metadata_cefotaxime.csv"),
]

DOWNLOAD_URL = (
    "https://api.ncbi.nlm.nih.gov/datasets/v2/genome/accession/"
    "{acc}/download?include_annotation_type=GENOME_FASTA"
)

# ---------------------------------------------------------------------------
# Accession collection
# ---------------------------------------------------------------------------
def collect_accessions(metadata_files=None):
    """Return the ordered unique asm_acc values referenced by the metadata."""
    import pandas as pd

    accs, seen = [], set()
    for path in metadata_files or METADATA_FILES:
        if not os.path.exists(path):
            print(f"  [WARN] missing metadata file: {path}")
            continue
        df = pd.read_csv(path)
        if "asm_acc" not in df.columns:
            print(f"  [WARN] no asm_acc column in {path}")
            continue
        for acc in df["asm_acc"].dropna().astype(str):
            acc = acc.strip()
            if acc and acc not in seen:
                seen.add(acc)
                accs.append(acc)
    return accs


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------
def download_one(acc, out_dir, timeout=120, retries=3):
    """Download one assembly. Returns (acc, ok, status)."""
    out_path = os.path.join(out_dir, f"{acc}.fna")
    if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
        return acc, True, "cached"

    url = DOWNLOAD_URL.format(acc=acc)
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, timeout=timeout)
            if r.status_code == 200:
                with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
                    fasta = [n for n in zf.namelist()
                             if n.lower().endswith((".fna", ".fa", ".fasta"))]
                    if fasta:
                        with open(out_path, "wb") as f:
                            f.write(zf.read(fasta[0]))
                        return acc, True, "ok"
                return acc, False, "no-fasta-in-zip"
            if r.status_code == 429:
                wait = min(30, 5 * attempt)
                print(f"    [RATE LIMIT] {acc} — waiting {wait}s", flush=True)
                time.sleep(wait)
            else:
                if attempt < retries:
                    time.sleep(2)
        except requests.exceptions.Timeout:
            if attempt < retries:
                time.sleep(3)
        except Exception as exc:
            if attempt < retries:
                time.sleep(3)
    return acc, False, "failed"


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workers", type=int, default=8,
                    help="Parallel download threads (default 8)")
    ap.add_argument("--limit", type=int, default=None,
                    help="Download only the first N accessions")
    ap.add_argument("--output-dir", default=GENOMES_DIR,
                    help=f"Destination (default {GENOMES_DIR})")
    ap.add_argument("--dry-run", action="store_true",
                    help="List accessions and exit")
    args = ap.parse_args()

    print("=" * 70)
    print("  BACTOAI — BASELINE GENOME DOWNLOAD (NCBI Datasets v2)")
    print("=" * 70)

    accs = collect_accessions()
    print(f"  Unique accessions in metadata: {len(accs)}")

    os.makedirs(args.output_dir, exist_ok=True)
    existing = sum(1 for a in accs
                   if os.path.exists(os.path.join(args.output_dir, f"{a}.fna"))
                   and os.path.getsize(os.path.join(args.output_dir, f"{a}.fna")) > 0)
    print(f"  Already present: {existing}")
    print(f"  To download: {len(accs) - existing}")

    if args.dry_run:
        for a in accs[:20]:
            print(f"    {a}")
        if len(accs) > 20:
            print(f"    ... and {len(accs) - 20} more")
        return 0

    todo = [a for a in accs
            if not (os.path.exists(os.path.join(args.output_dir, f"{a}.fna"))
                    and os.path.getsize(os.path.join(args.output_dir, f"{a}.fna")) > 0)]
    if args.limit:
        todo = todo[:args.limit]

    if not todo:
        print("\n  Nothing to download — baseline corpus already complete.")
        return 0

    print(f"\n  Downloading {len(todo)} genomes with {args.workers} workers...")
    t0 = time.time()
    ok = fail = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(download_one, a, args.output_dir): a for a in todo}
        for done, fut in enumerate(as_completed(futs), 1):
            acc, success, status = fut.result()
            ok += int(success)
            fail += int(not success)
            if done % 25 == 0 or done == len(todo):
                elapsed = time.time() - t0
                rate = done / elapsed if elapsed > 0 else 0
                eta = (len(todo) - done) / rate if rate > 0 else 0
                print(f"  [{done}/{len(todo)}] ok={ok} fail={fail} "
                      f"({rate:.2f}/s, ETA {eta:.0f}s)", flush=True)
            elif not success:
                print(f"    [FAIL] {acc} ({status})", flush=True)

    print(f"\n  Done: {ok} downloaded, {fail} failed, "
          f"{time.time() - t0:.0f}s total.")
    if fail:
        print("  Re-run the same command to resume (completed files are skipped).")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
