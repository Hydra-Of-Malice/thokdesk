"""Measure the small-model intent router against SIE Serverless (live; costs SIE credits).

    uv run python scripts/measure_router.py            # needs SIE_API_KEY in .env

For every message in ``eval/datasets/orders.jsonl`` (178 orders), the ``raw_text`` of
``negotiation.jsonl`` (71 price asks) and ``router.jsonl`` (31 hand-written confirmations,
greetings, payment claims and look-alikes that do carry an order), it runs the deterministic
rules and the GLiClass classifier on SIE, and records whether the router would skip the 27B
extraction call. For every message the router skips, it also makes the 27B call it saved, to
measure the credits and seconds a skip is worth.

Writes ``eval/runs/intent-router.json`` and ``eval/runs/intent-router.md``. A skip on a message
that carries order lines is a failure and is listed by case id.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from statistics import median
from typing import Any

from thokdesk.config import Settings
from thokdesk.domain.enums import Language
from thokdesk.extraction.injection import detect_injection
from thokdesk.extraction.prompts import (
    MAX_TOKENS,
    RESPONSE_SCHEMA,
    SYSTEM_PROMPT,
    build_user_prompt,
)
from thokdesk.extraction.router import route
from thokdesk.parsing import rule_extract
from thokdesk.providers import credits
from thokdesk.providers.sie import SieClient, SieStructuredLLM, SieTextClassifier

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "eval" / "datasets"
OUT = ROOT / "eval" / "runs"


def _cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in (DATA / "orders.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        cases.append(
            {"case_id": row["case_id"], "set": "orders", "text": row["text"], "skip_ok": False}
        )
    for line in (DATA / "negotiation.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        cases.append(
            {
                "case_id": row["case_id"],
                "set": "negotiation",
                "text": row["raw_text"],
                "skip_ok": False,
            }
        )
    for line in (DATA / "router.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        cases.append({**row, "set": "router"})
    return cases


def _timed(fn: Any) -> tuple[Any, float, float]:
    started = time.perf_counter()
    with credits.tally() as charged:
        result = fn()
    return result, (time.perf_counter() - started) * 1000, sum(charged)


def main() -> int:
    settings = Settings()
    if not settings.sie_api_key:
        print("SIE_API_KEY is not set", file=sys.stderr)
        return 2
    client = SieClient(api_key=settings.sie_api_key, base_url=settings.sie_base_url or None)
    classifier = SieTextClassifier(client, settings.sie_model_intent)
    llm = SieStructuredLLM(client, settings.sie_model_extractor)
    threshold = settings.intent_router_threshold

    rows: list[dict[str, Any]] = []
    for case in _cases():
        text = case["text"]
        base = rule_extract(text)
        decision, ms, charged = _timed(
            lambda base=base, text=text: route(
                base,
                text,
                classifier=classifier,
                threshold=threshold,
                suspected=bool(detect_injection(text)),
            )
        )
        row = {
            **case,
            "rule_intent": base.intent.value,
            "skip": decision.skip_llm,
            "classifier_intent": decision.classifier_intent.value
            if decision.classifier_intent
            else None,
            "classifier_score": decision.classifier_score,
            "router_ms": round(ms, 1),
            "router_credits": charged,
        }
        if decision.skip_llm:
            _, llm_ms, llm_credits = _timed(
                lambda text=text: llm.generate_json(
                    system=SYSTEM_PROMPT,
                    prompt=build_user_prompt(text, Language.HINGLISH),
                    schema=RESPONSE_SCHEMA,
                    max_tokens=MAX_TOKENS,
                )
            )
            row["saved_ms"] = round(llm_ms, 1)
            row["saved_credits"] = llm_credits
        rows.append(row)
        print(f"{row['case_id']:<18} skip={row['skip']!s:<5} {text[:50]!r}", file=sys.stderr)

    summary = _summary(rows, settings, threshold)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "intent-router.json").write_text(
        json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (OUT / "intent-router.md").write_text(_markdown(summary, rows), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 1 if summary["wrong_skips"] else 0


def _summary(rows: list[dict[str, Any]], settings: Settings, threshold: float) -> dict[str, Any]:
    must_keep = [r for r in rows if not r["skip_ok"]]
    may_skip = [r for r in rows if r["skip_ok"]]
    skipped = [r for r in rows if r["skip"]]
    classified = [r for r in rows if r["router_credits"]]
    return {
        "classifier": settings.sie_model_intent,
        "extractor": settings.sie_model_extractor,
        "threshold": threshold,
        "messages": len(rows),
        "must_keep_llm": len(must_keep),
        "wrong_skips": [r["case_id"] for r in must_keep if r["skip"]],
        "may_skip": len(may_skip),
        "skipped_of_may_skip": sum(1 for r in may_skip if r["skip"]),
        "classifier_calls": len(classified),
        "classifier_credits_median": median(r["router_credits"] for r in classified)
        if classified
        else None,
        "classifier_ms_median": round(median(r["router_ms"] for r in classified), 1)
        if classified
        else None,
        "saved_credits_median": median(r["saved_credits"] for r in skipped) if skipped else None,
        "saved_seconds_median": round(median(r["saved_ms"] for r in skipped) / 1000, 2)
        if skipped
        else None,
    }


def _markdown(summary: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    s = summary
    lines = [
        "# Small-model intent router (live SIE run)",
        "",
        f"Classifier `{s['classifier']}`, extractor `{s['extractor']}`, threshold "
        f"{s['threshold']}. Generated by `scripts/measure_router.py`; credits are the figures "
        "SIE returned in each response.",
        "",
        "The labels and the threshold were chosen on this same set; there is no held-out "
        "split for the router. Its safety does not rest on the classifier alone: a message is "
        "skipped only when the deterministic rules also read a confirmation, greeting or "
        "payment claim with no order lines and no instruction-like text, so every order and "
        "price ask above reached the 27B model.",
        "",
        "| Measure | Result |",
        "| --- | --- |",
        f"| Messages that carry an order or a price ask | {s['must_keep_llm']} |",
        f"| ... sent past the 27B model by mistake | {len(s['wrong_skips'])} |",
        f"| Confirmations, greetings and payment claims | {s['may_skip']} |",
        f"| ... answered without the 27B model | {s['skipped_of_may_skip']} |",
        f"| Classifier calls made | {s['classifier_calls']} |",
        f"| Classifier credits per call (median) | {s['classifier_credits_median']} |",
        f"| Classifier latency (median ms) | {s['classifier_ms_median']} |",
        f"| 27B credits saved per skip (median) | {s['saved_credits_median']} |",
        f"| 27B seconds saved per skip (median) | {s['saved_seconds_median']} |",
        "",
        "## Messages the router may skip",
        "",
        "| Case | Message | Rules | Classifier | Skipped |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        if r["set"] != "router":
            continue
        score = "" if r["classifier_score"] is None else f" {r['classifier_score']:.2f}"
        lines.append(
            f"| {r['case_id']} | {r['text']} | {r['rule_intent']} | "
            f"{r['classifier_intent'] or '-'}{score} | {'yes' if r['skip'] else 'no'} |"
        )
    if s["wrong_skips"]:
        lines += ["", "## Wrong skips", "", *[f"- {case}" for case in s["wrong_skips"]]]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
