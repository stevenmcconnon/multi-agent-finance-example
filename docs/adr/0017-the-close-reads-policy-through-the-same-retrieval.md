# Architecture decision record (ADR) 0017: The close reads policy through the same retrieval as the chat path

Status: accepted · 2026-12

## Context

The month-end close cites written finance policies (`close/policies.py`, FIN-POL-002, 004, 007 and 009). Until now its
`search_documents` tool read them through `PolicyRetriever`, a keyword match over four paragraphs held in code. The chat
path reads filings through something stronger: dense plus sparse candidates in Postgres with pgvector
([ADR 0001](0001-pgvector-over-opensearch.md)), the access control list (ACL) predicate applied in Structured Query Language (SQL) before fusion,
a reranker with a relevance floor ([ADR 0009](0009-rerank-relevance-floor.md)), and citations. A policy library is a
real retrieval problem as soon as it grows past four paragraphs, so the close should use the same machinery, not a
second, weaker copy of it.

## Decision

1. **The policies stay in code and are ingested as documents.** `ingest.cli policies` writes each policy through the
   ordinary `ingest/writer.py` as a document with `source = 'policies'` and access rows for the `finance` group
   (`ingest/acl.py`, form `policy`). It is chunked and embedded like a filing, idempotent on a content hash, and a
   changed policy replaces its chunks. Run it with `uv run python -m finance_agents.ingest.cli policies`.
2. **The close's `search_documents` chooses its retriever by `HR_POLICY_RETRIEVER`** (`close/policies.py`
   `get_policy_retriever`): `offline` (the default) is `PolicyRetriever`, now documented as the offline adapter of the
   same `Retriever` port; `database` is `PgHybridRetriever` limited to the `policies` source by a `source` filter that
   sits in the same SQL `WHERE` as the access predicate (`retrieval/sql.py` `SOURCE_FILTER`). The switch is explicit, as
   `HR_LEDGER_URL` is, and not a probe of the database: a probe would make the close's output, and the offline eval
   suites, depend on whether a container happened to be running.
3. **Retrieval quality is a test.** `tests/test_close_retrieval.py` holds 15 labelled questions (12 with one right policy, 3
   with none) and measures recall@1, recall@2 and "no answer" correctness on both adapters. Database cases are skipped
   when `DATABASE_URL` does not answer, as the other database tests are. It also asserts that the query the close path
   sends carries `sql.ACL_PREDICATE` ahead of `ORDER BY` and `LIMIT`, and that a reader outside the access list gets
   nothing from Postgres.
4. **The Analyst's query no longer names the account.** A policy never names an account; with the name in the query the
   reranker scored the prepaid policy -0.8 (under the 0.0 floor) and the explanation lost its policy citation, and
   without it +0.4. With that change `make close-demo` prints the same text on both adapters.

## Measured

Measured on 2026-12-10 with Postgres 16 and pgvector from this repository's `docker-compose.yml` (`docker compose up -d
postgres`, then `uv run --extra dev pytest tests/test_close_retrieval.py -q`). Corpus: 4 policy documents, 4 chunks (the
five filings in the same database are excluded by the source filter). Embedder `jinaai/jina-embeddings-v2-small-en`,
reranker `Xenova/ms-marco-MiniLM-L-12-v2`, `rerank_top_n` 2, so k is 2 (at k = 4 any retriever scores 1.0 here).

| Adapter | recall@1 | recall@2 | no-answer correct (3 questions) |
|---|---|---|---|
| Offline keyword (`PolicyRetriever`) | 75% (9 of 12) | 92% (11 of 12) | 67% (2 of 3) |
| Hybrid, default floor 0.0 | 42% (5 of 12) | 42% (5 of 12) | 100% (3 of 3) |
| Hybrid, floor off | 92% (11 of 12) | 100% (12 of 12) | 0% (0 of 3) |

The honest reading: the ranking is good (the right policy is first for 11 of 12 questions and second for the twelfth),
but the relevance floor was set on the annual reports and does not suit short policy paragraphs. It drops 7 of 12 right
answers (for example "annual license paid up front" scores -10.8) while the best wrong answer for an unanswerable
question scores -8.0, so no single threshold separates the two on this set. The close keeps the default floor: when
nothing is returned the Analyst's explanation is withheld and a person writes it, whereas a wrong citation would look
grounded. These are 15 questions written by the author, not a held-out set, and nothing here is a latency or scale figure.

## Alternatives

- **Put all four policies in the prompt.** At this corpus size it is better: four paragraphs are about 150 words, fit in
  any context window, cost nothing to retrieve, cannot miss, and need no database. It was not chosen because it does not
  carry access control (every caller would see every policy), cannot cite a chunk, and stops working when the library
  grows to hundreds of pages, which is the case a controller's real policy manual is. The offline adapter exists for the
  same reason the demo does: so the close runs with the stack down.
- **Probe the database and choose automatically.** Rejected for the output-stability reason above.
- **Filter the source after retrieval.** Keeps the retriever untouched, but filings would compete for the candidate
  slots, so a policy could be crowded out of the top candidates as the corpus grows.
- **A floor tuned for policies.** Tempting, and tuned on 15 questions it would be fitted to them; set it from a larger
  labelled set when there is one (`HR_RERANK_MIN_SCORE`).

## Consequences

- One retrieval path, one access predicate, one audit row per search (`kind=retrieval`), for filings and policies.
- The database adapter's readers are the `finance` group. The SQL predicate matches users and groups, not role names, so
  the offline adapter's `role:admin` reader has no database equivalent: a controller who is not in `finance` finds no
  policy in database mode (`shortcut:` in `ingest/acl.py`).
- A policy removed from the code is not removed from the database; `cli policies` only writes. Soft-delete it with
  `documents.deleted_at` until the command does.
- `retrieval/sql.py` gained one optional parameter (`source`) on the dense and sparse queries; the chat path passes
  `None`, which matches every source, and the pinned predicate is unchanged.
