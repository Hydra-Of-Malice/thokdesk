"""Read and write a ``World`` as pretty-printed JSON files, one file per part, under ``data/seed``.

Secret cost data goes to its own file (``costs.json``) so it is easy to keep away from anything
that talks to a language model.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from thokdesk.domain import World

COSTS_NOTE = "SECRET: landed costs and minimum margins. Never send to an LLM or a customer."
WORLD_FILES = (
    "world.json",
    "catalogue.json",
    "customers.json",
    "price_book.json",
    "costs.json",
    "stock.json",
    "invoices.json",
    "histories.json",
)


def _dump(path: Path, payload: Any) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def world_parts(world: World) -> dict[str, Any]:
    """Split a world into the JSON payload of each seed file (keyed by file name)."""
    data = world.model_dump(mode="json")
    price_book = data["price_book"]
    costs = price_book.pop("costs")
    return {
        "world.json": {"distributor_name": data["distributor_name"], "today": data["today"]},
        "catalogue.json": data["catalogue"],
        "customers.json": data["customers"],
        "price_book.json": price_book,
        "costs.json": {"_note": COSTS_NOTE, "costs": costs},
        "stock.json": data["stock"],
        "invoices.json": data["invoices"],
        "histories.json": data["histories"],
    }


def write_world(world: World, seed_dir: str | Path) -> None:
    """Write ``world`` to ``seed_dir`` (created if missing), one pretty-printed file per part."""
    target = Path(seed_dir)
    target.mkdir(parents=True, exist_ok=True)
    for name, payload in world_parts(world).items():
        _dump(target / name, payload)


def load_world(seed_dir: str | Path) -> World:
    """Load and validate a ``World`` written by ``write_world``."""
    source = Path(seed_dir)
    parts = {name: _load(source / name) for name in WORLD_FILES}
    price_book = dict(parts["price_book.json"])
    price_book["costs"] = parts["costs.json"]["costs"]
    return World.model_validate(
        {
            **parts["world.json"],
            "catalogue": parts["catalogue.json"],
            "customers": parts["customers.json"],
            "price_book": price_book,
            "stock": parts["stock.json"],
            "invoices": parts["invoices.json"],
            "histories": parts["histories.json"],
        }
    )
