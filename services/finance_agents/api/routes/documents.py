"""The documents list: the filings the caller may see, by the same access control list (ACL) predicate the
retriever uses.

It deliberately builds no ACL of its own (`retrieval/sql.py` owns it) and returns metadata only, never document text.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from ... import db
from ...retrieval import sql
from ..dependencies import Caller

router = APIRouter()

# The documents list is the same ACL predicate the retriever uses; `c` is the alias it expects.
DOCUMENTS_SQL = f"""
SELECT d.id, d.title, d.uri, d.version, d.metadata
FROM (SELECT id AS document_id, org_id FROM documents) c
JOIN documents d ON d.id = c.document_id
WHERE {sql.SCOPE_PREDICATE}
ORDER BY d.ingested_at DESC
LIMIT %(k)s
"""


@router.get("/documents")
async def documents(principal: Caller, limit: Annotated[int, Query(ge=1, le=500)] = 50) -> list[dict]:
    return await db.fetch(DOCUMENTS_SQL, {**sql.acl_params(principal), "k": limit})
