<p align="center">
  <img src="assets/logo.svg" width="112" alt="pod-au-chocolat logo">
</p>

<h1 align="center">pod-au-chocolat 🥐💜</h1>

<p align="center">
  Dataset in. Validated Croissant out.<br>
  The parts a parser can't read get written by an open model on Runpod, and every RAI field has to quote the dataset card.
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-yellow.svg" alt="MIT"></a>
  <img src="https://img.shields.io/badge/python-3.12-blue" alt="Python 3.12">
  <img src="https://img.shields.io/badge/Runpod-Serverless-673AB7" alt="Runpod Serverless">
  <img src="https://img.shields.io/badge/model-gpt--oss--20b-444" alt="gpt-oss-20b">
  <a href="https://github.com/MIT-LCP/croissant-baker"><img src="https://img.shields.io/badge/built%20on-croissant--baker-c47a2c" alt="croissant-baker"></a>
  <img src="https://img.shields.io/badge/NeurIPS%202026-Runpod%20booth%20hackathon-8A2BE2" alt="NeurIPS 2026 hackathon">
</p>

---

[Croissant](https://mlcommons.org/working-groups/data/croissant/) is the metadata format NeurIPS asks for with every Datasets & Benchmarks submission. [croissant-baker](https://github.com/MIT-LCP/croissant-baker) already writes the technical half from the files: record sets, columns, types, checksums. The other half is prose: a description, the license, and the Responsible AI (RAI) fields such as how the data was collected, known biases, limitations and intended use. Those are rarely filled in.

**Of the 25 Croissant files linked from the NeurIPS 2025 Datasets & Benchmarks papers in our sample, 0 have a single RAI field filled in.** 24 of the 25 are the file Hugging Face generates automatically for each dataset, which leaves the RAI fields empty. The one written by hand has none either.

pod-au-chocolat drafts those fields. Point it at a Hugging Face dataset or drop in your files. croissant-baker reads the structure, gpt-oss-20b on a Runpod Serverless endpoint reads the dataset card and drafts the prose, and a plain string check throws out any RAI field the model can't back with a verbatim quote from the card. What's left gets baked into the file and run through the validator.

<p align="center"><b><a href="https://xn144engyy4jc1-8000.proxy.runpod.net">Try it live on Runpod</a></b> · <a href="https://xn144engyy4jc1-8000.proxy.runpod.net/?example=Xinran0906/CineTechBench">open a cached example</a></p>

<p align="center"><img src="assets/demo.png" width="860" alt="Web demo showing a baked Croissant with RAI fields and their supporting quotes"></p>

## Results

A run on the [NeurIPS 2025 Datasets & Benchmarks sample](eval/picks.json) from croissant-baker's evaluation. To keep it fast on conference wifi, this run took the 21 datasets where the smallest file of each type is under 40 MB (`uv run python eval/run.py --max-mb 40`; CSV and JSONL always qualify because only their first 4 MB is read). One is gated on Hugging Face and two ship only formats croissant-baker doesn't read, which leaves 18.

| | Croissant files linked from the papers | pod-au-chocolat |
|---|---|---|
| Passes `croissant-baker validate` | n/a | **18 / 18** |
| Has at least one RAI field | **0 / 18** | **10 / 18** |
| RAI fields written | 0 | **17**, each with a quote from the card |
| RAI fields the model proposed but couldn't back with a quote | n/a | 5, dropped |
| License matches the license on Hugging Face | n/a | **16 / 16** (the other 2 have none, and the model left it blank) |
| Median time per dataset, fetch to validated file | n/a | 49 s |

Eight datasets got no RAI fields. For seven, the model proposed none it could support from the card. The eighth (worldmodelbench) has no dataset card, so the model was not called. Leaving a field empty when the card is silent is the intended behaviour.

We ran the same eval two more times ([`eval/repeats/`](eval/repeats/)). Across all 3 runs every file passed the validator (18 / 18 each time), the license matched 16 / 16 each time, and the kept RAI fields stayed between 16 and 18 across 10 to 11 datasets.

Per-dataset rows are in [`eval/results/rows.json`](eval/results/rows.json), every baked file is in [`eval/results/croissants/`](eval/results/croissants/), and every model answer with its quotes is in [`eval/results/fills/`](eval/results/fills/).

## How it works

```
 Hugging Face id            croissant-baker          gpt-oss-20b on              quote check          croissant-baker
 or your files     ──▶      reads structure   ──▶    Runpod Serverless   ──▶     against the   ──▶    re-bake + validate
 (sampled)                  (record sets,            (description, license,      dataset card         (official
                            types, hashes)           keywords, RAI + quote)      (drop if missing)     validator)
```

1. **Fetch a sample.** Baker needs one file of each type to learn the structure, so big datasets are sampled. CSV and JSONL files are read from the start; Parquet, images and the rest take the smallest file of each type. File entries in the output point at the real files on the Hub with their real size and sha256, so the sample never leaks into the metadata.
2. **Bake the structure** with croissant-baker.
3. **Fill the prose.** One call to gpt-oss-20b on Runpod Serverless with the dataset card and a short summary of what Baker found. The request passes a JSON schema, so the reply comes back in a fixed shape. For each RAI field the model must return a value and a quote of at least six words copied from the card.
4. **Check every quote.** If the quote isn't in the card (case, whitespace and markdown ignored), the field is dropped. No quote, no field. Dropped fields are shown in the UI, so you can see what the model tried.
5. **Re-bake and validate.** The kept fields go in through croissant-baker's own `--rai-*` flags, and the result goes through `croissant-baker validate`.

## Runpod

| Piece | What runs where |
|---|---|
| Model | `openai/gpt-oss-20b` on the [vLLM worker](https://github.com/runpod-workers/worker-vllm) from the Runpod Hub, one 48 GB GPU, queue endpoint, OpenAI-compatible route |
| Scaling | 0 to 2 workers, FlashBoot, scales to zero after 2 minutes idle, billed per second |
| Web demo | The FastAPI app on a Runpod CPU pod (4 vCPU), cloned from this repo at boot, with the API key in a Runpod secret |
| Worker | `handler.py` + `Dockerfile` + `.runpod/hub.json` package the whole pipeline as a CPU Serverless worker that is ready to list on the Hub |
| Config | [`deploy/endpoint.json`](deploy/endpoint.json) holds the exact endpoint settings |

Everything in this repo, including the eval and all testing, cost about $1 on Runpod. The endpoint costs nothing while idle.

## Run it

You need [uv](https://docs.astral.sh/uv/) and a Runpod account.

**1. Model endpoint.** In the Runpod console open Hub, pick vLLM, and deploy it with the settings in [`deploy/endpoint.json`](deploy/endpoint.json) (model `openai/gpt-oss-20b`, a 48 GB GPU, the env vars listed there). Copy the endpoint id.

**2. Keys.**

```bash
git clone https://github.com/rajna-fani/pod-au-chocolat && cd pod-au-chocolat
cp .env.example .env    # fill in RUNPOD_API_KEY and PAC_ENDPOINT_ID
uv sync
```

**3. Bake something.**

```bash
uv run pod-au-chocolat smmile/SMMILE -o smmile.jsonld      # Hugging Face dataset
uv run pod-au-chocolat ./my-dataset -o my.jsonld           # local folder
uv run pod-au-chocolat ./my-dataset --no-model             # structure only, no endpoint needed
```

**4. Web demo.**

```bash
uv run uvicorn pod_au_chocolat.web.app:app --port 8000
```

Open http://localhost:8000. The examples load instantly from the eval run; typing an id and pressing Bake runs live. Uploads are processed in a temp folder and deleted.

**5. As a Runpod worker.** See [`deploy/worker.md`](deploy/worker.md). Input is `{"source": "owner/name"}` or `{"zip_b64": "...", "name": "..."}`.

**6. Reproduce the eval.**

```bash
uv run python eval/run.py --max-mb 40   # the 21-dataset run above, writes eval/results/
uv run python eval/run.py               # all 25 datasets
uv run pytest                           # unit tests
```

## Limits

- RAI fields are only as rich as the dataset card. The quote check makes sure they come from it.
- Description, license and keywords are drafted from the card and are worth a quick read before you submit.

## The idea

<p align="center"><img src="assets/bakery.jpg" width="720" alt="A croissant chef next to a Runpod server"></p>

Croissant, baked on a pod. Hence the name.

## Prior work

This project was built during NeurIPS 2026, starting December 7. It uses these existing open-source pieces, which are not part of what we ask to be judged:

- [croissant-baker](https://github.com/MIT-LCP/croissant-baker) (MIT), an existing open-source library from MIT-LCP, installed from PyPI unchanged for the structural bake and validation.
- The 25-dataset NeurIPS 2025 sample (`eval/picks.json`) and the submitted Croissant files (`eval/producer_croissants/`) come from croissant-baker's evaluation set, MIT license.
- The vLLM worker from the Runpod Hub and the `openai/gpt-oss-20b` weights.

Everything else in this repo (the fill and quote check, sampling, web demo, Runpod worker, eval and its results) is new.

## Team

<img src="assets/mascot-badge.png" width="120" align="right" alt="pod-au-chocolat mascot">

Rajna Fani, rajnafani35@gmail.com, rajnaf@mit.edu

## License

MIT. See [LICENSE](LICENSE).
