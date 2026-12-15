"""Seed the read-only SYNTH demo workspace with the synthetic 4-store ledger (replica M2).

Local only: RCI_ENV=local and a localhost rci_local database. Idempotent: re-running with
the same or a later --as-of only adds missing days.
    uv run python scripts/seed_demo_ledger.py [--as-of 2026-12-14] [--days 365]
"""

import argparse
import sys
from datetime import UTC, date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api" / "src"))

from app.inventory.service.demo import seed_inventory
from app.ledger.service.demo_seed import seed_demo
from app.settings import Settings
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def main():
    parser = argparse.ArgumentParser(description="Seed the synthetic demo ledger.")
    parser.add_argument("--as-of", type=date.fromisoformat, default=datetime.now(UTC).date())
    parser.add_argument("--days", type=int, default=365)
    args = parser.parse_args()
    settings = Settings()
    url = make_url(settings.database_url.get_secret_value()) if settings.database_url else None
    if (
        settings.env != "local"
        or not url
        or url.host not in {"localhost", "127.0.0.1"}
        or url.database != "rci_local"
        or not 1 <= args.days <= 730
    ):
        raise SystemExit("Local rci_local database only, with 1..730 days.")
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.begin() as conn:
            workspace = conn.execute(
                text("SELECT id FROM ws.workspace WHERE name='SYNTH Demo' AND demo_mode=true")
            ).scalar_one_or_none()
            if workspace is None:
                raise SystemExit("Run scripts/initialize_local_auth.py first (creates SYNTH Demo).")
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('synth-demo-ledger'))"))
            result = seed_demo(conn, workspace, args.as_of, args.days, not_after=datetime.now(UTC))
            seed_inventory(conn, workspace, args.as_of, args.days)  # M6b stock, POs, suppliers
    finally:
        engine.dispose()
    print(
        f"raw written {result.raw_written}, duplicates skipped {result.duplicates}, "
        f"unclassified fee codes {sorted(result.unclassified_fee_codes)}, "
        f"unmapped skus {sorted(result.unmapped_skus)}"
    )


if __name__ == "__main__":
    main()
