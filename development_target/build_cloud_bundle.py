"""
Rebuild development_target/bactoai_cloud_bundle.zip
===================================================
Packages the files the Colab notebook needs into a single small zip:

  * bactoai_pipeline.py            (the training/prediction pipeline)
  * scripts/*.py                   (active scripts, including the baseline
                                    downloader and the BV-BRC AST query)
  * data/metadata_{drug}.csv       (the 600-row NCBI training metadata)

Genomes are NOT included by design: the notebook downloads the baseline
corpus in-cloud (Step 0) and any enrichment genomes from NCBI / BV-BRC.

Run from anywhere:
    python development_target/build_cloud_bundle.py
Then upload the regenerated zip to Google Drive (MyDrive/) or Colab.
"""

import os
import sys
import zipfile

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_ZIP = os.path.join(PROJECT_ROOT, "development_target", "bactoai_cloud_bundle.zip")

METADATA = [
    "data/metadata_meropenem.csv",
    "data/metadata_ciprofloxacin.csv",
    "data/metadata_cefotaxime.csv",
]


def collect_files():
    files = ["bactoai_pipeline.py", "bactoai_features.py"]

    scripts_dir = os.path.join(PROJECT_ROOT, "scripts")
    for name in sorted(os.listdir(scripts_dir)):
        if name.endswith(".py") and not name.startswith("__"):
            files.append(os.path.join("scripts", name))

    files.extend(METADATA)

    missing = [f for f in files if not os.path.exists(os.path.join(PROJECT_ROOT, f))]
    if missing:
        print("Missing files:")
        for m in missing:
            print(f"  {m}")
        sys.exit(1)
    return files


def main():
    files = collect_files()
    print(f"Building {OUT_ZIP}")
    print(f"  {len(files)} files")

    with zipfile.ZipFile(OUT_ZIP, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in files:
            zf.write(os.path.join(PROJECT_ROOT, rel), arcname=rel)
            print(f"  + {rel}")

    size = os.path.getsize(OUT_ZIP)
    print(f"\nDone: {OUT_ZIP} ({size / 1024:.1f} KB)")
    print("Upload it to Google Drive (MyDrive/) or Colab, then run the notebook.")


if __name__ == "__main__":
    main()
