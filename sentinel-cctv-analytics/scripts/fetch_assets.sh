#!/usr/bin/env bash
# Downloads test clips from the project's Hugging Face dataset repo into data/clips/.
# TODO: create the dataset repo and set HF_REPO below.
set -euo pipefail
HF_REPO="${HF_REPO:-<your-hf-username>/sentinel-cctv-assets}"
pip install -q "huggingface_hub[cli]"
huggingface-cli download "$HF_REPO" --repo-type dataset --local-dir data/ --include "clips/*"
ls -lh data/clips/
