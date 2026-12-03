"""One real call per live provider, printing a short summary of each result.

Needs ``SIE_API_KEY`` (and ``SARVAM_API_KEY`` for the Sarvam steps) in ``.env``. Keys are read
only through ``thokdesk.config`` and never printed. Each step is one tiny request, so a full run
costs a fraction of a cent on SIE and well under ₹1 on Sarvam.

    .venv/Scripts/python.exe scripts/smoke_live.py                 # every configured step
    .venv/Scripts/python.exe scripts/smoke_live.py --only guard embedder

Exit status: 0 all passed, 1 a step failed, 2 no SIE key.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from typing import Any

from thokdesk.config import get_settings
from thokdesk.providers import PROBES, build_providers


def summarize(result: Any) -> str:
    """A one-line, length-capped description of a provider result."""
    if isinstance(result, bytes):
        return f"{len(result)} bytes, starts {result[:4]!r}"
    if isinstance(result, list) and result and isinstance(result[0], list):
        return f"{len(result)} vector(s) of dim {len(result[0])}"
    for field in ("text", "markdown", "label"):
        if hasattr(result, field):
            extra = f" allowed={result.allowed}" if hasattr(result, "allowed") else ""
            return f"{field}={getattr(result, field)!r:.120}{extra}"
    return f"{result!r:.120}"


def main(argv: list[str] | None = None) -> int:
    """Run the selected probes against the live providers."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", nargs="*", choices=list(PROBES), help="steps to run")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    settings = get_settings()
    if not settings.sie_api_key:
        print("SIE_API_KEY is not set; nothing to smoke-test.")
        return 2
    live = settings.model_copy(update={"thokdesk_provider_mode": "live"})
    providers = build_providers(live)
    failures = 0
    for step, probe in PROBES.items():
        provider = getattr(providers, step)
        if (args.only and step not in args.only) or provider is None:
            continue
        started = time.perf_counter()
        try:
            result = probe(provider)
        except Exception as exc:
            failures += 1
            print(f"FAIL {step:<15} {provider.name}: {type(exc).__name__}: {str(exc)[:200]}")
            continue
        elapsed = (time.perf_counter() - started) * 1000
        print(f"ok   {step:<15} {provider.name} {elapsed:7.0f} ms  {summarize(result)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
