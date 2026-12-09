"""FastAPI app for the demo page.

Run with: uv run uvicorn pod_au_chocolat.web.app:app
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
import traceback
import zipfile
from pathlib import Path, PurePosixPath

from dotenv import load_dotenv
from fastapi import FastAPI, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import pipeline
from ..sources import parse_hf_id

load_dotenv()

STATIC = Path(__file__).parent / "static"
EVAL_RESULTS = Path(__file__).resolve().parents[3] / "eval" / "results"
HF_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
MAX_BYTES = 200 * 1024 * 1024  # applies to the upload and to what a zip expands to
MAX_ZIP_MEMBERS = 20_000
CHUNK = 1024 * 1024

# Each bake runs Baker subprocesses and may download data. Keep a small cap.
_slots = threading.BoundedSemaphore(int(os.environ.get("PAC_WEB_CONCURRENCY", "2")))

app = FastAPI(title="pod-au-chocolat", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class UploadError(Exception):
    pass


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


def _safe_name(name: str, fallback: str = "upload") -> str:
    stem = re.sub(r"[^\w.-]+", "-", name).strip(".-")
    return stem[:80] or fallback


def _member_path(name: str) -> PurePosixPath | None:
    """Return a safe relative path for a zip member, or None to skip it."""
    p = PurePosixPath(name.replace("\\", "/"))
    if p.is_absolute() or any(part in ("..", "") for part in p.parts):
        return None
    if re.match(r"^[A-Za-z]:", name):  # windows drive letter
        return None
    if p.parts and p.parts[0] == "__MACOSX":
        return None
    if p.name == ".DS_Store":
        return None
    return p


def _unzip(zpath: Path, dest: Path) -> None:
    dest = dest.resolve()
    total = 0
    with zipfile.ZipFile(zpath) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_MEMBERS:
            raise UploadError("The zip has too many files.")
        for info in infos:
            if info.is_dir():
                continue
            # Skip symlinks (unix mode stored in the high bits of external_attr).
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                continue
            rel = _member_path(info.filename)
            if rel is None:
                continue
            target = (dest / rel).resolve()
            if not target.is_relative_to(dest):
                continue
            total += info.file_size
            if total > MAX_BYTES:
                raise UploadError("The zip expands to more than 200 MB.")
            target.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            with zf.open(info) as src, open(target, "wb") as out:
                while chunk := src.read(CHUNK):
                    written += len(chunk)
                    if written > info.file_size or total - info.file_size + written > MAX_BYTES:
                        raise UploadError("The zip expands to more than 200 MB.")
                    out.write(chunk)


def _save_uploads(files: list[UploadFile], tmp: Path) -> Path:
    """Write uploads under tmp and return the folder to bake. Blocking, run in a thread."""
    files = [f for f in files if f.filename]
    if not files:
        raise UploadError("No files received.")

    raw = tmp / "raw"
    raw.mkdir()
    saved: list[Path] = []
    total = 0
    for i, f in enumerate(files):
        name = _safe_name(PurePosixPath(f.filename.replace("\\", "/")).name, f"file{i}")
        path = raw / name
        if path.exists():
            path = raw / f"{i}-{name}"
        with open(path, "wb") as out:
            while chunk := f.file.read(CHUNK):
                total += len(chunk)
                if total > MAX_BYTES:
                    raise UploadError("Uploads are capped at 200 MB.")
                out.write(chunk)
        saved.append(path)

    if len(saved) == 1 and saved[0].suffix.lower() == ".zip":
        zpath = saved[0]
        if not zipfile.is_zipfile(zpath):
            raise UploadError("That zip file could not be read.")
        root = tmp / _safe_name(zpath.stem, "dataset")
        root.mkdir()
        _unzip(zpath, root)
        zpath.unlink()
        entries = [p for p in root.iterdir()]
        # A zip of one folder: bake that folder, so the dataset gets its name.
        if len(entries) == 1 and entries[0].is_dir():
            root = entries[0]
        if not any(p.is_file() for p in root.rglob("*")):
            raise UploadError("The zip has no usable files.")
        return root

    root = tmp / _safe_name(PurePosixPath(files[0].filename).stem, "dataset")
    raw.rename(root)
    return root


def _model_configured() -> bool:
    return bool(os.environ.get("RUNPOD_API_KEY") and os.environ.get("PAC_ENDPOINT_ID"))


def _from_fill(exc: BaseException) -> bool:
    """True when the exception was raised inside fill.py, the model step."""
    frames = traceback.extract_tb(exc.__traceback__)
    return any(Path(fr.filename).name == "fill.py" for fr in frames)


def _bake(source: str, tmp: Path) -> dict:
    """Run the pipeline. If the model step fails, rerun without it and say why."""
    with _slots:
        model_error = None
        use_model = _model_configured()
        if not use_model:
            model_error = "Model endpoint not configured on this server. Structure only."
        (tmp / "work").mkdir(exist_ok=True)
        try:
            res = pipeline.run(source, workdir=tmp / "work", use_model=use_model)
        except Exception as e:  # noqa: BLE001
            if not (use_model and _from_fill(e)):
                return {"ok": False, "stage": "pipeline", "error": f"{type(e).__name__}: {e}"}
            model_error = f"Model call failed ({type(e).__name__}). Structure only."
            shutil.rmtree(tmp / "work", ignore_errors=True)
            (tmp / "work").mkdir()
            try:
                res = pipeline.run(source, workdir=tmp / "work", use_model=False)
            except Exception as e2:  # noqa: BLE001
                return {"ok": False, "stage": "pipeline", "error": f"{type(e2).__name__}: {e2}"}
        if res.get("ok") and model_error:
            res["model_error"] = model_error
        return res


@app.post("/api/bake")
async def bake(
    source: str | None = Form(None),
    files: list[UploadFile] | None = None,
) -> JSONResponse:
    tmp = Path(tempfile.mkdtemp(prefix="pac-web-"))
    try:
        if files and any(f.filename for f in files):
            try:
                root = await run_in_threadpool(_save_uploads, files, tmp)
            except (UploadError, zipfile.BadZipFile) as e:
                raise HTTPException(400, str(e)) from e
            target = str(root)
        elif source and source.strip():
            repo = parse_hf_id(source)
            if not repo:
                raise HTTPException(400, "Give a Hugging Face dataset id like owner/name.")
            # Always pass the full URL so a string can never be read as a server path.
            target = f"https://huggingface.co/datasets/{repo}"
        else:
            raise HTTPException(400, "Give a dataset id or upload files.")

        res = await run_in_threadpool(_bake, target, tmp)
        return JSONResponse(res, status_code=200 if res.get("ok") else 422)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _load_example(owner: str, name: str) -> dict | None:
    """Rebuild a /api/bake response from the files the eval run wrote."""
    if not (HF_PART.match(owner) and HF_PART.match(name)) or ".." in owner + name:
        return None
    repo = f"{owner}/{name}"
    stem = f"{owner}__{name}"
    fill_path = EVAL_RESULTS / "fills" / f"{stem}.json"
    croissant_path = EVAL_RESULTS / "croissants" / f"{stem}.jsonld"
    if not (fill_path.is_file() and croissant_path.is_file()):
        return None
    try:
        filled = json.loads(fill_path.read_text())
        croissant = json.loads(croissant_path.read_text())
        rows = json.loads((EVAL_RESULTS / "rows.json").read_text())
    except FileNotFoundError:
        rows = []
    except (OSError, ValueError):
        return None
    row = next((r for r in rows if r.get("repo") == repo), {})
    if row and not row.get("ok"):
        return None
    return {
        "ok": True,
        "cached": True,
        "name": croissant.get("name") or name,
        "url": f"https://huggingface.co/datasets/{repo}",
        "valid": row.get("valid", True),
        "validator_log": "Validator output is not stored by the eval run. "
                         f"Recorded result: {'valid' if row.get('valid', True) else 'invalid'}.",
        "files_total": row.get("files_total"),
        "files_used": row.get("files_used"),
        "has_card": row.get("has_card", bool(filled.get("description"))),
        "filled": filled,
        "croissant": croissant,
        "timings": row.get("timings", {}),
    }


@app.get("/api/example/{owner}/{name}")
async def example(owner: str, name: str) -> JSONResponse:
    res = await run_in_threadpool(_load_example, owner, name)
    if res is None:
        raise HTTPException(404, "No cached example for that dataset.")
    return JSONResponse(res)
