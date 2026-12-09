# Deploy the CPU worker

Env: PAC_ENDPOINT_ID (optional, your vLLM endpoint) and RUNPOD_API_KEY set as a Runpod secret, `{{ RUNPOD_SECRET_name }}`. Without them the worker runs structure only.

- From Hub: push to a public GitHub repo, create a GitHub release, then Hub > Add your repo. After review: Deploy > Create Endpoint.
- GitHub integration: Serverless > New Endpoint > GitHub repo, pick this repo and branch, CPU worker, Dockerfile at root.
- Docker: `docker build --platform linux/amd64 -t <user>/pod-au-chocolat:0.1.0 . && docker push <user>/pod-au-chocolat:0.1.0`, then New Endpoint > Docker image, CPU.

Test: `{"input": {"source": "THU-KEG/AgentIF", "use_model": false}}` or `{"input": {"zip_b64": "<base64 zip>", "name": "my-data"}}`.
Local: `uv run python handler.py --test_input '{"input": {"source": "THU-KEG/AgentIF", "use_model": false}}'`
