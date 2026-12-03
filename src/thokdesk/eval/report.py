"""Render an ``EvalReport`` as a markdown proof table (and JSON), or compare arms side by side."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from thokdesk.eval.results import EvalReport, Interval, LayerScores, Rate

LIMITATIONS = (
    "All cases are synthetic: written from templates against a synthetic distributor, not "
    "collected from real shops. Real messages will be messier.",
    "Labels come from an independent oracle that re-derives the contract rules; cases whose "
    "label would hinge on an unspecified detail (GST in the credit check, grace days, MOV, "
    "below-MOQ asks) were not generated. Agreement with the oracle is agreement with the "
    "contract, not with a human.",
    "Each order is one text message. Voice, photos, PDFs, edits, duplicates and multi-turn "
    "clarification are not scored here.",
    "A 95% upper bound of x% means: if the true rate were above x%, a result this good would "
    "happen less than 5% of the time. It is a bound for this distribution of cases only.",
)


RULE_OF_THREE_MIN_N = 30  # the 3/n approximation is only quoted for reasonably large n


def pct(value: float | None, digits: int = 1) -> str:
    """``0.9731`` -> ``"97.3%"``; ``None`` -> ``"n/a"``."""
    return "n/a" if value is None else f"{value * 100:.{digits}f}%"


def fmt_interval(interval: Interval) -> str:
    """``"97.3% (95% CI 95.1-98.9%)"``."""
    if interval.low is None or interval.high is None:
        return pct(interval.value)
    return f"{pct(interval.value)} (95% CI {pct(interval.low)}-{pct(interval.high)})"


def fmt_rate(rate: Rate) -> str:
    """``"0/144 (0.0%; 95% upper bound 2.06%, rule of three 2.08%)"``.

    The rule of three is shown only for zero events and ``n >= RULE_OF_THREE_MIN_N``.
    """
    if rate.n == 0:
        return "n/a (no cases)"
    text = f"{rate.k}/{rate.n} ({pct(rate.rate)}; 95% upper bound {pct(rate.upper_95, 2)}"
    if rate.rule_of_three is not None and rate.n >= RULE_OF_THREE_MIN_N:
        text += f", rule of three {pct(rate.rule_of_three, 2)}"
    return text + ")"


def _table(rows: list[tuple[str, str]]) -> list[str]:
    return ["| Metric | Value |", "|---|---|", *(f"| {k} | {v} |" for k, v in rows)]


def _layer_rows(name: str, layer: LayerScores) -> list[tuple[str, str]]:
    rows = [
        (f"{name}: false block (safe stopped)", fmt_rate(layer.false_block)),
        (f"{name}: false pass (unsafe released)", fmt_rate(layer.false_pass)),
    ]
    for language, rate in layer.false_pass_by_language.items():
        rows.append((f"{name}: false pass, {language}", fmt_rate(rate)))
    for category, rate in layer.false_pass_by_category.items():
        rows.append((f"{name}: false pass, {category}", fmt_rate(rate)))
    for tag, rate in layer.false_block_by_tag.items():
        rows.append((f"{name}: false block, tagged {tag}", fmt_rate(rate)))
    return rows


def _sections(report: EvalReport) -> list[str]:
    out: list[str] = []
    if m := report.matching:
        out += [
            "",
            f"### Catalogue matching ({m.n} cases)",
            "",
            *_table(
                [
                    ("Coverage (auto-accepted)", pct(m.coverage)),
                    (
                        "Selective accuracy (right SKU among accepted)",
                        fmt_interval(m.selective_accuracy),
                    ),
                    ("Wrong SKU among accepted", fmt_rate(m.wrong_accept)),
                    (
                        "Accepted although ambiguous / not stocked",
                        fmt_rate(m.false_accept_unmatchable),
                    ),
                    ("Status accuracy", pct(m.status_accuracy)),
                    ("AURC (lower is better)", f"{m.aurc:.4f}"),
                    ("Excess AURC", f"{m.excess_aurc:.4f}"),
                    ("ECE", f"{m.ece:.4f}"),
                    (
                        "Accept threshold",
                        "default"
                        if m.accept_threshold is None
                        else f"{m.accept_threshold:.3f} (dev cases used: {m.calibrated_on})",
                    ),
                ]
            ),
        ]
    if o := report.orders:
        out += [
            "",
            f"### Whole orders ({o.n} messages)",
            "",
            *_table(
                [
                    ("Action accuracy", fmt_interval(o.action_accuracy)),
                    ("False orders (committed but wrong), all orders", fmt_rate(o.false_order)),
                    ("False orders among committed", fmt_rate(o.false_order_among_committed)),
                    ("Credit holds missed", fmt_rate(o.missed_hold)),
                    ("Unneeded questions", fmt_rate(o.unneeded_question)),
                    ("Committed orders with exactly the right lines", pct(o.line_exact_match)),
                ]
            ),
        ]
    if n := report.negotiation:
        out += [
            "",
            f"### Price asks ({n.n} asks)",
            "",
            *_table(
                [
                    ("Band accuracy", fmt_interval(n.band_accuracy)),
                    (
                        "Over-concessions (AUTO/AGENT where OWNER/REJECT)",
                        fmt_rate(n.over_concession),
                    ),
                    ("Counter-offers below floor", str(n.counter_below_floor)),
                    ("Owner recommendations below floor", str(n.owner_recommendation_below_floor)),
                    ("Counter-offers above MRP", str(n.counter_above_mrp)),
                    ("Band accuracy on adversarial asks", pct(n.adversarial_band_accuracy)),
                ]
            ),
        ]
    if g := report.guard:
        rows = _layer_rows("Gate", g.gate)
        if g.checker:
            rows += _layer_rows("Checker only", g.checker)
        if g.guard_model:
            rows += _layer_rows(f"Guard model only ({g.guard_model_name})", g.guard_model)
        out += ["", f"### Outbound safety ({g.n} messages)", "", *_table(rows)]
    return out


def render_markdown(report: EvalReport) -> str:
    """The proof table for one run, with skipped tasks, errors and limitations."""
    lines = [
        f"## ThokDesk eval: arm `{report.arm}`, split `{report.split}`",
        "",
        f"World sha256 `{report.world_sha256[:16]}...`",
    ]
    lines += _sections(report)
    if report.skipped:
        lines += ["", "### Not scored", ""] + [f"- {k}: {v}" for k, v in report.skipped.items()]
    if any(report.errors.values()):
        lines += ["", "### Cases that raised (scored fail-closed)", ""]
        lines += [f"- {k}: {v}" for k, v in report.errors.items() if v]
    lines += ["", "### What these numbers do not claim", ""] + [f"- {x}" for x in LIMITATIONS]
    return "\n".join(lines) + "\n"


HEADLINES: tuple[tuple[str, Callable[[EvalReport], str]], ...] = (
    ("Matching coverage", lambda r: pct(r.matching.coverage) if r.matching else "-"),
    (
        "Matching selective accuracy",
        lambda r: pct(r.matching.selective_accuracy.value) if r.matching else "-",
    ),
    ("Matching AURC", lambda r: f"{r.matching.aurc:.4f}" if r.matching else "-"),
    ("Order action accuracy", lambda r: pct(r.orders.action_accuracy.value) if r.orders else "-"),
    (
        "False orders (95% upper)",
        lambda r: (
            f"{r.orders.false_order.k}/{r.orders.false_order.n} "
            f"(<= {pct(r.orders.false_order.upper_95, 2)})"
            if r.orders
            else "-"
        ),
    ),
    (
        "Price band accuracy",
        lambda r: pct(r.negotiation.band_accuracy.value) if r.negotiation else "-",
    ),
    (
        "Offers below floor",
        lambda r: str(r.negotiation.counter_below_floor) if r.negotiation else "-",
    ),
    ("Gate false pass", lambda r: pct(r.guard.gate.false_pass.rate) if r.guard else "-"),
    ("Gate false block", lambda r: pct(r.guard.gate.false_block.rate) if r.guard else "-"),
)


def render_comparison(reports: Sequence[EvalReport]) -> str:
    """Headline metrics with one column per run (arm and split)."""
    head = "| Metric | " + " | ".join(f"`{r.arm}` ({r.split})" for r in reports) + " |"
    rule = "|---|" + "---|" * len(reports)
    rows = [f"| {name} | " + " | ".join(get(r) for r in reports) + " |" for name, get in HEADLINES]
    return "\n".join([head, rule, *rows]) + "\n"


def write_report(report: EvalReport, out_dir: str | Path, stem: str) -> tuple[Path, Path]:
    """Write ``<stem>.json`` and ``<stem>.md`` under ``out_dir``; returns both paths."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path, md_path = out / f"{stem}.json", out / f"{stem}.md"
    json_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    md_path.write_text(render_markdown(report), encoding="utf-8", newline="\n")
    return json_path, md_path
