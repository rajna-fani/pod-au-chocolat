"""Get a dataset onto local disk: a Hugging Face repo or a folder you already have."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download, hf_hub_url
from huggingface_hub.utils import get_session, hf_raise_for_status

# Extensions croissant-baker has a handler for. Anything else is skipped when sampling.
DATA_EXTS = {
    ".csv", ".tsv", ".parquet", ".xlsx", ".xls", ".json", ".jsonl", ".ndjson",
    ".hea", ".dat", ".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".dcm", ".nii",
    ".h5", ".hdf5", ".h5ad", ".vcf", ".soft",
}
# Line-based formats can be cut after the first few MB and still parse.
HEAD_EXTS = {".csv", ".tsv", ".jsonl", ".ndjson"}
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
    repo_id: str | None = None
    # path -> (true size in bytes, sha256 or None), for files we did not fetch whole
    remote: dict[str, tuple[int, str | None]] = field(default_factory=dict)


def parse_hf_id(text: str) -> str | None:
    m = HF_ID.match(text.strip())
    return m.group(1) if m else None


def _head(repo_id: str, path: str, dest: Path, n_bytes: int) -> None:
    """Fetch the first n_bytes of a text file and cut at the last full line."""
    url = hf_hub_url(repo_id, path, repo_type="dataset")
    r = get_session().get(url, headers={"Range": f"bytes=0-{n_bytes - 1}"}, timeout=120)
    hf_raise_for_status(r)
    body = r.content
    body = body[: body.rfind(b"\n") + 1] or body
    out = dest / path
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(body)


def from_hf(repo_id: str, dest: Path, budget_mb: int = 200, head_mb: int = 4,
            max_file_mb: int = 600) -> Source:
    """Download the dataset card plus a small sample of the data files.

    Baker reads structure (columns, types, shapes), so a sample of each file type is
    enough. Text files (CSV, JSONL) are read from the start only. For other types the
    smallest file of each type is fetched whole, then more files while the budget lasts.
    """
    dest.mkdir(parents=True, exist_ok=True)
    info = HfApi().dataset_info(repo_id, files_metadata=True)
    files = [(s.rfilename, s.size or 0, s.lfs.sha256 if s.lfs else None)
             for s in info.siblings or []]

    card = ""
    for name in CARD_NAMES:
        if any(f == name for f, _, _ in files):
            path = hf_hub_download(repo_id, name, repo_type="dataset", local_dir=dest)
            card = Path(path).read_text(errors="replace")
            break

    data = [x for x in files if Path(x[0]).suffix.lower() in DATA_EXTS]
    data.sort(key=lambda x: (Path(x[0]).suffix.lower(), x[1]))
    budget, head = budget_mb * 1_000_000, head_mb * 1_000_000
    used, per_ext, remote, picked = 0, {}, {}, 0
    for f, size, sha in data:
        ext = Path(f).suffix.lower()
        cost = min(size, head) if ext in HEAD_EXTS and sha else size
        first_of_type = per_ext.get(ext, 0) == 0
        if per_ext.get(ext, 0) >= 8 or size > max_file_mb * 1_000_000 and ext not in HEAD_EXTS:
            continue
        if not first_of_type and used + cost > budget:
            continue
        # Only cut files whose real sha256 the Hub publishes (LFS), so the output stays exact.
        if ext in HEAD_EXTS and size > head and sha:
            _head(repo_id, f, dest, head)
            remote[f] = (size, sha)
        else:
            hf_hub_download(repo_id, f, repo_type="dataset", local_dir=dest)
        used += cost
        per_ext[ext] = per_ext.get(ext, 0) + 1
        picked += 1

    return Source(
        name=repo_id.split("/")[-1],
        root=dest,
        card=card,
        url=f"https://huggingface.co/datasets/{repo_id}",
        files_total=len(data),
        files_used=picked,
        repo_id=repo_id,
        remote=remote,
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
