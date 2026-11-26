"""
check_genome_overlap.py
Checks for genome accession duplicates across data subdirectories.
"""
import os
from collections import defaultdict, Counter

DIRS = {
    'genomes':       'data/genomes',
    'test_genomes':  'data/test_genomes',
    'train_genomes': 'data/train_genomes',
    'bvbrc_genomes': 'data/bvbrc_genomes',
}

EXTENSIONS = ('.fna.gz', '.fna', '.fasta', '.fa', '.fasta.gz', '.fa.gz')

def strip_ext(fname):
    for ext in sorted(EXTENSIONS, key=len, reverse=True):
        if fname.endswith(ext):
            return fname[:-len(ext)]
    return fname

acc_map = defaultdict(list)
for label, d in DIRS.items():
    if not os.path.exists(d):
        print(f"[SKIP] {d} not found")
        continue
    files = os.listdir(d)
    print(f"[OK]   {d}: {len(files)} files")
    for fname in files:
        base = strip_ext(fname)
        acc_map[base].append(label)

print(f"\nTotal unique accessions across all dirs: {len(acc_map)}")

dupes = {acc: locs for acc, locs in acc_map.items() if len(set(locs)) > 1}
print(f"Accessions present in MORE than one folder: {len(dupes)}")

if dupes:
    pair_counts = Counter()
    for acc, locs in dupes.items():
        pair_counts[tuple(sorted(set(locs)))] += 1
    print("\nDuplicate folder-pair breakdown:")
    for pair, cnt in pair_counts.most_common():
        print(f"  {' + '.join(pair)}: {cnt} genome(s)")
    print(f"\nFirst 20 duplicates (accession → folders):")
    for acc, locs in list(dupes.items())[:20]:
        print(f"  {acc}: {sorted(set(locs))}")
else:
    print("No cross-folder duplicates found.")
