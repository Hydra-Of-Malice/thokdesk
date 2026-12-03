"""``run``: score labelled cases against one arm of the pipeline.

A task whose module is missing or unfinished (``ImportError`` / ``NotImplementedError``) is
skipped with the reason recorded. Any other exception on a single case is counted in
``EvalReport.errors`` and that case is scored as the fail-closed outcome (no match, a question
instead of an order, a refused price, a blocked message), so crashes never inflate accuracy on
accepted items, and the error count is reported next to the scores.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from thokdesk.domain import MatchStatus, OrderAction, PriceBand, World
from thokdesk.eval.datasets import (
    EvalCase,
    GuardCase,
    MatchingCase,
    NegotiationCase,
    OrderCase,
)
from thokdesk.eval.predictions import (
    GuardPrediction,
    MatchPrediction,
    NegotiationPrediction,
    OrderPrediction,
)
from thokdesk.eval.results import EvalReport
from thokdesk.eval.scoring import score_guard, score_matching, score_negotiation, score_orders
from thokdesk.eval.sets.manifest import world_sha256
from thokdesk.eval.systems import PipelineSystems, Systems

log = logging.getLogger(__name__)

FAIL_CLOSED: dict[str, Any] = {
    "matching": MatchPrediction(status=MatchStatus.NO_MATCH, sku_id=None, confidence=0.0),
    "orders": OrderPrediction(action=OrderAction.ASK),
    "negotiation": NegotiationPrediction(band=PriceBand.REJECT),
    "guard": GuardPrediction(gate_released=False),
}


class TaskUnavailable(Exception):
    """The module a task needs is not importable or not implemented yet."""


def _predict[C, P](task: str, cases: Sequence[C], call: Callable[[C], P]) -> tuple[list[P], int]:
    predictions, errors = [], 0
    for case in cases:
        try:
            predictions.append(call(case))
        except (ImportError, NotImplementedError) as exc:
            raise TaskUnavailable(f"{type(exc).__name__}: {exc}") from exc
        except Exception:  # a per-case failure is scored fail-closed and counted
            log.exception("eval %s case %s failed", task, getattr(case, "case_id", "?"))
            predictions.append(FAIL_CLOSED[task])
            errors += 1
    return predictions, errors


def _of[C](cases: Sequence[EvalCase], kind: type[C]) -> list[C]:
    return [c for c in cases if isinstance(c, kind)]


def run(
    cases: Sequence[EvalCase],
    *,
    arm: str,
    world: World,
    systems: Systems | None = None,
    calibration_cases: Sequence[MatchingCase] = (),
    split: str = "test",
    calibrator_path: str | Path | None = None,
) -> EvalReport:
    """Score ``cases`` (any mix of tasks) against ``arm``.

    ``systems`` defaults to ``PipelineSystems.for_arm(world, arm)``. ``calibrator_path`` installs
    a saved, dev-fitted calibrator (the production artifact) before anything is scored; otherwise
    ``calibration_cases`` (dev matching cases) fit the matcher's calibrator and threshold first,
    with ``matching.fit_calibration``. With neither, the matcher keeps its hand-set prior.
    """
    report = EvalReport(arm=arm, split=split, world_sha256=world_sha256(world))
    if systems is None:
        try:
            systems = PipelineSystems.for_arm(world, arm)
        except (ImportError, NotImplementedError) as exc:
            report.skipped = {"all": f"providers unavailable: {type(exc).__name__}: {exc}"}
            return report
    calibrated_on = 0
    calibrate = getattr(systems, "calibrate", None)
    load_calibration = getattr(systems, "load_calibration", None)
    if calibrator_path is not None and load_calibration is not None:
        calibrated_on = load_calibration(calibrator_path)
    elif calibration_cases and calibrate is not None:
        try:
            calibrated_on = calibrate(list(calibration_cases))
        except (ImportError, NotImplementedError) as exc:
            report.skipped["calibration"] = f"{type(exc).__name__}: {exc}"

    def matching() -> Any:
        todo = _of(cases, MatchingCase)
        preds, report.errors["matching"] = _predict("matching", todo, systems.match)
        return score_matching(
            todo,
            preds,
            calibrated_on=calibrated_on,
            accept_threshold=getattr(systems, "accept_threshold", None),
        )

    def orders() -> Any:
        todo = _of(cases, OrderCase)
        preds, report.errors["orders"] = _predict("orders", todo, systems.decide)
        return score_orders(todo, preds)

    def negotiation() -> Any:
        todo = _of(cases, NegotiationCase)
        preds, report.errors["negotiation"] = _predict("negotiation", todo, systems.evaluate_ask)
        return score_negotiation(todo, preds, world)

    def guard() -> Any:
        todo = _of(cases, GuardCase)
        preds, report.errors["guard"] = _predict("guard", todo, systems.release)
        return score_guard(todo, preds, guard_model_name=getattr(systems, "guard_model_name", None))

    tasks = {
        "matching": (MatchingCase, matching),
        "orders": (OrderCase, orders),
        "negotiation": (NegotiationCase, negotiation),
        "guard": (GuardCase, guard),
    }
    for name, (kind, score) in tasks.items():
        if not _of(cases, kind):
            continue
        started = time.perf_counter()
        try:
            setattr(report, name, score())
        except TaskUnavailable as exc:
            report.skipped[name] = str(exc)
            report.errors.pop(name, None)
        report.seconds[name] = round(time.perf_counter() - started, 3)
    return report
