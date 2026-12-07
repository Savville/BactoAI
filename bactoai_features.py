"""
BactoAI — k-mer feature extraction (importable module)
======================================================
Kept in a dedicated module (rather than inside ``bactoai_pipeline.py``) so that
vectorizers saved by ``joblib``/``pickle`` can be reloaded from any entry point.

When ``bactoai_pipeline.py`` is run as a script (``python bactoai_pipeline.py
--train``) its module name is ``__main__``. Any function or class defined there
is pickled by reference to ``__main__``, which fails to import from another
script (``regenerate_test_predictions.py``) or from the web app. Defining the
analyzer and vectorizer here gives them a stable ``__module__``.
"""

import gzip

import numpy as np
from Bio import SeqIO

KMER_SIZE = 5


# =====================================================================
# FASTA reading
# =====================================================================
def read_fasta(path):
    """Concatenate all contigs in a FASTA file into one string."""
    seq = ""
    try:
        _open = gzip.open if path.endswith(".gz") else open
        with _open(path, "rt") as fh:
            for record in SeqIO.parse(fh, "fasta"):
                seq += str(record.seq).upper()
    except Exception as e:
        print(f"    Error reading {path}: {e}")
    return seq


# =====================================================================
# Lazy training document + analyzer (memory-safe CountVectorizer path)
# =====================================================================
class _KmerDoc(str):
    """Lazy training document: holds a FASTA path and re-reads it on demand.

    Subclasses ``str`` so it is a valid CountVectorizer document; the string
    value is the path itself. Materialising a space-joined k-mer string for
    every genome costs ~30 MB per 5 Mbp genome (848 genomes -> ~25 GB, which
    exhausts a free Colab runtime), so the analyzer streams k-mers from disk
    one genome at a time and peak memory stays flat.
    """

    def __new__(cls, path):
        obj = super().__new__(cls, path)
        obj.path = path
        return obj


def _kmer_analyzer(doc):
    """CountVectorizer analyzer shared by training and live prediction.

    * ``_KmerDoc`` -> stream 5-mers from the FASTA on disk (training; low memory)
    * ``str``      -> the live app passes ``build_kmers()`` output, i.e. a
                      space-joined k-mer string, so split it back into tokens
    * otherwise    -> assumed to already be an iterable of tokens
    """
    if isinstance(doc, _KmerDoc):
        seq = read_fasta(doc.path)
        return (seq[i:i + KMER_SIZE] for i in range(len(seq) - KMER_SIZE + 1))
    if isinstance(doc, str):
        if " " in doc:
            return doc.split()
        return (doc[i:i + KMER_SIZE] for i in range(len(doc) - KMER_SIZE + 1))
    return doc


# =====================================================================
# Fast numpy k-mer histogram
# =====================================================================
# Base-4 encoding for fast k-mer counting (A,C,G,T -> 0..3; anything else invalid).
_BASE_CODE = np.full(256, 255, dtype=np.uint8)
for _c, _i in zip(b"ACGT", range(4)):
    _BASE_CODE[_c] = _i


def _fast_kmer_counts(seq, k):
    """Exact histogram of ACGT k-mers in ``seq`` using numpy (no Python loop).

    Windows containing anything other than A/C/G/T are skipped. Equivalent to
    ``Counter(seq[i:i+k] for i in ...)`` restricted to ACGT k-mers, but much
    faster because it avoids a Python-level slice per position.
    """
    if not seq or len(seq) < k:
        return {}
    arr = _BASE_CODE[np.frombuffer(seq.encode("ascii", errors="ignore"), dtype=np.uint8)]
    n = len(arr) - k + 1
    pow4 = 4 ** np.arange(k - 1, -1, -1, dtype=np.uint64)
    codes = np.zeros(n, dtype=np.uint64)
    valid = np.ones(n, dtype=bool)
    for j in range(k):
        seg = arr[j:j + n]
        codes += seg * pow4[j]
        valid &= seg < 4
    codes = codes[valid]
    if codes.size == 0:
        return {}
    counts = np.bincount(codes.astype(np.int64), minlength=4 ** k)
    out = {}
    for i in np.nonzero(counts)[0]:
        c, chars = int(i), []
        for _ in range(k):
            chars.append("ACGT"[c & 3])
            c >>= 2
        out["".join(reversed(chars))] = int(counts[i])
    return out


class KmerVectorizer:
    """Fast 5-mer histogram vectorizer with a CountVectorizer-compatible API.

    Keeps ``transform()`` compatible with the space-joined k-mer strings passed
    by the live app and by ``regenerate_test_predictions.py``.
    """

    def __init__(self, k=KMER_SIZE, min_df=2):
        self.k = k
        self.min_df = min_df
        self.vocabulary_ = {}
        self.fixed_vocabulary_ = True

    def _histogram(self, doc):
        if isinstance(doc, _KmerDoc):
            return _fast_kmer_counts(read_fasta(doc.path), self.k)
        if isinstance(doc, str):
            if " " in doc:
                counts = {}
                for tok in doc.split():
                    if len(tok) == self.k:
                        counts[tok] = counts.get(tok, 0) + 1
                return counts
            return _fast_kmer_counts(doc, self.k)
        counts = {}
        for tok in doc:
            if len(tok) == self.k:
                counts[tok] = counts.get(tok, 0) + 1
        return counts

    def _matrix(self, hists):
        from scipy.sparse import csr_matrix
        indptr, indices, data = [0], [], []
        for h in hists:
            for term, cnt in h.items():
                j = self.vocabulary_.get(term)
                if j is not None:
                    indices.append(j)
                    data.append(cnt)
            indptr.append(len(indices))
        return csr_matrix((data, indices, indptr),
                          shape=(len(hists), len(self.vocabulary_)))

    def fit(self, docs):
        df_counts = {}
        for h in (self._histogram(d) for d in docs):
            for term in h:
                df_counts[term] = df_counts.get(term, 0) + 1
        terms = sorted(t for t, n in df_counts.items() if n >= self.min_df)
        self.vocabulary_ = {t: i for i, t in enumerate(terms)}
        return self

    def fit_transform(self, docs, y=None):
        hists = [self._histogram(d) for d in docs]
        df_counts = {}
        for h in hists:
            for term in h:
                df_counts[term] = df_counts.get(term, 0) + 1
        terms = sorted(t for t, n in df_counts.items() if n >= self.min_df)
        self.vocabulary_ = {t: i for i, t in enumerate(terms)}
        print(f"  Fast k-mer vocabulary: {len(self.vocabulary_)} terms", flush=True)
        return self._matrix(hists)

    def transform(self, docs):
        return self._matrix([self._histogram(d) for d in docs])
