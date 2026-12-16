"""B2B API (WP-31 slice 31a; SCR-122..124, SCR-126; REQ-106..109, REQ-180, REQ-182; slice 31b
SCR-125, SCR-127). Aggregates the b2b resource routers in their published order. Every write is
CSRF-protected, demo read-only, revision-checked and audited (platform.http.records.run_write).
Documents are recorded only: nothing is sent to a GST, IRP or e-way bill portal."""

from fastapi import APIRouter

from app.b2b.api import credit_notes, imports, invoices, masters, performance, receivables

router = APIRouter()
for module in (masters, invoices, credit_notes, imports, receivables, performance):
    router.include_router(module.router)
