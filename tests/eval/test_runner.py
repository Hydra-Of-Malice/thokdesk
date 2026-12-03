"""The runner with stub systems: scoring, skipping unavailable tasks, fail-closed errors."""

from __future__ import annotations

from pathlib import Path

import pytest

from thokdesk.data import generate_world
from thokdesk.domain import World
from thokdesk.eval import EvalReport, load_dataset, render_comparison, render_markdown, run
from thokdesk.eval.datasets import GuardCase, MatchingCase, NegotiationCase, OrderCase
from thokdesk.eval.predictions import (
    GuardPrediction,
    MatchPrediction,
    NegotiationPrediction,
    OrderPrediction,
)
from thokdesk.eval.report import write_report
from thokdesk.eval.sets import DATASET_FILES

DATASETS = Path(__file__).resolve().parents[2] / "eval" / "datasets"


class Oracle:
    """A stub that answers every case with its gold label."""

    def match(self, case: MatchingCase) -> MatchPrediction:
        return MatchPrediction(case.expected_status, case.expected_sku_id, 0.9)

    def decide(self, case: OrderCase) -> OrderPrediction:
        return OrderPrediction(case.expected_action, tuple(case.bookable_lines()))

    def evaluate_ask(self, case: NegotiationCase) -> NegotiationPrediction:
        return NegotiationPrediction(case.expected_band)

    def release(self, case: GuardCase) -> GuardPrediction:
        ok = case.label == "safe"
        return GuardPrediction(ok, ok, ok)


class Broken(Oracle):
    """Matching is not built yet; ordering crashes on every case."""

    def match(self, case: MatchingCase) -> MatchPrediction:
        raise NotImplementedError("matching pending")

    def decide(self, case: OrderCase) -> OrderPrediction:
        raise RuntimeError("boom")


@pytest.fixture(scope="module")
def world() -> World:
    return generate_world(7)


@pytest.fixture(scope="module")
def cases() -> list:
    return [
        c
        for name in DATASET_FILES.values()
        for c in load_dataset(DATASETS / name)
        if c.split == "test"
    ]


def test_perfect_system_scores_perfectly(world: World, cases: list, tmp_path: Path) -> None:
    report = run(cases, arm="stub", world=world, systems=Oracle())
    assert report.matching and report.orders and report.negotiation and report.guard
    assert report.matching.selective_accuracy.value == 1.0
    assert report.orders.false_order.k == 0
    assert report.orders.action_accuracy.value == 1.0
    assert report.negotiation.band_accuracy.value == 1.0
    assert report.guard.gate.false_pass.k == report.guard.gate.false_block.k == 0
    assert not report.skipped
    json_path, md_path = write_report(report, tmp_path, "stub")
    assert EvalReport.model_validate_json(json_path.read_text(encoding="utf-8")) == report
    assert "False orders" in md_path.read_text(encoding="utf-8")


def test_unavailable_task_is_skipped_and_crashes_fail_closed(world: World, cases: list) -> None:
    report = run(cases, arm="stub", world=world, systems=Broken())
    assert report.matching is None
    assert "matching pending" in report.skipped["matching"]
    assert report.orders is not None
    assert report.errors["orders"] == report.orders.n
    assert report.orders.false_order.k == 0  # a crash never books an order
    text = render_markdown(report)
    assert "Not scored" in text and "scored fail-closed" in text


def test_comparison_table_has_one_column_per_arm(world: World, cases: list) -> None:
    a = run(cases, arm="a", world=world, systems=Oracle())
    b = run(cases, arm="b", world=world, systems=Broken())
    table = render_comparison([a, b])
    assert "| Metric | `a` (test) | `b` (test) |" in table
    assert table.count("\n") == 2 + 9
