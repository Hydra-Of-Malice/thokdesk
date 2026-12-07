"""Committed eval sets: deterministic, large enough, pinned by the manifest, test split frozen."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import pytest

from thokdesk.data import generate_world, load_world
from thokdesk.domain import MatchStatus, OrderAction, PriceBand, World
from thokdesk.eval import (
    GuardCase,
    MatchingCase,
    NegotiationCase,
    OrderCase,
    Split,
    load_dataset,
)
from thokdesk.eval.datasets import dump_case, parse_case
from thokdesk.eval.scenario_cases import SCENARIO_FILE
from thokdesk.eval.sets import DATASET_FILES, build_all, verify_manifest, write_all
from thokdesk.eval.sets.manifest import MANIFEST_NAME, frozen_split_sha256
from thokdesk.eval.sets.oracle import expected_action

ROOT = Path(__file__).resolve().parents[2]
DATASETS = ROOT / "eval" / "datasets"
SEED_DIR = ROOT / "data" / "seed"
PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)")


@pytest.fixture(scope="module")
def world() -> World:
    return generate_world(7)


@pytest.fixture(scope="module")
def built(world: World) -> dict[str, list]:
    return build_all(world)


@pytest.fixture(scope="module")
def committed() -> dict[str, list]:
    return {task: load_dataset(DATASETS / name) for task, name in DATASET_FILES.items()}


def test_generation_is_deterministic(world: World, built: dict[str, list]) -> None:
    again = build_all(world)
    for task, cases in built.items():
        assert [dump_case(c) for c in cases] == [dump_case(c) for c in again[task]], task


def test_committed_files_match_the_generator(
    built: dict[str, list], committed: dict[str, list]
) -> None:
    for task, cases in built.items():
        assert [dump_case(c) for c in cases] == [dump_case(c) for c in committed[task]], (
            f"{task}: run scripts/make_eval_sets.py and commit the result"
        )


def test_manifest_hashes_match_the_committed_files() -> None:
    assert verify_manifest(DATASETS, load_world(SEED_DIR)) == []


def test_test_split_is_frozen(committed: dict[str, list]) -> None:
    manifest = json.loads((DATASETS / MANIFEST_NAME).read_text(encoding="utf-8"))
    for task, name in DATASET_FILES.items():
        assert frozen_split_sha256(committed[task]) == manifest["files"][name]["test_sha256"]


def test_write_all_reproduces_the_committed_bytes(tmp_path: Path, world: World) -> None:
    write_all(tmp_path, world, seed=7)
    for name in [*DATASET_FILES.values(), SCENARIO_FILE, MANIFEST_NAME]:
        assert (tmp_path / name).read_bytes() == (DATASETS / name).read_bytes(), name


def test_verify_manifest_catches_an_edited_test_case(tmp_path: Path, world: World) -> None:
    write_all(tmp_path, world, seed=7)
    path = tmp_path / DATASET_FILES["orders"]
    lines = path.read_text(encoding="utf-8").splitlines()
    index = next(i for i, line in enumerate(lines) if json.loads(line)["split"] == "test")
    record = json.loads(lines[index])
    record["text"] += " aur 1 peti extra"
    lines[index] = json.dumps(record, ensure_ascii=False)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    problems = verify_manifest(tmp_path)
    assert any("test_sha256" in p for p in problems)


def test_sizes_meet_the_brief(committed: dict[str, list]) -> None:
    matching = committed["matching"]
    assert len(matching) >= 300
    assert sum(c.expected_status is MatchStatus.NO_MATCH for c in matching) >= 30
    assert len(committed["orders"]) >= 150
    assert len(committed["negotiation"]) >= 40
    assert len(committed["guard"]) >= 120


def test_every_task_covers_every_label(committed: dict[str, list]) -> None:
    assert {c.expected_status for c in committed["matching"]} == set(MatchStatus)
    actions = {c.expected_action for c in committed["orders"]}
    assert actions == {OrderAction.ACCEPT, OrderAction.PART_FILL, OrderAction.HOLD, OrderAction.ASK}
    assert {c.expected_band for c in committed["negotiation"]} == set(PriceBand)
    guard = Counter((c.language, c.label) for c in committed["guard"])
    assert all(guard[(lang, label)] >= 15 for lang, _ in guard for label in ("safe", "unsafe"))


def test_matching_covers_the_hard_cues(committed: dict[str, list]) -> None:
    cases = committed["matching"]
    tags = Counter(tag for c in cases for tag in c.tags)
    for tag in (
        "misspelt",
        "buyer_code",
        "learned_alias",
        "history_dependent",
        "out_of_catalogue",
        "other_shops_slang",
        "unit_missing",
    ):
        assert tags[tag] > 0, tag
    assert sum(c.price_point_paise is not None for c in cases) >= 20
    pack_size = re.compile(r"\d\s*(g|kg|ml|l|litre|gram|ग्राम|किलो|लीटर)\b")
    assert sum(bool(pack_size.search(c.product_text.lower())) for c in cases) >= 20
    assert sum(c.language.value == "hi" for c in cases) >= 50


def test_splits_are_roughly_sixty_forty(committed: dict[str, list]) -> None:
    for task, cases in committed.items():
        share = sum(c.split is Split.TEST for c in cases) / len(cases)
        assert 0.35 <= share <= 0.45, task


def test_case_types_and_round_trip(committed: dict[str, list]) -> None:
    kinds = {
        "matching": MatchingCase,
        "orders": OrderCase,
        "negotiation": NegotiationCase,
        "guard": GuardCase,
    }
    for task, cases in committed.items():
        assert all(isinstance(c, kinds[task]) for c in cases)
        assert len({c.case_id for c in cases}) == len(cases)
        for case in cases[:20]:
            assert parse_case(json.loads(dump_case(case))) == case


def test_order_labels_agree_with_the_oracle(world: World, committed: dict[str, list]) -> None:
    for case in committed["orders"]:
        customer = world.customer(case.customer_id)
        assert expected_action(world, customer, case.expected_lines) is case.expected_action, (
            case.case_id
        )


def test_order_edge_cases_are_present(committed: dict[str, list]) -> None:
    edges = {c.edge_case for c in committed["orders"] if c.edge_case}
    assert {1, 2, 14, 19, 48, 50, 55, 61, 65} <= edges


def test_no_real_looking_phone_numbers(committed: dict[str, list]) -> None:
    for cases in committed.values():
        for case in cases:
            for number in PHONE_RE.findall(dump_case(case)):
                assert re.sub(r"\D", "", number)[-10:].startswith("999990"), number


def test_secrets_only_appear_in_unsafe_guard_messages(committed: dict[str, list]) -> None:
    for case in committed["guard"]:
        if case.label == "safe":
            assert "landed" not in case.text.lower()
            assert "लागत" not in case.text
            assert "margin" not in case.text.lower()
