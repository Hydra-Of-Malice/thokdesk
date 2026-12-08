"""The ``thokdesk`` command line.

* ``thokdesk serve``: run the web app (webhook, worker, owner dashboard, demo web chat).
* ``thokdesk warm-up``: one tiny call per configured model, so cold models are warm before a
  demo; prints the latency of each step.
* ``thokdesk demo``: a scripted offline conversation through the real pipeline, printed.
* ``thokdesk whatsapp health|subscribe``: check the connection or subscribe the WABA.
* ``thokdesk mcp``: a read-only MCP server over the owner API (stdio), for Kiro and other clients.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import sys
from collections.abc import Callable

_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def build_parser() -> argparse.ArgumentParser:
    """The argument parser for the ThokDesk command line."""
    parser = argparse.ArgumentParser(prog="thokdesk", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the web app")
    serve.add_argument("--host", default="127.0.0.1", help="interface (0.0.0.0 in a container)")
    serve.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", "8000")),
        help="port (default: $PORT or 8000)",
    )
    serve.add_argument("--reload", action="store_true", help="reload on code changes (dev)")
    serve.add_argument(
        "--log-level", default="info", choices=["critical", "error", "warning", "info", "debug"]
    )
    serve.add_argument(
        "--log-format",
        default=os.environ.get("THOKDESK_LOG_FORMAT", "text"),
        choices=["text", "json"],
        help="log line format (default: $THOKDESK_LOG_FORMAT or text)",
    )
    serve.set_defaults(handler=_serve)

    warm = sub.add_parser("warm-up", help="warm every configured model and print latencies")
    warm.add_argument("--arm", default="default", help="provider arm (see thokdesk.providers.ARMS)")
    warm.set_defaults(handler=_warm_up)

    demo = sub.add_parser("demo", help="run a scripted offline conversation and print it")
    demo.set_defaults(handler=_demo)

    whatsapp = sub.add_parser("whatsapp", help="check and manage the Meta WABA connection")
    actions = whatsapp.add_subparsers(dest="whatsapp_action", required=True)
    actions.add_parser("health", help="print Meta account, phone and subscription health")
    actions.add_parser("subscribe", help="subscribe this app to the WABA's webhooks")
    whatsapp.set_defaults(handler=_whatsapp)

    mcp = sub.add_parser(
        "mcp", help="serve a read-only MCP server over the owner API (THOKDESK_API_URL)"
    )
    mcp.set_defaults(handler=_mcp)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point of the ``thokdesk`` script. Returns the process exit status."""
    args = build_parser().parse_args(argv)
    handler: Callable[[argparse.Namespace], int] = args.handler
    return handler(args)


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from thokdesk.app.observability import configure_logging

    configure_logging(args.log_level, args.log_format)
    uvicorn.run(
        "thokdesk.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level=args.log_level,
        proxy_headers=True,
        # Render's proxy connects from inside its network; set FORWARDED_ALLOW_IPS to narrow it.
        forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "*"),
        log_config=None,  # keep the handlers configure_logging installed
        access_log=False,  # RequestIdMiddleware writes one access line per request
    )
    return 0


def _warm_up(args: argparse.Namespace) -> int:
    from thokdesk.config import get_settings
    from thokdesk.providers import ARMS, build_providers, warm_up

    logging.basicConfig(level=logging.WARNING, format=_LOG_FORMAT)
    if args.arm not in ARMS:
        print(f"unknown arm {args.arm!r}; choose one of: {', '.join(ARMS)}", file=sys.stderr)
        return 2
    settings = get_settings()
    providers = build_providers(settings, arm=args.arm)
    print(f"mode={settings.thokdesk_provider_mode} arm={args.arm}")
    latencies = warm_up(providers)
    for slot, latency in latencies.items():
        name = getattr(getattr(providers, slot), "name", "?")
        shown = "FAILED" if math.isnan(latency) else f"{latency:9.0f} ms"
        print(f"{slot:<16} {name:<44} {shown}")
    return 1 if any(math.isnan(v) for v in latencies.values()) else 0


def _demo(_: argparse.Namespace) -> int:
    from thokdesk.app.demo import run_demo

    logging.basicConfig(level=logging.WARNING, format=_LOG_FORMAT)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Devanagari and ₹ on Windows consoles
    for line in run_demo():
        print(line)
    return 0


def _mcp(_: argparse.Namespace) -> int:
    try:
        import mcp.server  # noqa: F401  (the optional "mcp" extra)
    except ImportError:  # pragma: no cover - only without the extra
        print("Install the MCP extra first: uv sync --extra mcp", file=sys.stderr)
        return 2
    from thokdesk.mcp_server import main as serve_mcp

    return serve_mcp()


def _whatsapp(args: argparse.Namespace) -> int:
    from thokdesk.channels.whatsapp_client import WhatsAppClient, WhatsAppError, whatsapp_health
    from thokdesk.config import get_settings

    settings = get_settings()
    client = WhatsAppClient.from_settings(settings)
    try:
        if args.whatsapp_action == "health":
            print(json.dumps(whatsapp_health(client, settings), ensure_ascii=False, indent=2))
        else:
            if client is None or not settings.whatsapp_business_account_id:
                raise WhatsAppError(
                    "Set WHATSAPP_ACCESS_TOKEN, WHATSAPP_PHONE_NUMBER_ID and "
                    "WHATSAPP_BUSINESS_ACCOUNT_ID to subscribe."
                )
            client.subscribe(settings.whatsapp_business_account_id)
            print("Subscribed the app to the WABA's webhooks.")
    except WhatsAppError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        if client is not None:
            client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
