# RAG evals (filing-question assistant)

Measures the filing assistant (`finance_agents.filing_assistant`): who may see which filing text (permission leak) and whether answers cite readable documents of the right form. Correctness here is no leak and grounded citations, not an exact number.

- `datasets/`: `permission_leak.jsonl` (8 cases) and `qa.jsonl` (12 questions). `corpus.py` is the in-memory corpus and fake stores; `conftest.py` wires the real turn graph over them.
- Offline, no model and no stack: `uv run pytest evals/rag -q` (also run by `make eval-gate`).
- Needs the live stack and a model: `uv run --extra evals python evals/rag/ragas_eval.py` and `.../deepeval_eval.py` (skip unless `HR_MODEL_BACKEND=bedrock` and the database answers; no score is recorded here).
- Details: [../README.md](../README.md).
