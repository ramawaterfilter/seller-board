"""Cassette / fixture PII and secret scanner (tests.md, safety.md). Stdlib only.

    python api/tests/contract/scan_cassettes.py [PATH ...]

Without arguments scans contract cassettes (api/tests/contract/**/cassettes), test fixtures
(api/tests/**/fixtures, web/tests/**/fixtures), docs/, prompts/*.md and
prompts/.claude/rules/*.md; paths that do not exist are skipped. Flags Amazon order ids, ASINs,
e-mails, Bearer / Shopify tokens, GSTINs and *.myshopify.com domains. Allow-list only:
B0SYNTH\\d{3} ASINs, GSTINs containing SYNTH, @example.test e-mails, synth-*.myshopify.com.
Exit 1 with file:line: kind hits (the value is never printed), 0 when clean."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PATTERNS = {
    "amazon-order-id": (re.compile(r"\b\d{3}-\d{7}-\d{7}\b"), None),
    "asin": (re.compile(r"\bB0[A-Z0-9]{8}\b"), re.compile(r"B0SYNTH\d{3}")),
    "email": (
        re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),
        re.compile(r".*@example\.test"),
    ),
    "bearer-token": (re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{16,}=*"), None),
    "shopify-token": (re.compile(r"\bshp(?:at|ca|ss|pa)_[A-Za-z0-9]{8,}"), None),
    "gstin": (
        re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b"),
        re.compile(r".*SYNTH.*"),
    ),
    "shop-domain": (
        re.compile(r"\b[a-z0-9][a-z0-9-]*\.myshopify\.com\b", re.IGNORECASE),
        re.compile(r"synth-[a-z0-9-]*\.myshopify\.com", re.IGNORECASE),
    ),
}


def default_targets() -> list[Path]:
    targets = list((ROOT / "api/tests/contract").glob("**/cassettes"))
    for base in ("api/tests", "web/tests"):
        targets += (ROOT / base).glob("**/fixtures")
    targets.append(ROOT / "docs")
    targets += (ROOT / "prompts").glob("*.md")
    targets += (ROOT / "prompts/.claude/rules").glob("*.md")
    return targets


def files(targets):
    for target in targets:
        if target.is_file():
            yield target
        elif target.is_dir():
            yield from sorted(p for p in target.rglob("*") if p.is_file())


def scan(path: Path) -> list[str]:
    data = path.read_bytes()
    if b"\0" in data:  # binary (docx, xlsx, images): not text we can scan
        return []
    hits = []
    for number, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
        for name, (pattern, allowed) in PATTERNS.items():
            for match in pattern.finditer(line):
                if allowed is None or not allowed.fullmatch(match.group()):
                    hits.append(f"{path}:{number}: {name}")  # never echo the value
    return hits


def main(argv: list[str]) -> int:
    targets = [Path(a) for a in argv] if argv else default_targets()
    hits = [hit for path in files(targets) for hit in scan(path)]
    print("\n".join(hits) if hits else "scan_cassettes: clean")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
