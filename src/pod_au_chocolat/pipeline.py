"""source -> structural bake -> model fill -> grounded re-bake -> validate."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from huggingface_hub import hf_hub_url
from huggingface_hub.errors import GatedRepoError, RepositoryNotFoundError

from . import fill
from .sources import Source, from_dir, from_hf, parse_hf_id

BAKER = [sys.executable, "-m", "croissant_baker"]


def _bake(src: Source, out: Path, extra: list[str]) -> subprocess.CompletedProcess:
    cmd = [*BAKER, "--input", str(src.root), "--output", str(out), "--name", src.name,
           "--no-validate", *extra]
    if src.url:
        cmd += ["--url", src.url]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=600)


def _validate(path: Path) -> tuple[bool, str]:
    r = subprocess.run([*BAKER, "validate", str(path)], capture_output=True, text=True,
                       timeout=300)
    return r.returncode == 0, (r.stdout + r.stderr)[-2000:]


def point_at_hub(jsonld: dict, src: Source) -> None:
    """Make file entries describe the real files on the Hub, not our local sample."""
    if not src.repo_id:
        return
    for d in jsonld.get("distribution", []):
        path = d.get("contentUrl")
        if d.get("@type") != "cr:FileObject" or not path or "://" in path:
            continue
        d["contentUrl"] = hf_hub_url(src.repo_id, path, repo_type="dataset")
        if path in src.remote:
            size, sha = src.remote[path]
            d["contentSize"] = str(size)
            if sha:
                d["sha256"] = sha
            else:
                d.pop("sha256", None)


def summarize(jsonld: dict, limit: int = 40) -> str:
    """Short text view of what Baker found, for the prompt."""
    lines = []
    for rs in jsonld.get("recordSet", [])[:limit]:
        cols = [f"{f.get('name')}:{str(f.get('dataType', '')).split(':')[-1]}"
                for f in rs.get("field", [])[:25]]
        lines.append(f"{rs.get('name')} ({len(rs.get('field', []))} fields): {', '.join(cols)}")
    files = [d.get("name") for d in jsonld.get("distribution", [])][:30]
    return "files: " + ", ".join(map(str, files)) + "\nrecord sets:\n" + "\n".join(lines)


def run(source: str | Path, workdir: Path | None = None, use_model: bool = True,
        budget_mb: int = 200) -> dict:
    """Bake one dataset. `source` is a Hugging Face id/URL or a local folder."""
    t0 = time.time()
    workdir = Path(workdir or tempfile.mkdtemp(prefix="pac-"))
    hf = parse_hf_id(str(source)) if not Path(str(source)).exists() else None
    try:
        src = from_hf(hf, workdir / "data", budget_mb=budget_mb) if hf else from_dir(Path(source))
    except (GatedRepoError, RepositoryNotFoundError) as e:
        stage = "gated" if isinstance(e, GatedRepoError) else "not_found"
        return {"ok": False, "stage": stage, "error": str(e).splitlines()[0]}
    timings = {"fetch_s": round(time.time() - t0, 1)}

    # 1. structure only
    plain = workdir / "plain.jsonld"
    r = _bake(src, plain, ["--description", f"{src.name} dataset",
                           "--creator", "Unknown", "--license", "unknown"])
    if r.returncode != 0 or not plain.exists():
        err = (r.stderr or r.stdout)[-2000:]
        stage = "unsupported" if "No supported files" in err or src.files_used == 0 else "bake"
        return {"ok": False, "stage": stage, "error": err}
    base = json.loads(plain.read_text())
    timings["bake_s"] = round(time.time() - t0 - timings["fetch_s"], 1)

    # 2. model fill, then keep only grounded fields
    filled = {"description": "", "license": "", "keywords": [], "rai": {}, "rai_dropped": {}}
    if use_model and src.card.strip():
        t1 = time.time()
        filled = fill.check(fill.propose(src.card, summarize(base)), src.card)
        timings["model_s"] = round(time.time() - t1, 1)

    # 3. re-bake with the filled fields through Baker's own flags
    extra = ["--description", filled["description"] or f"{src.name} dataset",
             "--creator", "Unknown"]
    if filled["license"]:
        extra += ["--license", filled["license"]]
    for kw in filled["keywords"]:
        extra += ["--keywords", kw]
    for k, v in filled["rai"].items():
        extra += [f"--rai-{k.replace('_', '-')}", v["value"]]
    final = workdir / "croissant.jsonld"
    r = _bake(src, final, extra)
    if r.returncode != 0 or not final.exists():
        return {"ok": False, "stage": "rebake", "error": (r.stderr or r.stdout)[-2000:]}

    croissant = json.loads(final.read_text())
    point_at_hub(croissant, src)
    final.write_text(json.dumps(croissant, indent=2))
    valid, log = _validate(final)
    timings["total_s"] = round(time.time() - t0, 1)
    return {
        "ok": True,
        "name": src.name,
        "url": src.url,
        "valid": valid,
        "validator_log": log,
        "files_total": src.files_total,
        "files_used": src.files_used,
        "has_card": bool(src.card.strip()),
        "filled": filled,
        "croissant": croissant,
        "sampled": bool(src.remote) or src.files_used < src.files_total,
        "timings": timings,
    }
