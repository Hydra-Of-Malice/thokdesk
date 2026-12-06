"""Request ids, JSON log lines and the failed-login throttle."""

from __future__ import annotations

import json
import logging
from typing import Any

from tests.app.support import WebClient, make_settings
from thokdesk.app.main import create_app
from thokdesk.app.observability import (
    JsonFormatter,
    RequestIdFilter,
    configure_logging,
    request_id_var,
)
from thokdesk.app.runtime import Runtime
from thokdesk.app.security import LoginThrottle


def test_request_id_is_echoed_or_generated(client: WebClient) -> None:
    given = client.get("/health", headers={"X-Request-ID": "abc-123"})
    assert given.headers["x-request-id"] == "abc-123"
    fresh = client.get("/health")
    assert len(fresh.headers["x-request-id"]) == 16
    junk = client.get("/health", headers={"X-Request-ID": "bad id with spaces"})
    assert junk.headers["x-request-id"] != "bad id with spaces"


def test_json_formatter_carries_the_request_id() -> None:
    token = request_id_var.set("rid-1")
    try:
        record = logging.LogRecord(
            "thokdesk.test", logging.INFO, __file__, 1, "hi %s", ("x",), None
        )
        record.status = 200
        RequestIdFilter().filter(record)
        line = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(token)
    assert line["msg"] == "hi x"
    assert line["request_id"] == "rid-1"
    assert line["status"] == 200
    assert line["level"] == "INFO"


def test_throttle_window() -> None:
    throttle = LoginThrottle(limit=2, window_s=60)
    assert throttle.blocked("1.2.3.4") == 0
    throttle.fail("1.2.3.4")
    throttle.fail("1.2.3.4")
    assert throttle.blocked("1.2.3.4") > 0
    assert throttle.blocked("5.6.7.8") == 0
    throttle.succeed("1.2.3.4")
    assert throttle.blocked("1.2.3.4") == 0


def test_repeated_bad_logins_get_429(runtime: Runtime, tmp_path: Any) -> None:
    guarded = make_settings(
        f"sqlite:///{(tmp_path / 't.db').as_posix()}", owner_dashboard_token="right"
    )
    app = create_app(guarded, runtime=runtime)
    app.state.login_throttle = LoginThrottle(limit=3, window_s=60)
    with WebClient(app) as web:
        assert web.get("/api/v1/meta").status_code == 401  # no credentials: not counted
        for _ in range(3):
            bad = web.get("/api/v1/meta", headers={"Authorization": "Bearer wrong"})
            assert bad.status_code == 401
        blocked = web.get("/api/v1/meta", headers={"Authorization": "Bearer right"})
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1


def test_global_cap_holds_when_addresses_rotate() -> None:
    throttle = LoginThrottle(limit=5, window_s=60, global_limit=3)
    for i in range(3):
        throttle.fail(f"10.0.0.{i}")
    assert throttle.blocked("10.9.9.9") > 0  # a fresh address is still refused


def test_tracked_clients_are_bounded() -> None:
    throttle = LoginThrottle(limit=5, window_s=60, global_limit=10**6, max_clients=50)
    for i in range(500):
        throttle.fail(f"10.{i // 256}.{i % 256}.1")
    assert len(throttle._failures) == 50


def test_log_paths_cannot_forge_lines() -> None:
    from thokdesk.app.observability import safe_for_log

    assert safe_for_log("/a\nFAKE 200") == "/a\\x0aFAKE 200"
    assert safe_for_log("x" * 400).endswith("...")


def test_neo4j_schema_notices_are_kept_out_of_info_logs() -> None:
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    neo4j_logger = logging.getLogger("neo4j.notifications")
    saved_neo4j = neo4j_logger.level
    try:
        configure_logging("INFO", "json")
        assert neo4j_logger.getEffectiveLevel() == logging.WARNING
        configure_logging("ERROR", "text")
        assert neo4j_logger.getEffectiveLevel() == logging.ERROR
    finally:
        root.handlers[:], _ = saved
        root.setLevel(saved[1])
        neo4j_logger.setLevel(saved_neo4j)
