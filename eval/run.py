"""Run pod-au-chocolat on the 25 NeurIPS 2025 Datasets & Benchmarks picks.

The picks and the Croissant files linked from each paper come from the croissant-baker
evaluation (eval/neurips_2025, MIT license). 24 of those 25 files are the ones Hugging
Face generates automatically. For each dataset we record:
  - does the final Croissant pass the validator
  - license: does ours match the license on the Hugging Face repo
  - RAI: how many fields the paper's Croissant has, how many we keep (quote found
    in the card) and how many we drop (no quote found)

    uv run python eval/run.py              # all 25, writes eval/results/
    uv run python eval/run.py --limit 3    # quick pass
    uv run python eval/run.py --max-mb 40  # the run reported in the README
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import statistics
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from dotenv import load_dotenv

from pod_au_chocolat.pipeline import run

HERE = Path(__file__).parent
OUT = HERE / "results"
BUDGET_MB = 30  # Baker needs a sample per file type, not the whole dataset


def norm_license(s: str) -> str:
    s = (s or "").lower().strip().rstrip("/")
    s = s.split("/licenses/")[-1] if "/licenses/" in s else s
    s = re.sub(r"[^a-z0-9.]+", "-", s).strip("-")
    return s.replace("cc-by-", "cc-by-").replace(".0", "-0").replace("--", "-")


RAI_TERMS = {
    "dataCollection", "dataCollectionType", "dataBiases", "dataLimitations", "dataUseCases",
    "personalSensitiveInformation", "dataSocialImpact", "dataReleaseMaintenancePlan",
    "dataAnnotationProtocol", "dataPreprocessingProtocol",
}


def producer_rai(path: Path) -> int:
    """RAI values on the dataset node, under any prefix (rai:, cr: or bare)."""
    d = json.loads(path.read_text())
    return sum(1 for k, v in d.items() if k.split(":")[-1] in RAI_TERMS and v)


def one(pick: dict, retries: int = 2) -> dict:
    repo = pick["repo"]
    for attempt in range(retries + 1):
        work = Path(tempfile.mkdtemp(prefix="pac-eval-"))
        try:
            res = run(repo, workdir=work, budget_mb=BUDGET_MB)
            break
        except Exception as e:  # network blips on HF or the endpoint
            res = {"ok": False, "stage": "exception", "error": repr(e)[-500:]}
            time.sleep(5 * (attempt + 1))
        finally:
            shutil.rmtree(work, ignore_errors=True)
    row = {"repo": repo, "name": pick["name"], "ok": res.get("ok", False)}
    row["producer_rai"] = producer_rai(HERE / pick["producer_croissant"])
    lic = pick.get("license") or ""
    row["hf_license"] = "" if lic == "unspecified" else lic
    if not res.get("ok"):
        row["stage"] = res.get("stage")
        row["error"] = f"{res.get('stage')}: {res.get('error', '')[:300]}"
        return row
    f = res["filled"]
    row.update(
        valid=res["valid"],
        has_card=res["has_card"],
        license=f["license"],
        license_match=(bool(row["hf_license"]) and
                       norm_license(f["license"]) == norm_license(row["hf_license"])),
        rai_kept=len(f["rai"]),
        rai_dropped=len(f["rai_dropped"]),
        rai_fields=sorted(f["rai"]),
        files_used=res["files_used"],
        files_total=res["files_total"],
        timings=res["timings"],
    )
    (OUT / "croissants").mkdir(parents=True, exist_ok=True)
    (OUT / "croissants" / f"{repo.replace('/', '__')}.jsonld").write_text(
        json.dumps(res["croissant"], indent=2))
    (OUT / "fills").mkdir(parents=True, exist_ok=True)
    (OUT / "fills" / f"{repo.replace('/', '__')}.json").write_text(json.dumps(f, indent=2))
    return row


def summarize(rows: list[dict]) -> dict:
    ok = [r for r in rows if r["ok"]]
    lic = [r for r in ok if r["hf_license"]]
    return {
        "datasets": len(rows),
        "gated": sum(r.get("stage") == "gated" for r in rows),
        "unsupported_format": sum(r.get("stage") == "unsupported" for r in rows),
        "completed": len(ok),
        "valid": sum(r["valid"] for r in ok),
        "producer_with_any_rai": sum(r["producer_rai"] > 0 for r in rows),
        "ours_with_any_rai": sum(r["rai_kept"] > 0 for r in ok),
        "rai_fields_kept": sum(r["rai_kept"] for r in ok),
        "rai_fields_dropped": sum(r["rai_dropped"] for r in ok),
        "license_checked": len(lic),
        "license_match": sum(r["license_match"] for r in lic),
        "median_total_s": (round(statistics.median(r["timings"]["total_s"] for r in ok), 1)
                           if ok else None),
    }


def small_enough(repo: str, max_mb: int) -> bool:
    """True when every file type in the repo has a file under max_mb (CSV/JSONL always pass)."""
    from huggingface_hub import HfApi

    from pod_au_chocolat.sources import DATA_EXTS, HEAD_EXTS

    try:
        info = HfApi().dataset_info(repo, files_metadata=True)
    except Exception:
        return True  # let the run report gated or missing repos
    smallest = {}
    for s in info.siblings or []:
        ext = Path(s.rfilename).suffix.lower()
        if ext in DATA_EXTS and ext not in HEAD_EXTS:
            smallest[ext] = min(smallest.get(ext, 1e18), s.size or 0)
    return all(v <= max_mb * 1_000_000 for v in smallest.values())


def main() -> None:
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--out", help="results folder (default eval/results)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-mb", type=int, help="quick run: skip repos whose smallest file of a "
                    "type is bigger than this")
    a = ap.parse_args()
    global OUT
    if a.out:
        OUT = Path(a.out)

    picks = json.loads((HERE / "picks.json").read_text())["unique_datasets"][: a.limit]
    if a.max_mb:
        picks = [p for p in picks if small_enough(p["repo"], a.max_mb)]
        print(f"quick run: {len(picks)} datasets with files under {a.max_mb} MB", flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    with ThreadPoolExecutor(a.workers) as pool:
        futs = {pool.submit(one, p): p for p in picks}
        for fut in as_completed(futs):
            r = fut.result()
            rows.append(r)
            status = "ok" if r["ok"] else "FAIL " + r.get("error", "")[:80]
            print(f"[{len(rows)}/{len(picks)}] {r['repo']}: {status} "
                  f"rai={r.get('rai_kept', '-')}/{r.get('rai_dropped', '-')} "
                  f"valid={r.get('valid', '-')}", flush=True)
    rows.sort(key=lambda r: r["repo"].lower())
    summary = summarize(rows)
    (OUT / "rows.json").write_text(json.dumps(rows, indent=2))
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
