"""Labelled eval sets and the scorer behind the README proof numbers.

``load_dataset`` reads a JSONL set; ``run`` scores cases against one pipeline arm and returns an
``EvalReport``; ``render_markdown`` turns it into the proof table. See ``eval/README.md``.
"""

from thokdesk.eval.datasets import (
    EvalCase,
    GuardCase,
    MatchingCase,
    NegotiationCase,
    OrderCase,
    Split,
    load_dataset,
    select,
)
from thokdesk.eval.report import render_comparison, render_markdown, write_report
from thokdesk.eval.results import EvalReport
from thokdesk.eval.runner import run

__all__ = [
    "EvalCase",
    "EvalReport",
    "GuardCase",
    "MatchingCase",
    "NegotiationCase",
    "OrderCase",
    "Split",
    "load_dataset",
    "render_comparison",
    "render_markdown",
    "run",
    "select",
    "write_report",
]
