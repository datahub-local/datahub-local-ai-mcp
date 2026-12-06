"""`find_object()` - the tests are the incident.

A person asked about `grafana-setup-job`. No object has that name; the pods are
`e-monitoring-grafana-job-setup<hash>-postsync-<epoch>-<suffix>` in `monitoring`,
and the run that guessed label selectors instead concluded grafana does not
exist. Every test below is one half of not repeating that.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def find(monkeypatch):
    """Run `find_object` against a fake cluster, keyed by kind."""

    def run(objects: dict[str, list[dict]], term: str, endpoints=None, forbidden=()):
        from homelab_facts import settings
        from homelab_facts.tools import lookup

        from mcp_runner.kube import KubeForbidden

        class Kube:
            def list(self, api_version, kind, namespace=None, field_selector=None):
                if kind in forbidden:
                    raise KubeForbidden(f"not permitted to list {kind}")
                if kind == "Endpoints":
                    return endpoints if endpoints is not None else []
                return objects.get(kind, [])

        monkeypatch.setattr(settings, "kube", lambda: Kube())
        return lookup.find_object(term)

    return run


def pod(name, namespace="monitoring", created="2026-08-29T10:00:00+00:00", phase="Succeeded"):
    return {
        "metadata": {"name": name, "namespace": namespace, "creationTimestamp": created},
        "status": {"phase": phase, "containerStatuses": [{"ready": False, "restartCount": 0}]},
    }


def service(name, namespace="monitoring"):
    return {
        "metadata": {"name": name, "namespace": namespace, "creationTimestamp": "2025-05-10T00:00:00+00:00"},
        "spec": {"type": "ClusterIP", "clusterIP": "10.43.175.110", "ports": [{"port": 80}]},
    }


class TestFindingWhatNobodyCanType:
    def test_every_word_matches_a_generated_name(self, find):
        """The incident, exactly: three words, none of them the whole name."""
        out = find(
            {"Pod": [pod("e-monitoring-grafana-job-setupe682e6d-postsync-1788000739-gc9tx")]},
            "grafana-setup-job",
        )
        assert "e-monitoring-grafana-job-setupe682e6d-postsync-1788000739-gc9tx" in out
        assert "monitoring" in out
        assert "words" in out

    def test_a_substring_matches(self, find):
        out = find({"Service": [service("datahub-local-core-kube-prometheus-stack-grafana")]}, "grafana")
        assert "contains" in out

    def test_an_exact_name_is_labelled_exact(self, find):
        out = find({"Service": [service("grafana")]}, "grafana")
        assert "exact" in out

    def test_punctuation_and_case_are_ignored(self, find):
        out = find({"Pod": [pod("my-grafana-setup-0")]}, "Grafana Setup")
        assert "my-grafana-setup-0" in out

    def test_a_word_that_is_not_there_does_not_match(self, find):
        """`words` is an AND. A partial overlap must not produce a false hit."""
        out = find({"Pod": [pod("loki-setup-job-1")]}, "grafana setup job")
        assert "loki-setup-job-1" not in out


class TestAbsenceIsSearchedNotProven:
    def test_no_match_says_what_was_searched(self, find):
        out = find({}, "nothing-like-this")
        assert "searched-and-not-matched" in out
        # The whole point: the model may not upgrade this to "does not exist".
        assert "not proof that nothing related exists" in out

    def test_no_match_names_the_kinds(self, find):
        out = find({}, "nothing-like-this")
        for kind in ("Pod", "Service", "Job", "Namespace"):
            assert kind in out


class TestTheAnswerIsBounded:
    def test_many_matches_stay_within_budget_and_say_so(self, find):
        from homelab_facts.tools import lookup

        pods = [
            pod(f"e-monitoring-grafana-job-setup{index:04d}-postsync-{index}", created=f"2026-08-{index % 28 + 1:02d}T00:00:00+00:00")
            for index in range(200)
        ]
        out = find({"Pod": pods}, "grafana setup")
        assert len(out.encode()) <= lookup.BUDGET
        assert "more Pods match and are not listed" in out

    def test_newest_first(self, find):
        pods = [
            pod("old-grafana-setup", created="2026-01-01T00:00:00+00:00"),
            pod("new-grafana-setup", created="2026-08-29T00:00:00+00:00"),
        ]
        out = find({"Pod": pods}, "grafana setup")
        assert out.index("new-grafana-setup") < out.index("old-grafana-setup")


class TestServiceEndpoints:
    """`curl: (7)` on a name that resolves is an endpointless Service."""

    def test_a_service_with_no_endpoints_says_connections_are_refused(self, find):
        out = find({"Service": [service("grafana")]}, "grafana", endpoints=[])
        assert "nothing behind it" in out

    def test_a_ready_endpoint_says_connections_succeed(self, find):
        out = find(
            {"Service": [service("grafana")]},
            "grafana",
            endpoints=[{"subsets": [{"addresses": [{"ip": "10.42.0.1"}]}]}],
        )
        assert "1 ready, 0 not ready" in out
        assert "connections succeed" in out


class TestSecretsAreNotSearchable:
    def test_no_secret_kind_is_ever_listed(self):
        """A name search over Secrets enumerates credentials and answers nothing."""
        from homelab_facts.tools import lookup

        kinds = {kind for _, kind in lookup._KINDS}
        assert "Secret" not in kinds
        assert "ConfigMap" not in kinds


class TestArguments:
    def test_an_empty_term_is_an_error_not_an_empty_search(self, find):
        assert find({}, "  ").startswith("ERROR:")


class TestAForbiddenKindIsNotASearchedKind:
    """The bug that shipped: a 403 came back as `[]` and read as "not found".

    The ServiceAccount could not list Pods, so a cluster running grafana was
    reported as having no grafana object at all. A kind that could not be read
    is a blind spot and has to be named as one.
    """

    def test_a_forbidden_kind_is_named_not_counted_as_absent(self, find):
        out = find({}, "grafana", forbidden={"Pod", "Service"})
        assert "NOT SEARCHED" in out
        assert "Pod" in out and "Service" in out

    def test_a_forbidden_kind_is_absent_from_the_searched_list(self, find):
        out = find({"Job": []}, "grafana", forbidden={"Pod"})
        searched_line = out.splitlines()[0]
        assert "Pod" not in searched_line

    def test_everything_forbidden_is_an_error_not_an_empty_result(self, find):
        from homelab_facts.tools import lookup

        out = find({}, "grafana", forbidden={kind for _, kind in lookup._KINDS})
        assert out.startswith("ERROR:")
        assert "permission failure, not an empty cluster" in out

    def test_a_match_still_warns_about_what_was_not_searched(self, find):
        out = find({"Service": [service("grafana")]}, "grafana", forbidden={"Pod"})
        assert "grafana" in out
        assert "NOT SEARCHED" in out


class TestTwoSearchesAtOnce:
    def test_two_simultaneous_searches_overlap(self, monkeypatch):
        """Two agents asking at once must not serialize behind each other.

        The first wave must have two lists from each search in flight at once;
        a single worker, or one worker per search, never reaches the gate.
        """
        import threading

        from homelab_facts import settings
        from homelab_facts.tools import lookup

        lock = threading.Lock()
        clients = []
        overlap = threading.Event()

        class Kube:
            def __init__(self):
                self.started = 0
                with lock:
                    clients.append(self)

            def list(self, api_version, kind, **kwargs):
                with lock:
                    self.started += 1
                    if len(clients) >= 2 and all(
                        client.started >= lookup._FANOUT_WORKERS for client in clients
                    ):
                        overlap.set()
                overlap.wait(timeout=5)
                return []

        monkeypatch.setattr(settings, "kube", lambda: Kube())
        results = []

        def search():
            results.append(lookup.find_object("nothing-like-this"))

        threads = [threading.Thread(target=search) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)

        assert overlap.is_set(), "the two searches never had lists in flight together"
        assert not [thread for thread in threads if thread.is_alive()]
        assert len(results) == 2


class TestTheFanOutIsConcurrent:
    def test_the_kinds_are_listed_at_the_same_time(self):
        """Thirteen cluster-wide lists in series were the slow leg, not a backend."""
        import threading
        import time

        from homelab_facts.tools import lookup

        lock = threading.Lock()
        active = 0
        peak = 0

        class Kube:
            def list(self, api_version, kind, **kwargs):
                nonlocal active, peak
                with lock:
                    active += 1
                    peak = max(peak, active)
                time.sleep(0.05)
                with lock:
                    active -= 1
                return []

        kinds = (("v1", "A"), ("v1", "B"), ("v1", "C"), ("v1", "D"))
        lookup.resolve(Kube(), "nothing", kinds)
        assert 1 < peak <= lookup._FANOUT_WORKERS

    def test_the_fan_out_inherits_the_call_deadline(self):
        # The deadline is a contextvar; a pool that drops it would let these
        # lists run after the call was abandoned.
        import time

        from homelab_facts.tools import lookup

        from mcp_runner import deadline

        class Kube:
            def list(self, api_version, kind, **kwargs):
                while True:
                    deadline.check()
                    time.sleep(0.005)

        deadline.start(0.05)
        try:
            with pytest.raises(deadline.DeadlineExceeded):
                lookup.resolve(Kube(), "nothing", (("v1", "A"), ("v1", "B")))
        finally:
            deadline.clear()

    def test_errors_are_returned_in_kind_order_not_completion_order(self):
        import threading

        from homelab_facts.tools import lookup

        from mcp_runner import kube

        b_done = threading.Event()

        class Kube:
            def list(self, api_version, kind, **kwargs):
                if kind == "A":
                    assert b_done.wait(timeout=2)
                    raise kube.KubeError("a failed")
                b_done.set()
                raise kube.KubeError("b failed")

        _, unreadable, errors = lookup.resolve(
            Kube(), "x", (("v1", "A"), ("v1", "B"))
        )
        assert errors == ["A: ERROR - a failed", "B: ERROR - b failed"]
        assert not unreadable

    def test_no_kinds_is_an_empty_result_not_an_executor_error(self):
        from homelab_facts.tools import lookup

        assert lookup.resolve(object(), "x", ()) == ([], [], [])

    def test_a_later_kind_is_processed_while_an_early_kind_is_slow(self, monkeypatch):
        """A completed list must not stay in a future behind a slow first kind."""
        import threading

        from homelab_facts.tools import lookup

        processed = threading.Event()

        class Kube:
            def list(self, api_version, kind, **kwargs):
                if kind == "Service" and not processed.wait(timeout=5):
                    raise AssertionError("later kinds were held behind the slow kind")
                return [
                    {
                        "metadata": {
                            "name": f"{kind.lower()}-1",
                            "namespace": "n",
                            "creationTimestamp": "",
                        }
                    }
                ]

        original = lookup._matches

        def matches(name, namespace, term, tokens):
            how = original(name, namespace, term, tokens)
            if name.startswith("pod-"):
                processed.set()
            return how

        monkeypatch.setattr(lookup, "_matches", matches)
        kinds = (("v1", "Service"), ("v1", "Pod"))
        found, unreadable, errors = lookup.resolve(Kube(), "pod", kinds)
        assert [match.kind for match in found] == ["Pod"]
        assert not unreadable and not errors

    def test_a_concurrent_fan_out_returns_the_same_order(self):
        import threading

        from homelab_facts.tools import lookup

        barrier = threading.Barrier(2, timeout=2)

        class Kube:
            def list(self, api_version, kind, **kwargs):
                barrier.wait()
                return [
                    {
                        "metadata": {
                            "name": f"grafana-{kind}",
                            "namespace": "monitoring",
                            "creationTimestamp": "2026-01-01T00:00:00+00:00",
                        }
                    }
                ]

        kinds = (("v1", "Service"), ("v1", "Pod"))
        matches, unreadable, errors = lookup.resolve(Kube(), "grafana", kinds)
        assert [match.kind for match in matches] == ["Service", "Pod"]
        assert not unreadable and not errors


class TestKubeListItself:
    def test_a_403_raises_rather_than_returning_empty(self, monkeypatch):
        from mcp_runner import kube

        class Forbidden(Exception):
            status = 403

        class Resource:
            def get(self, **kwargs):
                raise Forbidden()

        class Resources:
            def get(self, **kwargs):
                return Resource()

        client = kube.Kube()
        monkeypatch.setattr(client, "_dynamic", lambda: type("D", (), {"resources": Resources()})())
        with pytest.raises(kube.KubeForbidden):
            client.list("v1", "Pod")

    def test_a_list_is_bounded_by_the_call_deadline(self, monkeypatch):
        from mcp_runner import deadline, kube

        seen = {}

        class Resource:
            def get(self, **kwargs):
                seen.update(kwargs)
                return type("Response", (), {"items": []})()

        class Resources:
            def get(self, **kwargs):
                return Resource()

        client = kube.Kube()
        monkeypatch.setattr(client, "_dynamic", lambda: type("D", (), {"resources": Resources()})())
        deadline.start(5)
        try:
            client.list("v1", "Pod")
        finally:
            deadline.clear()
        assert 0 < seen["_request_timeout"] <= 5

    def test_any_other_failure_still_degrades_to_empty(self, monkeypatch):
        """An absent CRD is normal here and must stay a quiet empty list."""
        from mcp_runner import kube

        class Resource:
            def get(self, **kwargs):
                raise RuntimeError("connection reset")

        class Resources:
            def get(self, **kwargs):
                return Resource()

        client = kube.Kube()
        monkeypatch.setattr(client, "_dynamic", lambda: type("D", (), {"resources": Resources()})())
        assert client.list("v1", "Pod") == []


class TestTraefikIsHowThisClusterRoutes:
    """35 IngressRoutes, zero `networking.k8s.io` Ingresses.

    A tool that searched only `Ingress` could never answer "what URL is X on"
    here - the `valkey_*`/`redis_*` lesson in a new place: the standard name is
    not the one in use.
    """

    def _route(self, name, host, namespace="monitoring"):
        return {
            "metadata": {"name": name, "namespace": namespace, "creationTimestamp": "2026-01-01T00:00:00+00:00"},
            "spec": {
                "entryPoints": ["websecure"],
                "routes": [
                    {"match": f"Host(`{host}`)", "services": [{"name": name}]},
                    {"match": f"Host(`{host}`) && PathPrefix(`/oauth2/`)"},
                ],
            },
        }

    def test_an_ingressroute_is_found_and_reports_its_hostname(self, find):
        out = find({"IngressRoute": [self._route("grafana", "grafana.homelab.example.com")]}, "grafana")
        assert "IngressRoute" in out
        assert "grafana.homelab.example.com" in out
        assert "websecure" in out

    def test_a_repeated_host_is_listed_once(self, find):
        out = find({"IngressRoute": [self._route("grafana", "g.example.com")]}, "grafana")
        assert out.count("g.example.com") == 1

    def test_a_route_with_no_host_rule_says_so(self, find):
        route = self._route("grafana", "x")
        route["spec"]["routes"] = [{"match": "PathPrefix(`/api`)"}]
        out = find({"IngressRoute": [route]}, "grafana")
        assert "no Host() rule" in out

    def test_plain_ingress_is_still_searched(self):
        """Zero today is not zero forever, and the kind list is derived from nothing."""
        from homelab_facts.tools import lookup

        kinds = {kind for _, kind in lookup._KINDS}
        assert {"Ingress", "IngressRoute"} <= kinds
