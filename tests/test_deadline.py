"""The per-call deadline reaches every backend that can block a tool.

A revert to the backend's own timeout would pass every other test in the suite,
so each client is asked for the timeout it actually sends.
"""

from __future__ import annotations

import httpx
import pytest

from mcp_runner import deadline
from mcp_runner.garage import Garage
from mcp_runner.loki import Loki
from mcp_runner.prometheus import Prometheus


class _Response:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


@pytest.fixture
def captured(monkeypatch):
    seen = {}
    payload = {"status": "success", "data": {"result": []}}

    def fake_get(url, **kwargs):
        seen["timeout"] = kwargs["timeout"]
        return _Response(payload)

    monkeypatch.setattr(httpx, "get", fake_get)
    return seen


class TestTheBackendTimeoutShrinksToTheDeadline:
    def test_prometheus(self, captured):
        deadline.start(5)
        try:
            Prometheus(url="http://prom.test", timeout=20).instant("up")
        finally:
            deadline.clear()
        assert 0 < captured["timeout"] <= 5

    def test_loki(self, captured):
        deadline.start(5)
        try:
            Loki(url="http://loki.test", timeout=20).query_range("{}")
        finally:
            deadline.clear()
        assert 0 < captured["timeout"] <= 5

    def test_garage(self, captured, monkeypatch):
        # Garage's payload is a bare list, unlike the two query responses.
        def fake_get(url, **kwargs):
            captured["timeout"] = kwargs["timeout"]
            return _Response([])

        monkeypatch.setattr(httpx, "get", fake_get)
        deadline.start(5)
        try:
            Garage(url="http://garage.test", token="t", timeout=10).list_buckets()
        finally:
            deadline.clear()
        assert 0 < captured["timeout"] <= 5
