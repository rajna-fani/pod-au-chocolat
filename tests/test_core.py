import io
import json
import zipfile
from pathlib import Path

import pytest

import handler
from pod_au_chocolat import fill
from pod_au_chocolat.pipeline import run
from pod_au_chocolat.sources import parse_hf_id

CARD = """# Demo
The images were collected from public hospital archives between 2015 and 2020.
Labels may under-represent rare conditions because annotators saw few examples.
License: CC-BY-4.0
"""


def test_quote_found_in_card_is_kept():
    proposal = {
        "description": "d", "license": "CC-BY-4.0", "keywords": ["x"],
        "rai": {"data_collection": {
            "value": "Collected from hospital archives.",
            "quote": "The images were collected from public hospital archives",
        }},
    }
    out = fill.check(proposal, CARD)
    assert list(out["rai"]) == ["data_collection"]
    assert out["rai_dropped"] == {}


def test_made_up_quote_is_dropped():
    proposal = {
        "description": "d", "license": "", "keywords": [],
        "rai": {"data_biases": {
            "value": "Skews toward older patients.",
            "quote": "The cohort skews heavily toward patients over sixty",
        }},
    }
    out = fill.check(proposal, CARD)
    assert out["rai"] == {}
    assert "data_biases" in out["rai_dropped"]


def test_short_quote_is_dropped():
    assert not fill.grounded("hospital archives", CARD)


def test_quote_match_ignores_case_and_markdown():
    card = "**Labels** may *under-represent* rare   conditions because annotators saw few examples."
    assert fill.grounded("labels may under-represent rare conditions because annotators", card)


def test_unknown_rai_field_is_ignored():
    out = fill.check({"rai": {"favourite_colour": {"value": "v", "quote": "q"}}}, CARD)
    assert out["rai"] == {} and out["rai_dropped"] == {}


@pytest.mark.parametrize("text,expected", [
    ("smmile/SMMILE", "smmile/SMMILE"),
    ("https://huggingface.co/datasets/THU-KEG/AgentIF", "THU-KEG/AgentIF"),
    ("../../etc", None),
    ("not an id", None),
])
def test_parse_hf_id(text, expected):
    assert parse_hf_id(text) == expected


def _zip(entries: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, body in entries.items():
            zf.writestr(name, body)
    return buf.getvalue()


def test_worker_rejects_path_traversal(tmp_path):
    with pytest.raises(ValueError):
        handler._unzip(_zip({"../evil.csv": "a,b\n1,2\n"}), tmp_path)
    assert not (tmp_path.parent / "evil.csv").exists()


def test_structure_only_bake_is_valid(tmp_path):
    data = tmp_path / "visits"
    data.mkdir()
    (data / "visits.csv").write_text("id,age,unit\n1,54,icu\n2,61,ward\n")
    res = run(data, workdir=tmp_path / "work", use_model=False)
    assert res["ok"] and res["valid"]
    names = [rs["name"] for rs in res["croissant"]["recordSet"]]
    assert "visits" in names
    json.dumps(res["croissant"])  # serializable


def test_package_has_no_local_paths():
    root = Path(__file__).parents[1]
    for p in [*root.glob("src/**/*.py"), root / "handler.py", root / "README.md"]:
        assert "/Users/" not in p.read_text(), p
