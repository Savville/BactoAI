"""
BactoAI — Download BVBRC Genomes via Public API (Parallel)
===========================================================
Downloads genome FASTA files directly from the BV-BRC public REST API
(no CLI tool or login required) using parallel threads for speed.

Reads the missing genome IDs file produced by validate_bvbrc.py --dry-run
and saves each genome as data/bvbrc_genomes/<genome_id>.fna

Usage
-----
  # Download all missing genomes (auto-finds latest missing_genome_ids file):
  .venv\\Scripts\\python.exe scripts/download_bvbrc_genomes.py

  # Specify a particular IDs file:
  .venv\\Scripts\\python.exe scripts/download_bvbrc_genomes.py --ids validation_results\\missing_genome_ids_20260912_144908.txt

  # Limit to first N genomes (useful for a quick test):
  .venv\\Scripts\\python.exe scripts/download_bvbrc_genomes.py --limit 20

  # Control parallelism (default 8 workers):
  .venv\\Scripts\\python.exe scripts/download_bvbrc_genomes.py --workers 12

  # Resume — skip IDs already downloaded (automatic):
  .venv\\Scripts\\python.exe scripts/download_bvbrc_genomes.py

API endpoint used:
  https://www.bv-brc.org/api/genome_sequence/?eq(genome_id,<ID>)&http_accept=application/dna+fasta

Developer: BactoAI Team
Created:   2026-09-12
"""

import os
import sys
import glob
import time
import argparse
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta

import requests

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
PROJECT_ROOT       = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VALIDATION_RESULTS = os.path.join(PROJECT_ROOT, "validation_results")
OUTPUT_DIR         = os.path.join(PROJECT_ROOT, "data", "bvbrc_genomes")
os.makedirs(OUTPUT_DIR, exist_ok=True)

BVBRC_API = "https://www.bv-brc.org/api/genome_sequence/"

# ---------------------------------------------------------------------------
# Download helpers
# ---------------------------------------------------------------------------

def find_latest_ids_file():
    """Auto-locate the most recently created missing_genome_ids_*.txt file."""
    pattern = os.path.join(VALIDATION_RESULTS, "missing_genome_ids_*.txt")
    files = sorted(glob.glob(pattern), reverse=True)
    if not files:
        return None
    return files[0]


def download_genome(genome_id, session, timeout=60, retries=3):
    """
    Fetch FASTA for genome_id from BV-BRC API.
    Returns FASTA text string or None on failure.
    """
    url = (f"{BVBRC_API}?eq(genome_id,{genome_id})"
           f"&http_accept=application/dna+fasta")

    for attempt in range(1, retries + 1):
        try:
            r = session.get(url, timeout=timeout)
            if r.status_code == 200 and r.text.strip().startswith(">"):
                return r.text
            elif r.status_code == 200:
                # Got 200 but empty / unexpected body
                return None
            elif r.status_code == 429:
                # Rate-limited — wait and retry
                wait = 10 * attempt
                print(f"    [RATE LIMIT] Waiting {wait}s before retry {attempt}/{retries}")
                time.sleep(wait)
            else:
                print(f"    [HTTP {r.status_code}] {genome_id} (attempt {attempt})")
                if attempt < retries:
                    time.sleep(2)
        except requests.exceptions.Timeout:
            print(f"    [TIMEOUT] {genome_id} (attempt {attempt}/{retries})")
            if attempt < retries:
                time.sleep(5)
        except requests.exceptions.RequestException as exc:
            print(f"    [REQUEST ERROR] {genome_id}: {exc} (attempt {attempt}/{retries})")
            if attempt < retries:
                time.sleep(5)
        except Exception as exc:
            print(f"    [ERROR] {genome_id}: {exc} (attempt {attempt}/{retries})")
            if attempt < retries:
                time.sleep(5)

    return None


def banner(text, width=62):
    print(f"\n{'='*width}\n  {text}\n{'='*width}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _worker(args):
    """Thread worker: download one genome and save it. Returns (genome_id, ok)."""
    genome_id, output_dir, session, lock = args
    out_path = os.path.join(output_dir, f"{genome_id}.fna")
    fasta = download_genome(genome_id, session, timeout=60)
    if fasta:
        with lock:
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(fasta)
        return genome_id, True
    return genome_id, False


def run_download(ids_file, output_dir, limit, workers, batch_size, pause_between_batches):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    banner("BactoAI — BVBRC Genome Downloader (Parallel)")
    print(f"  IDs file:    {ids_file}")
    print(f"  Output dir:  {output_dir}")
    print(f"  Limit:       {limit if limit else 'all'}")
    print(f"  Workers:     {workers} parallel threads")
    print(f"  Batch size:  {batch_size} (pause {pause_between_batches}s between batches)")

    # Load IDs
    with open(ids_file, encoding="utf-8") as f:
        all_ids = [line.strip() for line in f if line.strip()]

    print(f"\n  Total IDs in file:  {len(all_ids)}")

    # Skip already downloaded
    existing = set(
        fname.rsplit(".", 1)[0]
        for fname in os.listdir(output_dir)
        if fname.endswith((".fna", ".fasta", ".fa"))
    )
    todo = [gid for gid in all_ids if gid not in existing]
    if limit:
        todo = todo[:limit]

    print(f"  Already downloaded: {len(existing)}")
    print(f"  To download now:    {len(todo)}")

    if not todo:
        print("\n  Nothing to do — all genomes already downloaded.")
        return

    # Estimate time
    secs_per_genome = 6.5 / workers   # empirically ~6.5s per genome sequentially
    eta_total = timedelta(seconds=int(len(todo) * secs_per_genome))
    print(f"  Estimated time:     ~{eta_total}  (at {workers} workers)")

    # Shared session + write lock
    session = requests.Session()
    session.headers.update({
        "User-Agent": "BactoAI-Validator/1.0 (research)",
        "Accept": "application/dna+fasta",
    })
    lock = threading.Lock()

    n_ok, n_fail = 0, 0
    failed_ids = []
    start_time = datetime.now()

    banner(f"Downloading {len(todo)} genomes with {workers} threads")

    # Process in batches so we can pause between them
    for batch_start in range(0, len(todo), batch_size):
        batch = todo[batch_start:batch_start + batch_size]
        batch_args = [(gid, output_dir, session, lock) for gid in batch]

        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {executor.submit(_worker, a): a[0] for a in batch_args}
            for future in as_completed(futures):
                genome_id, ok = future.result()
                done = n_ok + n_fail + 1
                elapsed = datetime.now() - start_time
                rate = done / elapsed.total_seconds() if elapsed.total_seconds() > 0 else 0
                remaining = len(todo) - (batch_start + done)
                eta_secs = remaining / rate if rate > 0 else 0
                eta = str(timedelta(seconds=int(eta_secs)))

                status = "OK  " if ok else "FAIL"
                print(f"  [{batch_start + done:>4}/{len(todo)}]  {genome_id}  "
                      f"{status}  (rate: {rate:.1f}/s  ETA: {eta})")
                if ok:
                    n_ok += 1
                else:
                    n_fail += 1
                    failed_ids.append(genome_id)

        # Pause between batches (skip after last batch)
        if batch_start + batch_size < len(todo):
            print(f"\n  [BATCH PAUSE] {pause_between_batches}s after "
                  f"{batch_start + len(batch)} downloads...\n")
            time.sleep(pause_between_batches)

    # Save failed IDs for retry
    if failed_ids:
        failed_file = os.path.join(VALIDATION_RESULTS, f"failed_genome_ids_{timestamp}.txt")
        with open(failed_file, "w") as f:
            f.write("\n".join(failed_ids))

    # Final summary
    banner("Download complete")
    total_time = datetime.now() - start_time
    print(f"  Downloaded:    {n_ok}")
    print(f"  Failed:        {n_fail}")
    print(f"  Total time:    {total_time}")
    print(f"  Output dir:    {output_dir}")
    if failed_ids:
        print(f"  Failed IDs  -> {failed_file}")
        print(f"  Retry with:    .venv\\Scripts\\python.exe scripts/download_bvbrc_genomes.py --ids {failed_file}")

    print(f"\n  Run validation now:")
    print(f"    .venv\\Scripts\\python.exe scripts/validate_bvbrc.py")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Download BVBRC genome FASTA files via public API (parallel)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--ids",
        default=None,
        help="Path to missing_genome_ids_*.txt file (auto-detected if omitted)",
    )
    parser.add_argument(
        "--output-dir",
        default=OUTPUT_DIR,
        help=f"Where to save .fna files (default: {OUTPUT_DIR})",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Download only the first N genomes (useful for testing)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=8,
        help="Number of parallel download threads (default: 8)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=200,
        help="Pause after every N downloads to avoid rate-limiting (default: 200)",
    )
    parser.add_argument(
        "--batch-pause",
        type=float,
        default=10.0,
        help="Seconds to pause between batches (default: 10)",
    )
    args = parser.parse_args()

    ids_file = args.ids
    if not ids_file:
        ids_file = find_latest_ids_file()
        if not ids_file:
            print("ERROR: No missing_genome_ids_*.txt file found in validation_results/")
            print("Run: .venv\\Scripts\\python.exe scripts/validate_bvbrc.py --dry-run")
            sys.exit(1)
        print(f"Auto-detected IDs file: {ids_file}")

    if not os.path.exists(ids_file):
        print(f"ERROR: IDs file not found: {ids_file}")
        sys.exit(1)

    run_download(
        ids_file              = ids_file,
        output_dir            = args.output_dir,
        limit                 = args.limit,
        workers               = args.workers,
        batch_size            = args.batch_size,
        pause_between_batches = args.batch_pause,
    )


if __name__ == "__main__":
    main()
