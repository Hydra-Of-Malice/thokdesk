"""The synthetic Delhi distributor world: catalogue, customers, price book, stock, ledger, history.

Public API (see ``docs/module-contracts.md``)::

    generate_world(seed=7) -> World     # deterministic
    write_world(world, seed_dir)        # one pretty-printed JSON file per part
    load_world(seed_dir) -> World
    apply_contact_overrides(world, load_contact_overrides(path))   # real demo phones, git-ignored

Brand names are product labels only. Every price, cost, code, stock figure, shop and phone number
is synthetic.
"""

from thokdesk.data.checks import alias_conflicts, world_problems
from thokdesk.data.contacts import apply_contact_overrides, load_contact_overrides
from thokdesk.data.generate import generate_world
from thokdesk.data.io import load_world, write_world
from thokdesk.data.spec import family_id

__all__ = [
    "alias_conflicts",
    "apply_contact_overrides",
    "family_id",
    "generate_world",
    "load_contact_overrides",
    "load_world",
    "world_problems",
    "write_world",
]
