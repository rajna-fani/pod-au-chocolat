"""Runpod Serverless queue worker for pod-au-chocolat.

Input (one of):
  {"source": "<hf dataset id or https://huggingface.co/datasets/... url>"}
  {"zip_b64": "<base64 zip of a dataset folder>", "name": "my-dataset"}
Optional:
  "use_model": bool, default true. Needs PAC_ENDPOINT_ID and RUNPOD_API_KEY in the env.

Returns the dict from pod_au_chocolat.pipeline.run.
"""

from __future__ import annotations

import base64
import binascii
import io
import os
import re
import shutil
import stat
import sys
import tempfile
import zipfile
from pathlib import Path

# Make src/ importable without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

import runpod  # noqa: E402

from pod_au_chocolat import pipeline  # noqa: E402
from pod_au_chocolat.sources import parse_hf_id  # noqa: E402

MAX_ZIP_MB = int(os.environ.get("PAC_MAX_ZIP_MB", "100"))  # compressed upload
MAX_UNZIP_MB = int(os.environ.get("PAC_MAX_UNZIP_MB", "500"))  # extracted total
MAX_ZIP_FILES = int(os.environ.get("PAC_MAX_ZIP_FILES", "5000"))


def _safe_name(name: str) -> str:
    name = re.sub(r"[^\w.-]+", "-", name or "").strip(".-")
    return name[:80] or "dataset"


def _unzip(data: bytes, dest: Path) -> None:
    """Extract a zip into dest. Rejects path traversal, links and oversized archives."""
    dest = dest.resolve()
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_FILES:
            raise ValueError(f"zip has {len(infos)} entries, limit is {MAX_ZIP_FILES}")
        total = sum(i.file_size for i in infos)
        if total > MAX_UNZIP_MB * 1_000_000:
            raise ValueError(f"zip expands to {total // 1_000_000} MB, limit is {MAX_UNZIP_MB} MB")
        for info in infos:
            name = info.filename
            if name.startswith("__MACOSX/") or info.is_dir():
                continue
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError(f"zip entry is a symlink: {name}")
            target = (dest / name).resolve()
            if not target.is_relative_to(dest) or target == dest:
                raise ValueError(f"unsafe path in zip: {name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            # Copy in chunks and count real bytes, in case the header lies.
            written = 0
            with zf.open(info) as src, open(target, "wb") as out:
                while chunk := src.read(1 << 20):
                    written += len(chunk)
                    if written > info.file_size + 1024:
                        raise ValueError(f"zip entry larger than declared: {name}")
                    out.write(chunk)


def _single_root(folder: Path) -> Path:
    """If the zip holds one top folder, use it as the dataset root."""
    entries = [p for p in folder.iterdir() if p.name != "__MACOSX"]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return folder


def handler(job: dict) -> dict:
    inp = job.get("input") or {}
    use_model = bool(inp.get("use_model", True))
    note = None
    if use_model and not os.environ.get("PAC_ENDPOINT_ID"):
        use_model, note = False, "PAC_ENDPOINT_ID is not set, ran without the model fill"
    elif use_model and not os.environ.get("RUNPOD_API_KEY"):
        use_model, note = False, "RUNPOD_API_KEY is not set, ran without the model fill"

    workdir = Path(tempfile.mkdtemp(prefix="pac-job-"))
    try:
        if inp.get("zip_b64"):
            raw_b64 = inp["zip_b64"]
            if len(raw_b64) > MAX_ZIP_MB * 1_000_000 * 4 // 3 + 4:
                return {"ok": False, "error": f"zip larger than {MAX_ZIP_MB} MB"}
            try:
                data = base64.b64decode(raw_b64, validate=True)
            except (binascii.Error, ValueError):
                return {"ok": False, "error": "zip_b64 is not valid base64"}
            name = _safe_name(inp.get("name") or "dataset")
            folder = workdir / "upload" / name
            folder.mkdir(parents=True)
            try:
                _unzip(data, folder)
            except (zipfile.BadZipFile, ValueError) as e:
                return {"ok": False, "error": f"bad zip: {e}"}
            root = _single_root(folder)
            if root != folder:
                # Keep the requested name: pipeline names the dataset after the folder.
                root = root.rename(workdir / "upload" / f"{name}-data")
                shutil.rmtree(folder)
                root = root.rename(folder)
            source = folder
        elif inp.get("source"):
            # Only Hugging Face ids or URLs. Never a path inside the container.
            hf = parse_hf_id(str(inp["source"]))
            if not hf:
                return {"ok": False, "error": "source must be a Hugging Face dataset id or URL"}
            source = hf
        else:
            return {"ok": False, "error": "give either 'source' or 'zip_b64'"}

        rundir = workdir / "run"
        rundir.mkdir()
        result = pipeline.run(source, workdir=rundir, use_model=use_model)
        result["use_model"] = use_model
        if note:
            result["note"] = note
        return result
    except Exception as e:  # report instead of crashing the worker
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    runpod.serverless.start({"handler": handler})
