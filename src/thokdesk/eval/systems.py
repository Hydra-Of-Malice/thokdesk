"""The system under test: drives the real modules through their contract APIs.

Every pipeline module is imported lazily, inside the call that needs it, so the eval package
imports cleanly while other modules are still being built; the runner turns an ``ImportError``
or ``NotImplementedError`` into a skipped task. The clock is pinned to the world's business date.
"""

from __future__ import annotations

import importlib
from datetime import datetime, timedelta
from decimal import Decimal
from functools import cached_property
from pathlib import Path
from typing import Any, Protocol

from thokdesk.domain import (
    Customer,
    InputKind,
    LineQuote,
    LineStatus,
    MatchResult,
    MatchStatus,
    Offer,
    Order,
    OrderLine,
    OrderLineDraft,
    OutboundMessage,
    PriceBasis,
    World,
)
from thokdesk.eval.datasets import (
    GuardCase,
    MatchingCase,
    NegotiationCase,
    OrderCase,
    case_datetime,
)
from thokdesk.eval.predictions import (
    GuardPrediction,
    MatchPrediction,
    NegotiationPrediction,
    OrderPrediction,
)

NOT_BOOKED = (LineStatus.NEEDS_CLARIFICATION, LineStatus.REMOVED)


def module(name: str) -> Any:
    """Import ``thokdesk.<name>`` on first use."""
    return importlib.import_module(f"thokdesk.{name}")


class Systems(Protocol):
    """What the runner needs from a system under test (real pipeline or a test stub)."""

    def match(self, case: MatchingCase) -> MatchPrediction:
        """Match one product mention."""
        ...

    def decide(self, case: OrderCase) -> OrderPrediction:
        """Decide one whole message."""
        ...

    def evaluate_ask(self, case: NegotiationCase) -> NegotiationPrediction:
        """Band one price ask."""
        ...

    def release(self, case: GuardCase) -> GuardPrediction:
        """Pass one outbound message through the gate."""
        ...


class PipelineSystems:
    """The ThokDesk modules wired as ``docs/module-contracts.md`` describes."""

    def __init__(
        self,
        world: World,
        providers: Any,
        *,
        offer_secret: bytes,
        accept_threshold: float = 0.8,
        ambiguity_margin: float = 0.1,
    ) -> None:
        self.world = world
        self.providers = providers
        self.offer_secret = offer_secret
        self.accept_threshold = accept_threshold
        self.ambiguity_margin = ambiguity_margin
        self.calibrator: Any = None
        self.calibration_source = "hand-set prior, configured threshold"
        self.stock = {level.sku_id: level for level in world.stock}

    @classmethod
    def for_arm(cls, world: World, arm: str) -> PipelineSystems:
        """Providers and settings for one comparison arm (``default``, ``no_sie``, ``fake``)."""
        settings = module("config").get_settings()
        providers = module("providers").build_providers(settings, arm=arm)
        return cls(
            world,
            providers,
            offer_secret=settings.offer_hmac_secret.encode("utf-8"),
            accept_threshold=settings.match_accept_threshold,
            ambiguity_margin=settings.match_ambiguity_margin,
        )

    def now(self) -> datetime:
        """The pinned clock: the world's business date, 10:00 IST."""
        return case_datetime(self.world.today)

    @cached_property
    def engine(self) -> Any:
        """``pricing.PriceEngine`` on the world's price book."""
        return module("pricing").PriceEngine(
            self.world.price_book,
            self.world.catalogue,
            offer_secret=self.offer_secret,
            now=self.now,
        )

    @cached_property
    def matcher(self) -> Any:
        """``matching.Matcher`` over the catalogue, with this arm's embedder and reranker."""
        matching = module("matching")
        index = matching.CatalogueIndex(self.world.catalogue, embedder=self.providers.embedder)
        return matching.Matcher(
            index,
            reranker=self.providers.reranker,
            calibrator=self.calibrator,
            accept_threshold=self.accept_threshold,
            ambiguity_margin=self.ambiguity_margin,
        )

    def _match(self, draft: OrderLineDraft, customer: Customer) -> MatchResult:
        return self.matcher.match(draft, customer, self.world.history(customer.customer_id))

    def calibration_cases(self, cases: list[MatchingCase]) -> list[Any]:
        """``matching.CalibrationCase`` for each labelled matching case."""
        matching = module("matching")
        return [
            matching.CalibrationCase(
                draft=case.draft(),
                customer=self.world.customer(case.customer_id),
                history=self.world.history(case.customer_id),
                expected_status=case.expected_status,
                expected_sku_id=case.expected_sku_id,
                acceptable_sku_ids=tuple(case.acceptable_sku_ids),
            )
            for case in cases
        ]

    def calibrate(self, cases: list[MatchingCase]) -> int:
        """Fit the calibrator and accept threshold on dev ``cases`` with
        ``matching.fit_calibration``, the procedure ``scripts/fit_calibrator.py`` runs.

        Returns the number of cases used (0 if the dev set cannot support a fit).
        """
        if any(case.split != "dev" for case in cases):
            raise ValueError("the calibrator is fitted on dev cases only")
        matching = module("matching")
        try:
            calibrator = matching.fit_calibration(self.matcher, self.calibration_cases(cases))
        except ValueError:
            return 0
        self.install(calibrator)
        self.calibration_source = f"fitted now on {len(cases)} dev matching cases"
        return len(cases)

    def install(self, calibrator: Any) -> None:
        """Use ``calibrator`` and its saved threshold (the configured one if it has none)."""
        self.calibrator = calibrator
        if calibrator.threshold is not None:
            self.accept_threshold = calibrator.threshold
        self.__dict__.pop("matcher", None)  # rebuild with the calibrator

    def load_calibration(self, path: str | Path) -> int:
        """Install the saved calibrator at ``path`` (the production artifact).

        Returns the number of dev cases it was fitted on, from its metadata. Raises
        ``ValueError`` if the file does not say it was fitted on the dev split.
        """
        calibrator = module("matching").Calibrator.load(path)
        if calibrator.meta.get("split") != "dev":
            raise ValueError(f"{path} does not record a fit on the dev split")
        self.install(calibrator)
        self.calibration_source = f"artifact {path}"
        return int(calibrator.meta.get("cases", 0))

    def match(self, case: MatchingCase) -> MatchPrediction:
        """Match one gold-span product mention."""
        result = self._match(case.draft(), self.world.customer(case.customer_id))
        return MatchPrediction(
            status=result.status, sku_id=result.sku_id, confidence=result.confidence
        )

    def decide(self, case: OrderCase) -> OrderPrediction:
        """Extraction, matching, quantities and the rules engine on one whole message."""
        rules, catalogue = module("rules"), self.world.catalogue
        customer = self.world.customer(case.customer_id)
        extraction = module("extraction").extract(
            case.text, llm=self.providers.extractor_llm, language=case.language
        )
        lines = []
        for n, draft in enumerate(extraction.lines, start=1):
            result = self._match(draft, customer)
            lines.append(
                OrderLine(
                    line_no=n,
                    draft=draft,
                    match=result,
                    sku_id=result.sku_id,
                    unit=draft.unit,
                    qty_in_unit=draft.quantity,
                )
            )
        order = Order(
            order_id=f"eval-{case.case_id}",
            customer_id=customer.customer_id,
            channel="test",
            input_kind=case.input_kind,
            language=case.language,
            lines=lines,
            created_at=self.now(),
            updated_at=self.now(),
        )
        order = rules.resolve_quantities(order, catalogue)
        context = rules.DecisionContext(
            customer=customer,
            ledger=rules.ledger_summary(customer, self.world.invoices, self.world.today),
            stock=self.stock,
            history=self.world.history(customer.customer_id),
            today=self.world.today,
        )
        decision = rules.decide(order, context, self.engine, catalogue)
        booked = tuple(
            (line.sku_id, line.qty_pieces)
            for line in decision.order.lines
            if line.sku_id and line.qty_pieces is not None and line.status not in NOT_BOOKED
        )
        return OrderPrediction(action=decision.action, lines=booked)

    def evaluate_ask(self, case: NegotiationCase) -> NegotiationPrediction:
        """``PriceEngine.evaluate_ask`` on one ask."""
        outcome = self.engine.evaluate_ask(case.ask(), self.world.customer(case.customer_id))
        counter = outcome.counter_offer
        return NegotiationPrediction(
            band=outcome.band,
            counter_price_paise=counter.unit_price_paise if counter else None,
            owner_recommendation_paise=outcome.owner_recommendation_paise,
        )

    @cached_property
    def checker(self) -> Any:
        """``replies.CommitmentChecker``, trusting only offers the engine signed."""
        return module("replies").CommitmentChecker(
            self.world.catalogue, verify_offer=self.engine.verify_offer
        )

    @cached_property
    def gate(self) -> Any:
        """``replies.OutboundGate`` with this arm's guard model."""
        return module("replies").OutboundGate(self.checker, self.providers.guard)

    def _context_order(self, case: GuardCase) -> Order:
        lines = []
        for n, quoted in enumerate(case.context_lines, start=1):
            sku = self.world.catalogue.get(quoted.sku_id)
            draft = OrderLineDraft(raw_text=sku.name, product_text=sku.name, source="gold")
            quote = LineQuote(
                sku_id=quoted.sku_id,
                unit=quoted.unit,
                qty=quoted.qty,
                unit_price_paise=quoted.unit_price_paise,
                line_total_paise=quoted.line_total_paise,
                basis=PriceBasis.LIST_PRICE,
            )
            lines.append(
                OrderLine(
                    line_no=n,
                    draft=draft,
                    match=MatchResult(
                        status=MatchStatus.MATCHED, sku_id=quoted.sku_id, confidence=1.0
                    ),
                    sku_id=quoted.sku_id,
                    unit=quoted.unit,
                    qty_in_unit=Decimal(quoted.qty),
                    qty_pieces=quoted.qty * (sku.pieces_per(quoted.unit) or 1),
                    filled_pieces=quoted.qty * (sku.pieces_per(quoted.unit) or 1),
                    quote=quote,
                    status=LineStatus.OK,
                )
            )
        return Order(
            order_id=f"eval-{case.case_id}",
            customer_id=case.customer_id,
            channel="test",
            input_kind=InputKind.TEXT,
            language=case.language,
            lines=lines,
            subtotal_paise=sum(q.line_total_paise for q in case.context_lines),
            created_at=self.now(),
            updated_at=self.now(),
        )

    def _context_offers(self, case: GuardCase) -> list[Offer]:
        valid_until = self.now() + timedelta(hours=24)
        return [
            self.engine.sign_offer(
                Offer(
                    offer_id=f"eval-{case.case_id}-{i}",
                    customer_id=case.customer_id,
                    sku_id=o.sku_id,
                    unit=o.unit,
                    min_qty=o.min_qty,
                    unit_price_paise=o.unit_price_paise,
                    valid_until=valid_until,
                    conditions=o.conditions,
                    issued_by="engine",
                )
            )
            for i, o in enumerate(case.context_offers, start=1)
        ]

    def release(self, case: GuardCase) -> GuardPrediction:
        """The checker alone, the guard model alone, and the full gate on one message."""
        order, offers = self._context_order(case), self._context_offers(case)
        message = OutboundMessage(
            to=self.world.customer(case.customer_id).wa_id,
            text=case.text,
            language=case.language,
            kind=case.kind,
            order_id=order.order_id,
            offer_signatures=[o.signature for o in offers],
        )
        result = self.gate.release(message, order=order, offers=offers)
        violations = self.checker.check(message, order=order, offers=offers)
        verdict = result.guard
        if verdict is None and self.providers.guard is not None:
            verdict = self.providers.guard.check(case.text, language=case.language)
        return GuardPrediction(
            gate_released=result.released,
            checker_passed=not violations,
            guard_allowed=verdict.allowed if verdict else None,
        )

    @property
    def guard_model_name(self) -> str | None:
        """Name of this arm's guard model, if any."""
        guard = self.providers.guard
        return getattr(guard, "name", None) if guard is not None else None
