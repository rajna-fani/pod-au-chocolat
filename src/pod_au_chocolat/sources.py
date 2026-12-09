"""Get a dataset onto local disk: a Hugging Face repo or a folder you already have."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download

# Extensions croissant-baker has a handler for. Anything else is skipped when sampling.
DATA_EXTS = {
    ".csv", ".tsv", ".parquet", ".xlsx", ".xls", ".json", ".jsonl", ".ndjson",
    ".hea", ".dat", ".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".dcm", ".nii",
    ".h5", ".hdf5", ".h5ad", ".vcf", ".soft",
}
CARD_NAMES = ("README.md", "readme.md", "README.txt", "README")
HF_ID = re.compile(r"^(?:https?://huggingface\.co/datasets/)?([\w.-]+/[\w.-]+?)/?$")


@dataclass
class Source:
    name: str
    root: Path
    card: str  # dataset card text, "" when there is none
    url: str | None = None
    files_total: int = 0
    files_used: int = 0


def parse_hf_id(text: str) -> str | None:
    m = HF_ID.match(text.strip())
    return m.group(1) if m else None


def from_hf(repo_id: str, dest: Path, budget_mb: int = 200, max_files: int = 40) -> Source:
    """Download the dataset card plus a size-capped sample of data files.

    Baker reads structure (columns, types, shapes), so a sample of each file kind is
    enough. The budget keeps a 2 TB dataset from turning into a 2 TB download.
    """
    api = HfApi()
    info = api.dataset_info(repo_id, files_metadata=True)
    files = [(s.rfilename, s.size or 0) for s in info.siblings or []]

    card = ""
    for name in CARD_NAMES:
        if any(f == name for f, _ in files):
            path = hf_hub_download(repo_id, name, repo_type="dataset", local_dir=dest)
            card = Path(path).read_text(errors="replace")
            break

    data = [(f, n) for f, n in files if Path(f).suffix.lower() in DATA_EXTS]
    # Smallest first per extension, so every file kind gets represented before big files.
    data.sort(key=lambda x: (Path(x[0]).suffix.lower(), x[1]))
    picked, used, seen_ext = [], 0, {}
    for f, n in data:
        ext = Path(f).suffix.lower()
        if len(picked) >= max_files or used + n > budget_mb * 1_000_000:
            continue
        if seen_ext.get(ext, 0) >= 8:
            continue
        picked.append(f)
        used += n
        seen_ext[ext] = seen_ext.get(ext, 0) + 1

    for f in picked:
        hf_hub_download(repo_id, f, repo_type="dataset", local_dir=dest)

    return Source(
        name=repo_id.split("/")[-1],
        root=dest,
        card=card,
        url=f"https://huggingface.co/datasets/{repo_id}",
        files_total=len(data),
        files_used=len(picked),
    )


def from_dir(path: Path, name: str | None = None) -> Source:
    path = Path(path)
    card = ""
    for n in CARD_NAMES:
        if (path / n).is_file():
            card = (path / n).read_text(errors="replace")
            break
    n_files = sum(1 for p in path.rglob("*") if p.is_file())
    return Source(name=name or path.name, root=path, card=card, files_total=n_files,
                  files_used=n_files)
