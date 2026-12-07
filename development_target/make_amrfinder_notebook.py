"""Generate development_target/bactoai_v5_amrfinder_colab.ipynb.

Colab's /content disk is EPHEMERAL: it is wiped when the session ends. This
notebook keeps every input and output that is expensive to recreate on Google
Drive (MyDrive/bactoai_v5/) and restores it at the start of each session.

Run:  python development_target/make_amrfinder_notebook.py
"""

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
CELLS = []


def md(src):
    CELLS.append({"cell_type": "markdown", "metadata": {},
                  "source": [l + "\n" for l in src.strip().split("\n")]})


def code(src):
    CELLS.append({"cell_type": "code", "execution_count": None, "metadata": {},
                  "outputs": [], "source": [l + "\n" for l in src.strip().split("\n")]})


# ---------------------------------------------------------------- 0 intro
md("""
# BactoAI v5 - AMRFinderPlus evidence in Colab

**Goal.** Run NCBI **AMRFinderPlus 4.2.7** on the audited BactoAI corpus and emit
the gene/mutation table the v5 features are built from.

**Hard rules (from the v5 brief)**

- **Public NCBI data only.** Never upload Kenyan clinical, NPHL or partner-lab
  genomes to Colab.
- v5 training corpus = the audited **1,673 isolates** (NCBI Pathogen Detection).
- Record the AMRFinderPlus **database version** for every run.

## What persists, what does not

| Location | Lifetime | Contents |
|---|---|---|
| `/content` (Colab VM) | **wiped when the session ends** | installed tools, downloaded genomes, scratch |
| `MyDrive/bactoai_v5/` | **permanent** | DB tarball, genome tarball, per-genome `.tsv`, evidence CSV, run manifest |

Everything that takes more than a few minutes to recreate is copied to Drive and
restored at the start of the next session:

- `amrfinder_db.tar.gz` - the AMRFinderPlus database (~1-2 GB)
- `genomes_fna.tar.gz` - the 1,673-genome corpus, gzipped (~2-3 GB)
- `amrfinder_out/<acc>.tsv` - one report per genome, written straight to Drive

**Outputs are written to Drive as they are produced**, so an interrupted session
loses at most the genomes in flight. Re-running the batch skips finished genomes.

## What you need before running

**1. Get the code from GitHub** — clone `bactoai-eng/BACTOAI`, branch `v5-dev`.
Everything this notebook calls is committed there:

- `bactoai_pipeline.py`, `bactoai_features.py`
- `scripts/download_baseline_genomes.py`
- `data/metadata_meropenem.csv`, `data/metadata_ciprofloxacin.csv`,
  `data/metadata_cefotaxime.csv`

**2. Build the workspace zip** the notebook loads from Drive:

```bash
python development_target/build_cloud_bundle.py
# writes development_target/bactoai_cloud_bundle.zip
```

Upload `bactoai_cloud_bundle.zip` to `MyDrive/` in Google Drive.

**3. No secrets needed.** This notebook does not use BigQuery, so it needs no
`credentials.json`. That file is a secret and is gitignored — it is never in
GitHub.

**4. Network access:** micromamba/bioconda (AMRFinderPlus 4.2.7), the NCBI
Datasets v2 API (genomes) and the AMRFinderPlus database download.
""")


# ------------------------------------------------ context handover cell
_ctx = os.path.join(HERE, "CONTEXT_FOR_AI.md")
if os.path.exists(_ctx):
    md(open(_ctx, encoding="utf-8").read())

# ---------------------------------------------------------------- 1 setup
code("""
import os, sys, glob, time, json, shutil, subprocess, platform
import pandas as pd
from concurrent.futures import ThreadPoolExecutor, as_completed
from google.colab import drive

drive.mount("/content/drive")

# ---------------- paths ----------------
V5        = "/content/drive/MyDrive/bactoai_v5"
OUT_DIR   = f"{V5}/amrfinder_out"
DB_TAR    = f"{V5}/amrfinder_db.tar.gz"
GEN_TAR   = f"{V5}/genomes_fna.tar.gz"
WORK      = "/content/Bacto_AI"
LOCAL_GEN = f"{WORK}/data/genomes"
MAMBA_ROOT = "/opt/amr"
DB_LOCAL   = f"{MAMBA_ROOT}/share/amrfinderplus/data/latest"
for d in (V5, OUT_DIR, LOCAL_GEN):
    os.makedirs(d, exist_ok=True)

# ---------------- run settings ----------------
USE_PLUS       = False   # False = core AMR only (faster); True adds stress/virulence rows
MAX_GENOMES    = 300     # chunk size per session; None = everything remaining
PERSIST_GENOMES = True   # keep a gzipped copy of the corpus on Drive
PERSIST_DB      = True   # keep a copy of the AMRFinderPlus DB on Drive

print("python", sys.version.split()[0], "| cpu", os.cpu_count())
subprocess.run(["df", "-h", "/", "/content"], check=False)
print("utc", subprocess.run(["date", "-u"], capture_output=True, text=True).stdout.strip())
print("settings: USE_PLUS=%s MAX_GENOMES=%s PERSIST_GENOMES=%s PERSIST_DB=%s"
      % (USE_PLUS, MAX_GENOMES, PERSIST_GENOMES, PERSIST_DB))

# taxonomy group -> AMRFinderPlus --organism name (shared by smoke + batch)
ORGANISM = {
    "E.coli and Shigella": "Escherichia",
    "Klebsiella pneumoniae": "Klebsiella_pneumoniae",
    "Acinetobacter baumannii": "Acinetobacter_baumannii",
    "Salmonella enterica": "Salmonella",
    "Pseudomonas aeruginosa": "Pseudomonas_aeruginosa",
    "Enterobacter cloacae": "Enterobacter",
}
""")

# ---------------------------------------------------------------- 2 install
md("""
## 1. Install AMRFinderPlus 4.2.7

`ncbi-amrfinderplus` from bioconda, pinned to **4.2.7** (the version in the
brief). It pulls BLAST and HMMER. `micromamba` is a single static binary, so no
system package manager is needed.

Fallback if this fails:

```bash
!wget -q https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh
!bash Miniconda3-latest-Linux-x86_64.sh -b -p /opt/conda
! /opt/conda/bin/conda install -y -p /opt/conda -c conda-forge -c bioconda ncbi-amrfinderplus=4.2.7
```
""")

code("""
import os

MAMBA_ROOT = "/opt/amr"
os.environ["MAMBA_ROOT_PREFIX"] = "/opt/micromamba"
os.environ["PATH"] = MAMBA_ROOT + "/bin:" + os.environ.get("PATH", "")

if not os.path.exists("/usr/local/bin/micromamba"):
    os.system("curl -Ls https://micro.mamba.pm/api/micromamba/linux-64/latest "
              "| tar -xvj -C /usr/local bin/micromamba")

os.system(
    "MAMBA_ROOT_PREFIX=/opt/micromamba /usr/local/bin/micromamba create -y "
    f"-p {MAMBA_ROOT} -c conda-forge -c bioconda ncbi-amrfinderplus=4.2.7"
)
print("amrfinder present:", os.path.exists(f"{MAMBA_ROOT}/bin/amrfinder"))
""")

code("""
import os, subprocess

MAMBA_ROOT = "/opt/amr"
os.environ["PATH"] = MAMBA_ROOT + "/bin:" + os.environ.get("PATH", "")
os.environ["CONDA_PREFIX"] = MAMBA_ROOT


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()


print("== amrfinder --version ==")
print(run(["amrfinder", "--version"]))
print("\\n== blastp ==")
print(run(["blastp", "-version"])[:200])
""")

# ---------------------------------------------------------------- 3 database
md("""
## 2. Database (restored from Drive when available)

The conda package does not ship the database. First session: `amrfinder -u`
downloads it (~1-2 GB) and it is archived to `amrfinder_db.tar.gz`. Later sessions
restore it from Drive, so the download happens once.
""")

code("""
import os, subprocess, time

MAMBA_ROOT = "/opt/amr"
os.environ["PATH"] = MAMBA_ROOT + "/bin:" + os.environ.get("PATH", "")
os.environ["CONDA_PREFIX"] = MAMBA_ROOT


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()


if not os.path.exists(DB_LOCAL):
    if PERSIST_DB and os.path.exists(DB_TAR):
        print("restoring database from Drive...")
        t0 = time.time()
        subprocess.run(["tar", "-xzf", DB_TAR, "-C", f"{MAMBA_ROOT}/share/amrfinderplus/data/"], check=False)
        print(f"restored in {time.time()-t0:.0f}s")
    if not os.path.exists(DB_LOCAL):
        print("running amrfinder -u (downloads ~1-2 GB)...")
        t0 = time.time()
        r = subprocess.run(["amrfinder", "-u"], capture_output=True, text=True)
        print((r.stdout + r.stderr)[-1500:])
        print(f"update took {time.time()-t0:.0f}s")
    if PERSIST_DB and os.path.exists(DB_LOCAL) and not os.path.exists(DB_TAR):
        print("archiving database to Drive...")
        t0 = time.time()
        subprocess.run(["tar", "-czf", DB_TAR, "-C", f"{MAMBA_ROOT}/share/amrfinderplus/data", "latest"], check=False)
        print(f"archived in {time.time()-t0:.0f}s")

print("db version:", run(["amrfinder", "-V"]))
orgs = run(["amrfinder", "--list_organisms"])
with open("/content/amrfinder_organisms.txt", "w") as fh:
    fh.write(orgs)
print(orgs[:1500])
""")

# ---------------------------------------------------------------- 4 genomes
md("""
## 3. Workspace and genomes (restored from Drive when available)

Extract the code bundle, then either restore the corpus from
`genomes_fna.tar.gz` or download it from NCBI Datasets v2 (10-40 min, rate
limited) and archive it to Drive.

Do **not** run the Kenya/BV-BRC enrichment here: v5 trains on the audited NCBI
corpus only.
""")

code("""
import os, glob, subprocess, time, zipfile

if not os.path.exists(os.path.join(WORK, "bactoai_pipeline.py")):
    drive_zip = "/content/drive/MyDrive/bactoai_cloud_bundle.zip"
    if os.path.exists(drive_zip):
        os.makedirs(WORK, exist_ok=True)
        with zipfile.ZipFile(drive_zip) as zf:
            zf.extractall(WORK)
        print("extracted", drive_zip)
    else:
        print("UPLOAD bactoai_cloud_bundle.zip to /content/drive/MyDrive/ and re-run")
print("bundle ready:", os.path.exists(os.path.join(WORK, "scripts", "download_baseline_genomes.py")))
os.chdir(WORK)   # metadata and scripts are read relative to the workspace
""")

code("""
import os, glob, subprocess, time

n_local = len(glob.glob(f"{LOCAL_GEN}/*.fna"))
if PERSIST_GENOMES and os.path.exists(GEN_TAR) and n_local < 1000:
    print("restoring genomes from Drive tarball...")
    t0 = time.time()
    subprocess.run(["tar", "-xzf", GEN_TAR, "-C", LOCAL_GEN], check=False)
    print(f"restored in {time.time()-t0:.0f}s")
elif n_local < 1000:
    print("downloading corpus from NCBI (rate limited, be patient)...")
    t0 = time.time()
    subprocess.run(["python", "scripts/download_baseline_genomes.py", "--workers", "8"], cwd=WORK)
    print(f"download took {time.time()-t0:.0f}s")
    if PERSIST_GENOMES and not os.path.exists(GEN_TAR):
        print("archiving genomes to Drive...")
        t0 = time.time()
        subprocess.run(["tar", "-czf", GEN_TAR, "-C", LOCAL_GEN, "."], check=False)
        print(f"archived in {time.time()-t0:.0f}s")

n = len(glob.glob(f"{LOCAL_GEN}/*.fna"))
print("genomes on disk:", n)
""")

# ---------------------------------------------------------------- 5 smoke
md("""
## 4. Settings check and smoke test

`USE_PLUS`, `MAX_GENOMES` and the persist flags are set in cell 1. The smoke test
runs 3 genomes through `amrfinder -n <fasta> -O <organism>` and times them.

Note on the brief's wording: AMRFinderPlus 4.2.7 is a C++ tool using
BLASTX/HMMER, not Prodigal. Point mutations come from `-O <organism>`
(`Subtype` = `POINT` / `POINT_DISRUPT`); `--plus` only adds stress/virulence rows.
""")


code("""
import os, glob, time, subprocess
import pandas as pd

# ORGANISM is defined in the settings cell (cell 1).
meta = pd.concat([
    pd.read_csv(f"{WORK}/data/metadata_{d}.csv")
    for d in ["meropenem", "ciprofloxacin", "cefotaxime"]
]).drop_duplicates("asm_acc")
meta["organism"] = meta["taxgroup_name"].map(ORGANISM)
print("unmapped species:", sorted(meta.loc[meta.organism.isna(), "taxgroup_name"].unique()))
valid_orgs = set(open("/content/amrfinder_organisms.txt").read().split())
print("organism names NOT in --list_organisms:",
      sorted({o for o in ORGANISM.values() if o not in valid_orgs}))

by_acc = dict(zip(meta["asm_acc"], meta["organism"]))
by_sp = dict(zip(meta["asm_acc"], meta["taxgroup_name"]))
genomes = sorted(glob.glob(f"{LOCAL_GEN}/*.fna"))
print("genomes:", len(genomes))

smoke_dir = "/content/amrfinder_smoke"
os.makedirs(smoke_dir, exist_ok=True)
for g in genomes[:3]:
    acc = os.path.basename(g).replace(".fna", "")
    out = os.path.join(smoke_dir, acc + ".tsv")
    cmd = ["amrfinder"] + (["--plus"] if USE_PLUS else []) + [
        "-n", g, "--name", acc, "--threads", "2", "-o", out]
    org = by_acc.get(acc)
    if org:
        cmd += ["-O", org]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True)
    dt = time.time() - t0
    nrows = sum(1 for _ in open(out)) - 1 if os.path.exists(out) else -1
    print(f"{acc}  species={by_sp.get(acc)}  org={org}  {dt:.1f}s  rows={nrows}")
""")

# ---------------------------------------------------------------- 6 batch
md("""
## 5. Batch run (chunked, checkpointed)

One process per genome, `--threads 1`, N concurrent. Each genome writes its own
`.tsv` straight to Drive, so an interrupted session loses at most the genomes in
flight. `MAX_GENOMES` caps the chunk; re-run to continue (finished genomes are
skipped).

At ~40 s/genome on 2 cores, a 300-genome chunk is roughly 2-3 hours.
""")

code("""
import os, glob, time, subprocess
import pandas as pd
from concurrent.futures import ThreadPoolExecutor, as_completed

# ORGANISM, WORK, LOCAL_GEN, OUT_DIR come from the settings cell (cell 1).
meta = pd.concat([
    pd.read_csv(f"{WORK}/data/metadata_{d}.csv")
    for d in ["meropenem", "ciprofloxacin", "cefotaxime"]
]).drop_duplicates("asm_acc")
acc_org = dict(zip(meta["asm_acc"], meta["taxgroup_name"].map(ORGANISM)))
acc_sp = dict(zip(meta["asm_acc"], meta["taxgroup_name"]))

genomes = sorted(glob.glob(f"{LOCAL_GEN}/*.fna"))
todo = [g for g in genomes
        if not (os.path.exists(os.path.join(OUT_DIR, os.path.basename(g).replace(".fna", ".tsv")))
                and os.path.getsize(os.path.join(OUT_DIR, os.path.basename(g).replace(".fna", ".tsv"))) > 0)]
if MAX_GENOMES:
    todo = todo[:MAX_GENOMES]
    print(f"chunk mode: running {len(todo)} of {len(genomes)} genomes")
print(f"genomes: {len(genomes)}  to run: {len(todo)}  (skipping finished)")


def one(g):
    acc = os.path.basename(g).replace(".fna", "")
    out = os.path.join(OUT_DIR, acc + ".tsv")
    cmd = ["amrfinder"] + (["--plus"] if USE_PLUS else []) + [
        "-n", g, "--name", acc, "--threads", "1", "-o", out]
    org = acc_org.get(acc)
    if org:
        cmd += ["-O", org]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True)
    ok = os.path.exists(out) and os.path.getsize(out) > 0
    return acc, ok, time.time() - t0, (r.stdout + r.stderr).strip()


WORKERS = max(2, min(4, os.cpu_count() or 2))
print("workers:", WORKERS, "cpu:", os.cpu_count())
results, failures = {}, []
t0 = time.time()
with ThreadPoolExecutor(max_workers=WORKERS) as ex:
    futs = {ex.submit(one, g): g for g in todo}
    for i, fut in enumerate(as_completed(futs), 1):
        acc, ok, dt, msg = fut.result()
        results[acc] = (ok, dt)
        if not ok:
            failures.append((acc, msg[:500]))
        if i % 25 == 0 or i == len(todo):
            print(f"{i}/{len(todo)}  elapsed {time.time()-t0:.0f}s  failed={len(failures)}", flush=True)

print(f"done: {sum(1 for ok, _ in results.values() if ok)} ok, {len(failures)} failed, "
      f"{time.time()-t0:.0f}s total")
if failures:
    print("failures:", failures[:10])
    with open(f"{V5}/amrfinder_failures.json", "w") as fh:
        json.dump(failures, fh, indent=2)
""")

# ---------------------------------------------------------------- 7 parse
md("""
## 6. Parse into one evidence table

AMRFinderPlus writes a tab-separated report whose column set depends on the flags
(`--name` prepends `Name`, `--print_node` appends `Hierarchy node`), so columns are
selected by name. The table is written to Drive.
""")

code("""
import os, glob
import pandas as pd

KEEP = [
    "Name", "Protein id", "Contig id", "Start", "Stop", "Strand",
    "Element symbol", "Element name", "Scope", "Type", "Subtype",
    "Class", "Subclass", "Method", "% Coverage of reference",
    "% Identity to reference", "Closest reference accession",
    "Closest reference name", "Hierarchy node",
]
REQUIRED = ["Element symbol", "Type", "Class", "Subclass",
            "% Identity to reference", "% Coverage of reference"]

rows, bad = [], []
for path in sorted(glob.glob(os.path.join(OUT_DIR, "*.tsv"))):
    acc = os.path.basename(path).replace(".tsv", "")
    try:
        df = pd.read_csv(path, sep="\\t", dtype=str)
    except Exception as exc:
        bad.append((acc, str(exc)))
        continue
    df.columns = [c.strip() for c in df.columns]
    if df.empty:
        continue
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        bad.append((acc, "missing columns: " + ",".join(missing)))
        continue
    out = df[[c for c in KEEP if c in df.columns]].copy()
    if "Name" not in out.columns:
        out.insert(0, "Name", acc)
    out["asm_acc"] = acc
    rows.append(out)

ev = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=KEEP + ["asm_acc"])
ev.to_csv(f"{V5}/amrfinder_gene_evidence.csv", index=False)
print("genomes with hits:", ev["asm_acc"].nunique() if len(ev) else 0)
print("rows:", len(ev), " parse failures:", len(bad))
if bad:
    print("bad files:", bad[:10])
print("\\nType counts:\\n", ev["Type"].value_counts().head(10))
print("\\nClass counts:\\n", ev["Class"].value_counts().head(10))
print("\\nAMR rows (Type == AMR):", int((ev["Type"] == "AMR").sum()))
print("point-mutation rows (Subtype POINT/POINT_DISRUPT):",
      int(ev["Subtype"].isin(["POINT", "POINT_DISRUPT"]).sum()))
""")

# ---------------------------------------------------------------- 8 manifest
md("""
## 7. Run manifest

Software version, database version, settings and counts, written to Drive so the
run is reproducible and auditable.
""")

code("""
import os, json, subprocess
import pandas as pd

MAMBA_ROOT = "/opt/amr"
os.environ["PATH"] = MAMBA_ROOT + "/bin:" + os.environ.get("PATH", "")


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()


ev = pd.read_csv(f"{V5}/amrfinder_gene_evidence.csv", dtype=str)
meta = pd.concat([
    pd.read_csv(f"{WORK}/data/metadata_{d}.csv")
    for d in ["meropenem", "ciprofloxacin", "cefotaxime"]
]).drop_duplicates("asm_acc")

manifest = {
    "tool": "AMRFinderPlus",
    "software_version": run(["amrfinder", "--version"]),
    "database_version": run(["amrfinder", "-V"]),
    "command": "amrfinder [--plus] -n <fasta> -O <organism> --name <acc> --threads 1 -o <out.tsv>",
    "use_plus": USE_PLUS,
    "corpus": "audited 1,673 NCBI Pathogen Detection isolates",
    "genomes_on_disk": len(glob.glob(f"{LOCAL_GEN}/*.fna")),
    "genomes_with_hits": int(ev["asm_acc"].nunique()) if len(ev) else 0,
    "rows": int(len(ev)),
    "per_type": ev["Type"].value_counts().to_dict() if len(ev) else {},
    "per_class": ev["Class"].value_counts().to_dict() if len(ev) else {},
    "per_species": meta["taxgroup_name"].value_counts().to_dict(),
}
with open(f"{V5}/amrfinder_run.json", "w") as fh:
    json.dump(manifest, fh, indent=2)
print(json.dumps(manifest, indent=2)[:3000])
""")

NOTEBOOK = {
    "cells": CELLS,
    "metadata": {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python", "version": "3.11"},
    },
    "nbformat": 4,
    "nbformat_minor": 5,
}

out = os.path.join(HERE, "bactoai_v5_amrfinder_colab.ipynb")
with open(out, "w", encoding="utf-8") as fh:
    json.dump(NOTEBOOK, fh, indent=1)
print("wrote", out, len(CELLS), "cells")
