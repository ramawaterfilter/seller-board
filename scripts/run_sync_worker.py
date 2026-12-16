"""Run the WP-12 Shopify sync worker from the repository root (reads the root .env)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api" / "src"))

from app.ingestion.worker import main  # noqa: E402

if __name__ == "__main__":
    main()
