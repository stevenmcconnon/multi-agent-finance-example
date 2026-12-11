"""The finance policies (close/policies.py) as documents: the `policies` source, next to `edgar`.

Same writer as a filing: chunk, embed, access-control rows, one transaction, nothing written when the content hash is
unchanged, and a changed policy replaces its chunks. The policies stay in code as the source; this only copies them.

In production: a policy is a controlled document in the policy system, and a change in it starts an ingest.
In this demo: the four paragraphs in close/policies.py, loaded by `cli policies`, because there is no policy system.
"""

from __future__ import annotations

from typing import Any

from ..close.policies import POLICIES, SOURCE, VERSION
from . import writer


def messages(org_id: str) -> list[dict[str, Any]]:
    return [
        {
            "org_id": str(org_id),
            "source": SOURCE,
            "source_id": pid,
            "version": VERSION,
            "form": "policy",  # ingest/acl.py: who may read it
            "title": f"{pid} {title}",
            "uri": f"policy://{pid}",
        }
        for pid, (title, _) in POLICIES.items()
    ]


def chunk_of(pid: str) -> tuple[str, str]:
    """One chunk per policy (each is a single paragraph). The title leads the text so it can be matched and embedded."""
    title, text = POLICIES[pid]
    return pid, f"{title}. {text}"


async def ingest(org_id: str) -> dict[str, bool]:
    """{policy id: written}. A policy already stored with the same text reports False."""
    out: dict[str, bool] = {}
    for msg in messages(org_id):
        section, text = chunk_of(msg["source_id"])
        res = await writer.write(msg, text.encode(), "text/plain", [(section, text)], [])
        out[msg["source_id"]] = not res["skipped"]
    return out
