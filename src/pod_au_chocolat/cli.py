"""pod-au-chocolat <hf-id-or-folder> [-o out.jsonld] [--no-model]"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from .pipeline import run


def main() -> None:
    load_dotenv()
    p = argparse.ArgumentParser(prog="pod-au-chocolat")
    p.add_argument("source", help="Hugging Face dataset id or URL, or a local folder")
    p.add_argument("-o", "--output", default="croissant.jsonld")
    p.add_argument("--no-model", action="store_true", help="structure only, skip the model")
    a = p.parse_args()

    res = run(a.source, use_model=not a.no_model)
    if not res["ok"]:
        raise SystemExit(f"failed at {res['stage']}:\n{res['error']}")
    Path(a.output).write_text(json.dumps(res["croissant"], indent=2))
    f = res["filled"]
    print(f"{res['name']}: valid={res['valid']} license={f['license'] or '-'} "
          f"rai kept={len(f['rai'])} dropped={len(f['rai_dropped'])} {res['timings']}")
    print(f"wrote {a.output}")
