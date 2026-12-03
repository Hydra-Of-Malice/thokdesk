"""Warm every configured model with one tiny call and print the latency of each step.

SIE Serverless scales models from zero, so the first call to a cold model can take minutes.
Run this before a demo or an evaluation run:

    .venv/Scripts/python.exe scripts/warm_up.py            # the providers of the current mode
    .venv/Scripts/python.exe scripts/warm_up.py --arm no_sie

Exit status: 0 if every step answered, 1 if any step failed.
"""

from __future__ import annotations

import argparse
import logging
import math
import sys

from thokdesk.config import get_settings
from thokdesk.providers import ARMS, build_providers, warm_up


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, warm the providers, print one line per step."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--arm", choices=ARMS, default="default")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    settings = get_settings()
    if settings.thokdesk_provider_mode == "fake" and args.arm != "fake":
        print("THOKDESK_PROVIDER_MODE=fake: warming the offline fakes (set it to 'live' for SIE).")
    providers = build_providers(settings, arm=args.arm)
    latencies = warm_up(providers)

    for step, latency in latencies.items():
        provider = getattr(providers, step)
        shown = "FAILED" if math.isnan(latency) else f"{latency:9.0f} ms"
        print(f"{step:<16} {provider.name:<44} {shown}")
    return 1 if any(math.isnan(v) for v in latencies.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
