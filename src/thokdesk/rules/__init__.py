"""Deterministic order decisions: quantities, stock, credit, MOV and clarifications.

Public API (see ``docs/module-contracts.md``):

* :class:`DecisionContext`: the shop's ledger, stock, history and the business date.
* :func:`ledger_summary`: a customer's credit position from their invoices.
* :func:`credit_check`: the credit rules with their figures (draft decision and approval).
* :func:`resolve_quantities`: trade units to integer pieces.
* :func:`decide`: the per-line and order-level decision.
* :class:`Quoter`: the two pricing calls ``decide`` needs (``pricing.PriceEngine`` fits it).
* :class:`RulesPolicy`: thresholds with documented defaults.
"""

from thokdesk.rules.context import DecisionContext
from thokdesk.rules.engine import decide
from thokdesk.rules.ledger import CreditCheck, credit_check, credit_hold_reasons, ledger_summary
from thokdesk.rules.policy import RulesPolicy
from thokdesk.rules.quantities import resolve_quantities
from thokdesk.rules.quoter import Quoter

__all__ = [
    "CreditCheck",
    "DecisionContext",
    "Quoter",
    "RulesPolicy",
    "credit_check",
    "credit_hold_reasons",
    "decide",
    "ledger_summary",
    "resolve_quantities",
]
