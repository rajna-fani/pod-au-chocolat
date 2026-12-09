"""Fill the fields Baker cannot read from files, and keep only what the card backs up.

The model reads the dataset card and Baker's structural summary and proposes a
description, a license and the RAI fields. Every RAI value has to come with a
verbatim quote from the card. If the quote is not in the card, the field is dropped.
No quote, no field.
"""

from __future__ import annotations

import json
import os
import re

from openai import OpenAI

RAI_FIELDS = {
    "data_collection": "How and where the data was gathered.",
    "data_biases": "Known biases in the data.",
    "data_limitations": "Known limitations, what the data should not be used for.",
    "data_use_cases": "Intended uses.",
    "personal_sensitive_information": "Whether it contains personal or sensitive data.",
    "data_social_impact": "Possible social impact.",
    "data_release_maintenance_plan": "Who maintains it and how it is updated.",
}

SCHEMA = {
    "type": "object",
    "properties": {
        "description": {"type": "string"},
        "license": {"type": "string"},
        "keywords": {"type": "array", "items": {"type": "string"}},
        "rai": {
            "type": "object",
            "properties": {
                k: {
                    "type": "object",
                    "properties": {"value": {"type": "string"}, "quote": {"type": "string"}},
                    "required": ["value", "quote"],
                }
                for k in RAI_FIELDS
            },
        },
    },
    "required": ["description", "license", "keywords", "rai"],
}

PROMPT = """You write dataset metadata. Use only the dataset card and the file summary below.

Return JSON with:
- description: 2 to 4 plain sentences on what the data is and how it is organised.
- license: an SPDX id (for example CC-BY-4.0, MIT, Apache-2.0) if the card states one, else "".
- keywords: up to 6 short topic keywords.
- rai: for each field below that the card actually addresses, an object with
  "value" (one or two sentences, your wording) and "quote" (an exact sentence or phrase
  copied from the card that supports it, at least 6 words). Leave a field out when the
  card says nothing about it. Do not guess.

RAI fields:
{fields}

DATASET CARD
------------
{card}

FILE SUMMARY (from croissant-baker)
-----------------------------------
{summary}
"""

CARD_LIMIT = 24_000  # characters; keeps the prompt well inside the 32k token context


def _norm(s: str) -> str:
    s = re.sub(r"[`*_>#|\[\]]", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def grounded(quote: str, card: str) -> bool:
    q = _norm(quote)
    return len(q.split()) >= 6 and q in _norm(card)


def client() -> tuple[OpenAI, str]:
    endpoint = os.environ["PAC_ENDPOINT_ID"]
    base = os.environ.get("PAC_BASE_URL", f"https://api.runpod.ai/v2/{endpoint}/openai/v1")
    model = os.environ.get("PAC_MODEL", "gpt-oss-20b")
    return OpenAI(base_url=base, api_key=os.environ["RUNPOD_API_KEY"], timeout=300), model


def propose(card: str, summary: str) -> dict:
    """One model call. Returns the raw proposal (not yet checked)."""
    oai, model = client()
    fields = "\n".join(f"- {k}: {v}" for k, v in RAI_FIELDS.items())
    msg = PROMPT.format(fields=fields, card=card[:CARD_LIMIT] or "(no card)", summary=summary)
    resp = oai.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": msg}],
        response_format={"type": "json_schema",
                         "json_schema": {"name": "metadata", "schema": SCHEMA}},
        temperature=0,
        max_tokens=4000,
    )
    return json.loads(resp.choices[0].message.content or "{}")


def check(proposal: dict, card: str) -> dict:
    """Split the proposal into kept and dropped RAI fields."""
    kept, dropped = {}, {}
    for k, v in (proposal.get("rai") or {}).items():
        if k not in RAI_FIELDS or not isinstance(v, dict) or not v.get("value"):
            continue
        (kept if grounded(v.get("quote", ""), card) else dropped)[k] = v
    return {
        "description": (proposal.get("description") or "").strip(),
        "license": (proposal.get("license") or "").strip(),
        "keywords": [k for k in proposal.get("keywords") or [] if k][:6],
        "rai": kept,
        "rai_dropped": dropped,
    }
