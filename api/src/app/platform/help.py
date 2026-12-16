"""Help catalogue of in-scope calculations (SCR-116, F-L06, REQ-155)."""

import json
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends

from app.errors import AppError
from app.platform.http.deps import current_user

router = APIRouter(tags=["help"])
REGISTER = Path(__file__).resolve().parents[4] / "engineering" / "scope_register.json"


def _neutral(text: str) -> str:
    """No vendor name in the UI (visual parity rule): the register's compat wording, neutralised."""
    return text.replace("Sellerboard-compatible", "Compat-mode").replace(
        "Sellerboard", "the reference tool"
    )


@lru_cache(maxsize=1)
def _catalogue() -> dict:
    # ponytail: reads the repo's register at runtime; deployments must ship
    # engineering/scope_register.json next to api/ or bake this list at build time.
    register = json.loads(REGISTER.read_text(encoding="utf-8"))
    items = [
        {
            "id": c["id"],
            "name": _neutral(c["name"]),
            "formula": _neutral(c["formula"]),
            "golden_vectors": c.get("golden_vectors", []),
        }
        for c in register["calculations"]
        if c.get("scope") == "IN"  # OMITTED v0.3 calcs never appear.
    ]
    items.sort(key=lambda c: int(c["id"].split("-")[1]))
    return {"register_version": str(register["version"]), "items": items}


def calculation(calc_id: str) -> dict | None:
    """One in-scope calculation (id, name, formula, golden vectors) or None."""
    return next((c for c in _catalogue()["items"] if c["id"] == calc_id), None)


@router.get("/help/calculations")
async def help_calculations(user=Depends(current_user)):
    try:
        return _catalogue()
    except FileNotFoundError as exc:
        raise AppError(
            503, "HELP_CATALOGUE_UNAVAILABLE", "The calculation catalogue is not available."
        ) from exc
