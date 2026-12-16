"""Every error-envelope code the API can return is listed in app.errors.ERROR_CODES and in the
OpenAPI enum (.claude/rules/errors.md: "add new codes to errors.py and the OpenAPI enum")."""

import ast
from pathlib import Path

from app.errors import ERROR_CODES
from app.main import create_app
from app.settings import Settings

SRC = Path(__file__).resolve().parents[2] / "src" / "app"
# call name -> position of the code argument; covers helpers that pass a code through
CODE_ARG = {"AppError": 1, "error_response": 2, "ImportRejected": 0, "_insert": 2}


def raised_codes() -> set[str]:
    found: set[str] = set()
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                f = node.func
                name = f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")
                i = CODE_ARG.get(name)
                if i is not None and len(node.args) > i:
                    arg = node.args[i]
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        found.add(arg.value)
            # mapping tables whose keys become codes (b2b GUARD_CODES)
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id.endswith("_CODES") for t in node.targets
            ):
                if isinstance(node.value, ast.Dict):
                    found |= {k.value for k in node.value.keys if isinstance(k, ast.Constant)}
    return found


def test_every_raised_code_is_registered():
    missing = raised_codes() - ERROR_CODES
    assert not missing, f"add to app.errors.ERROR_CODES: {sorted(missing)}"


def test_validation_errors_are_400():
    """errors.md status mapping: 400 validation, 422 domain rule. VALIDATION_ERROR is never 422."""
    wrong = []
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            name = f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")
            i = CODE_ARG.get(name)
            if name in {"AppError", "error_response"} and len(node.args) > i:
                code, status = node.args[i], node.args[i - 1]
                if getattr(code, "value", None) == "VALIDATION_ERROR" and (
                    getattr(status, "value", None) != 400
                ):
                    wrong.append(f"{path.name}:{node.lineno}")
    assert not wrong, wrong


def test_codes_are_upper_snake():
    assert all(c.replace("_", "").isalnum() and c == c.upper() for c in ERROR_CODES)


def test_openapi_lists_the_codes_as_an_enum():
    schema = create_app(
        Settings(_env_file=None, env="test", database_url=None, redis_url=None)
    ).openapi()
    code = schema["components"]["schemas"]["ErrorDetail"]["properties"]["code"]
    assert set(code["enum"]) == ERROR_CODES
