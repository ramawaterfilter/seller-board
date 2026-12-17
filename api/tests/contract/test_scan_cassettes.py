"""The cassette / fixture scanner (tests.md): the recorded cassettes are clean, a file with real-
looking identifiers fails with file:line hits, and the allow-list passes. CON-05, REQ-123."""

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.req("REQ-123")
HERE = Path(__file__).parent
SCANNER = HERE / "scan_cassettes.py"


def scan(*paths):
    return subprocess.run(
        [sys.executable, str(SCANNER), *map(str, paths)], capture_output=True, text=True
    )


def test_con05_cassettes_are_clean():
    result = scan(*HERE.glob("**/cassettes"))
    assert result.returncode == 0, result.stdout


def test_scanner_flags_each_pattern_and_allows_the_synthetic_ones(tmp_path):
    # Built at runtime so no real-looking identifier is committed in this file.
    bad = [
        "-".join(["402", "1234567", "7654321"]),
        "B0" + "7XK2M9QZ",
        "buyer" + "@" + "mail.example.com",
        "Authorization: Bearer " + "a1B2" * 6,
        "shp" + "at_" + "0f" * 16,
        "29" + "ABCDE" + "1234" + "F1Z5",
        "real-store" + ".myshopify.com",
    ]
    good = [
        "B0SYNTH001",
        "29SYNTH1234F1Z5",
        "ops@example.test",
        "synth-contract.myshopify.com",
    ]
    (tmp_path / "bad.json").write_text("\n".join(bad + good), encoding="utf-8")
    result = scan(tmp_path)
    assert result.returncode == 1
    hits = result.stdout.splitlines()
    kinds = [h.rsplit(": ", 1)[1] for h in hits]
    assert kinds == [
        "amazon-order-id",
        "asin",
        "email",
        "bearer-token",
        "shopify-token",
        "gstin",
        "shop-domain",
    ]
    assert hits[0].startswith(f"{tmp_path / 'bad.json'}:1:")
    assert not any(v in result.stdout for v in bad)  # hits never echo the value
