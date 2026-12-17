"""Backend architecture guard (docs/knowledge-bank/WEB_ARCHITECTURE_PLAN.md section 5.3).

Walks every module under api/src/app with `ast` (no DB, no imports executed). Context = first
package under app/, layer = domain|service|repo|api folder inside it. allowlist.json holds
today's violation count per rule and file (module-size: today's line count). Above the cap
fails (new violation); below it fails too until the cap is lowered, so the list only shrinks.

foreign-write: a repo module may INSERT / UPDATE / DELETE only its own context's schema; a write
to another context's table goes through that context's service (AGENTS.md Layout). Context ->
schema: workspace ws, ingestion ing, ledger ledger, costing cost, inventory inv, b2b b2b, tax tax,
profit profit, alerts alert, customers cust, moneyback mb, reporting rep, platform platform
(spec §2 also names advertising ads, automation auto, explain xpl). Documented permanent
exceptions are in FOREIGN_WRITES below, each with its reason.
"""

import ast
import json
import re
from functools import cache
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2] / "src" / "app"
ALLOWED: dict[str, dict[str, int]] = json.loads(
    (Path(__file__).with_name("allowlist.json")).read_text(encoding="utf-8")
)
CONTEXTS = {p.name for p in APP.iterdir() if p.is_dir() and not p.name.startswith("__")}
LAYERS = {"domain", "service", "repo", "api"}
FRAMEWORKS = {"fastapi", "starlette", "sqlalchemy", "pydantic"}
RULES = (
    "sql-outside-repo",
    "domain-purity",
    "api-imports",
    "cross-context",
    "foreign-write",
    "module-size",
)
# Permanent exceptions (not the shrinking allow-list): platform plumbing that must speak SQL.
SQL_PLUMBING = {
    "platform/audit.py": "append-only platform.audit_log writer used by every context",
    "platform/database.py": "session GUCs (RLS workspace/actor) and alembic version probe",
}
SCHEMA = {
    "workspace": "ws",
    "ingestion": "ing",
    "ledger": "ledger",
    "costing": "cost",
    "inventory": "inv",
    "b2b": "b2b",
    "tax": "tax",
    "profit": "profit",
    "alerts": "alert",
    "customers": "cust",
    "moneyback": "mb",
    "reporting": "rep",
    "platform": "platform",
    "advertising": "ads",
    "automation": "auto",
    "explain": "xpl",
}
WRITE = re.compile(r"\b(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+(\w+)\.")
# Permanent foreign-write exceptions: repo module -> (other schemas it may write, why).
FOREIGN_WRITES = {
    "ledger/repo/raw.py": (
        {"ing"},
        "raw-first store: every ledger fact appends ing.raw_payload / ing.raw_receipt first",
    ),
    "ledger/repo/events.py": (
        {"ads"},
        "ads.ad_spend_day is a raw-first ledger-writer fact; no advertising package exists yet",
    ),
    "ledger/repo/demo.py": (
        {"ws", "ing", "ads", "cost"},
        "demo seeder: one transaction of synthetic stores, connector, ad account and catalogue",
    ),
    "b2b/repo/demo.py": (
        {"ws", "tax"},
        "demo seeder: synthetic B2B store, entity GST setting and HSN rates",
    ),
}


def where(module: str) -> tuple[str | None, str | None]:
    """'app.costing.api.routes' -> ('costing', 'api'); non-context modules -> (None, None)."""
    parts = module.split(".")
    if len(parts) < 3 or parts[0] != "app" or parts[1] not in CONTEXTS:
        return None, None
    return parts[1], parts[2] if parts[2] in LAYERS else None


def check(rel: str, source: str) -> list[tuple[str, int, str]]:
    """Return (rule, line, detail) for one module; rel is relative to api/src/app."""
    ctx, layer = where("app." + rel.removesuffix(".py").replace("/", "."))
    tree = ast.parse(source)
    imports: list[tuple[int, str]] = []
    text_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports += [(node.lineno, a.name) for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            imports += [(node.lineno, f"{node.module}.{a.name}") for a in node.names]
            if node.module.split(".")[0] == "sqlalchemy":
                text_names |= {a.asname or a.name for a in node.names if a.name == "text"}
    out = []
    if layer != "repo" and rel not in SQL_PLUMBING:
        out += [
            ("sql-outside-repo", n.lineno, "text() SQL")
            for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in text_names
        ]
    for line, name in imports:
        tctx, tlayer = where(name)
        if layer == "domain":
            framework = name.split(".")[0] in FRAMEWORKS
            if framework or tctx == "platform" or tlayer in {"service", "repo", "api"}:
                out.append(("domain-purity", line, name))
            continue  # domain -> other domain is pure; nothing else to check
        if ctx is None or tctx is None:
            continue
        if tctx == ctx:
            if layer == "api" and tlayer not in {"service", "api", "domain"}:
                out.append(("api-imports", line, name))
        elif tctx != "platform" and tlayer not in {"service", "domain"}:
            out.append(("cross-context", line, name))
    if layer == "repo":
        own = {SCHEMA.get(ctx, ctx), *FOREIGN_WRITES.get(rel, (set(),))[0]}
        out += [
            ("foreign-write", n.lineno, " ".join(m[0].split()))
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            for m in WRITE.finditer(n.value)
            if m[2] not in own
        ]
    limit = 400 if layer == "api" else 600
    if (n := len(source.splitlines())) > limit:
        out.append(("module-size", n, f"{n} lines > {limit}"))
    return sorted(out, key=lambda hit: hit[1])


@cache
def scan() -> dict[str, dict[str, list[str]]]:
    """rule -> {relative path: ['line: detail', ...]} over the whole app package."""
    found: dict[str, dict[str, list[str]]] = {rule: {} for rule in RULES}
    for path in sorted(APP.rglob("*.py")):
        rel = path.relative_to(APP).as_posix()
        for rule, line, detail in check(rel, path.read_text(encoding="utf-8")):
            found[rule].setdefault(rel, []).append(f"{line}: {detail}")
    return found


def measure(rule: str, hits: list[str]) -> int:
    """Ratchet value: number of hits, or the module's line count for module-size."""
    return int(hits[0].split(":")[0]) if rule == "module-size" else len(hits)


@pytest.mark.parametrize("rule", RULES)
def test_layer_rule(rule: str) -> None:
    found, allowed = scan()[rule], ALLOWED.get(rule, {})
    problems = []
    for p in sorted(set(found) | set(allowed)):
        now, cap = measure(rule, found[p]) if p in found else 0, allowed.get(p, 0)
        if now > cap:
            problems += [f"  NEW   {rule} {p} ({now} > allowed {cap}): {hit}" for hit in found[p]]
        elif now < cap:
            problems.append(f"  FIXED {rule} {p}: now {now}, lower its cap to {now} (0: delete)")
    assert not problems, "Architecture guard (plan 5.3):\n" + "\n".join(problems)


@pytest.mark.parametrize(
    ("rule", "rel", "source"),
    [
        ("sql-outside-repo", "costing/service/x.py", "from sqlalchemy import text as t\nt('x')"),
        ("domain-purity", "costing/domain/x.py", "from pydantic import BaseModel"),
        ("domain-purity", "costing/domain/x.py", "import app.platform.audit"),
        ("api-imports", "costing/api/x.py", "from app.costing.repo import products"),
        ("cross-context", "reporting/service/x.py", "from app.profit.api.routes import router"),
        (
            "foreign-write",
            "costing/repo/x.py",
            'from sqlalchemy import text\ntext("UPDATE ws.store")',
        ),
        ("foreign-write", "ingestion/repo/x.py", 'f"INSERT INTO cost.product ({cols})"'),
        ("foreign-write", "ledger/repo/demo.py", '"DELETE FROM b2b.invoice"'),
        ("module-size", "costing/api/x.py", "x = 1\n" * 401),
    ],
)
def test_checker_detects(rule: str, rel: str, source: str) -> None:
    assert rule in {r for r, _, _ in check(rel, source)}


def test_checker_allows_clean_code() -> None:
    assert not check("costing/repo/x.py", "from sqlalchemy import text\ntext('SELECT 1')")
    assert not check(
        "costing/repo/x.py",
        'text("INSERT INTO cost.product SELECT * FROM ws.store ON CONFLICT DO UPDATE SET a = 1")',
    )
    assert not check("ledger/repo/raw.py", '"INSERT INTO ing.raw_payload"')
    assert not check(
        "costing/domain/x.py", "from decimal import Decimal\nimport app.profit.domain.pnl"
    )
    assert not check(
        "costing/api/x.py", "from app.costing.service import cogs\nimport app.platform.audit"
    )
    assert not check("reporting/service/x.py", "from app.profit.service import report")
    assert not check("platform/audit.py", "from sqlalchemy import text\ntext('SELECT 1')")
