"""Download the embedding model named in a repository's config.json.

Usage:
    python -m backend.indexing.download --repo <name>

This is an install step, run once by a person. It is the only part of the
indexing code that uses the network: it fetches the pinned model revision
from Hugging Face into data/models/ (gitignored). Building and searching the
index afterwards are fully offline.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from backend.config import MODELS_DIR, EmbeddingConfig, list_repositories, load_config
from backend.indexing.embedder import MODEL_FILES, SKIP_FILES


def download_model(settings: EmbeddingConfig, cache_dir: Path = MODELS_DIR) -> Path:
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    from huggingface_hub import snapshot_download

    return Path(
        snapshot_download(
            settings.model,
            revision=settings.revision,
            cache_dir=str(cache_dir),
            allow_patterns=MODEL_FILES,
            ignore_patterns=SKIP_FILES,
        )
    )


def folder_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, help="folder name under repos/")
    args = parser.parse_args(argv)

    if args.repo not in list_repositories():
        listed = ", ".join(list_repositories()) or "none"
        print(f"Unknown repository {args.repo!r}. Available: {listed}.", file=sys.stderr)
        return 2
    settings = load_config(args.repo).embedding
    if settings is None:
        print(f"repos/{args.repo}/config.json has no 'embedding' section.", file=sys.stderr)
        return 1

    print(f"Downloading {settings.model} at revision {settings.revision} into {MODELS_DIR} ...")
    local = download_model(settings)
    print(f"Done: {local} ({folder_size(local.resolve()) / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
