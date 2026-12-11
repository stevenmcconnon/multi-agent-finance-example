"""The bank-reconciliation engine behind one function: Python (the reference) or the Rust port.

In production: one engine, built into the service image, so every run uses the same code.
In this demo: Python is the default and the reference; Rust is opt-in (HR_RECON_ENGINE=rust after `make recon`)
    and held equal to it by a parity test, because a second language should prove itself before it is the default.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from ..config import settings
from . import checks
from .books import Books
from .checks import BankRec

REPO = Path(__file__).resolve().parents[3]


def recon_bin() -> Path:
    """HR_RECON_BIN, a relative path taken from the repo root so the answer does not depend on the caller's cwd."""
    return REPO / settings.hr_recon_bin


async def reconcile(books: Books) -> BankRec:
    engine = settings.hr_recon_engine
    if engine == "python":
        return checks.reconcile_bank(
            books.book_opening_cents, books.book_cash, books.bank_opening_cents, books.bank_lines
        )
    if engine != "rust":
        raise ValueError(f"unknown HR_RECON_ENGINE {engine!r} (python | rust)")
    payload = {
        "book_opening_cents": books.book_opening_cents,
        "bank_opening_cents": books.bank_opening_cents,
        "book": [x.model_dump(mode="json") for x in books.book_cash],
        "bank": [x.model_dump(mode="json") for x in books.bank_lines],
    }
    # shortcut: one subprocess per call with no timeout and no kill on cancel, upgrade when the engine
    # runs inside the request path of a service
    try:
        proc = await asyncio.create_subprocess_exec(
            str(recon_bin()),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(f"recon binary not found at {recon_bin()}; run `make recon`") from exc
    out, err = await proc.communicate(json.dumps(payload).encode())
    if proc.returncode != 0:
        raise RuntimeError(f"recon exited {proc.returncode}: {err.decode().strip()}")
    return BankRec.model_validate_json(out)
