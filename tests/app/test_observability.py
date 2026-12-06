"""Request ids, JSON log lines and the failed-login throttle."""

from __future__ import annotations

import json
import logging
from typing import Any

from tests.app.support import WebClient, make_settings
from thokdesk.app.main import create_app
from thokdesk.app.observability import JsonFormatter, RequestIdFilter, request_id_var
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
