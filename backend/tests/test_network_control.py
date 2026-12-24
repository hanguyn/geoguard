import asyncio
import csv
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI, HTTPException, Response
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine, select
from sqlalchemy.orm import sessionmaker

from app import benchmark_export, database, network_auth, network_control
from app.network_auth import AuthUser, require_user
from app.network_auth_models import NetworkAuditEvent
from app.network_control_models import NetworkFailoverEvent, NetworkGateway, NetworkRecoveryPolicy

LAB = "lab-01"


class NetworkControlTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="geoguard-network-")
        self.addCleanup(directory.cleanup)
        self.engine = create_engine(URL.create("sqlite", database=str(Path(directory.name) / "test.db")))
        self.addCleanup(self.engine.dispose)
        database.initialize_database(self.engine)
        self.sessions = sessionmaker(bind=self.engine)
        for module in (network_auth, network_control):
            override = patch.object(module, "SessionLocal", self.sessions)
            override.start()
            self.addCleanup(override.stop)

        self.actor = AuthUser(id=1, username="controller", role="admin")
        self.app = FastAPI()
        self.app.include_router(network_control.router)
        self.app.include_router(benchmark_export.router)
        self.app.dependency_overrides[require_user] = lambda: self.actor
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

        self.state = "disconnected"
        self.gateway_id = None
        self.configured_gateway_ids = [LAB]
        self.available = True
        self.agent_error = None
        self.calls = []
        self.metrics = {
            "gateway_id": LAB,
            "latency_ms": 30.0,
            "packet_loss_pct": 0.0,
            "load_pct": 25.0,
            "bandwidth_mbps": 80.0,
            "cpu_percent": 3.0,
            "memory_percent": 12.0,
            "throughput_mbps": 0.12,
            "active_connections": 0,
            "monitored_at": datetime.now(timezone.utc).isoformat(),
        }
        self.peer_metrics = {LAB: self.metrics}
        self.kill_switch = True
        self.outage = {"active": False, "gateway_id": None, "started_at": None, "expires_at": None}
        self.benchmark_data = {
            "gateway_id": LAB,
            "upload_mbps": 82.25,
            "download_mbps": 102.75,
            "duration_ms": 6250,
            "upload_retransmits": 3,
            "download_retransmits": 0,
        }
        mock = patch.object(network_control, "agent_request", self.fake_agent)
        mock.start()
        self.addCleanup(mock.stop)

    def agent_status(self):
        return {
            "state": self.state,
            "configured_gateway_ids": self.configured_gateway_ids,
            "gateway_id": self.gateway_id,
            "handshake_at": datetime.now(timezone.utc).isoformat() if self.state == "connected" else None,
            "rx_bytes": 250,
            "tx_bytes": 500,
            "error": self.agent_error,
            "checks": {"kill_switch_active": self.kill_switch, "interface_exists": self.state == "connected"},
        }

    async def fake_agent(self, method, path, body=None, params=None):
        self.calls.append((method, path, body, params))
        if not self.available:
            raise network_control.AgentError("Không kết nối được VPN agent.")
        if path == "/status":
            return self.agent_status()
        if path == "/metrics":
            return self.peer_metrics.get(self.gateway_id, self.metrics)
        if path == "/gateways/metrics":
            return {"gateways": list(self.peer_metrics.values())}
        if path in ("/connect", "/reconnect"):
            self.state = "connected" if not self.agent_error else "error"
            self.gateway_id = body["gateway_id"]
            return self.agent_status()
        if path == "/disconnect":
            self.state = "disconnected"
            self.gateway_id = None
            return self.agent_status()
        if path == "/lab/outage":
            if method == "POST":
                if self.outage["active"]:
                    raise network_control.AgentConflict("Lab outage already in progress.")
                started = datetime.now(timezone.utc)
                self.outage = {
                    "active": True,
                    "gateway_id": body["gateway_id"],
                    "started_at": started.isoformat(),
                    "expires_at": (started + timedelta(seconds=60)).isoformat(),
                }
            return self.outage
        if path == "/lab/restore":
            self.outage = {"active": False, "gateway_id": None, "started_at": None, "expires_at": None}
            return self.outage
        if path == "/benchmark":
            return {"measured_at": datetime.now(timezone.utc).isoformat(), **self.benchmark_data}
        if path == "/verify":
            return {
                "gateway_id": self.gateway_id,
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "route": {"status": "pass", "interface": "wg0", "detail": "route proof"},
                "ipv6": {"status": "unknown", "detail": "no measurement"},
                "dns": {"status": "unknown", "detail": "not checked"},
                "kill_switch": {"status": "pass", "detail": "observed firewall rule"},
                "public_ip": {"status": "observed", "address": "203.0.113.5"}
                    if (params or {}).get("public_ip") == "true" else {"status": "unknown"},
            }
        raise AssertionError(f"Unexpected agent request: {method} {path}")

    def register(self, gateway_id="jp-01", **overrides):
        data = {"id": gateway_id, "label": "Tokyo gateway", "region": "JP", "country_code": "JP", **overrides}
        return self.client.post("/api/network/gateways", json=data)

    def history(self):
        response = self.client.get("/api/network/sessions")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_inventory_is_seeded_and_plans_are_persistent(self):
        gateways = self.client.get("/api/network/gateways").json()
        self.assertEqual(len(gateways), 3)
        self.assertEqual(gateways[0]["id"], LAB)
        self.assertEqual(gateways[0]["region"], "LAB")
        self.assertIsNone(gateways[0]["latitude"])
        self.assertIsNone(gateways[0]["country_code"])
        self.assertEqual(gateways[0]["status"], "healthy")
        response = self.register(latitude=35.6762, longitude=139.6503, endpoint="vpn.example.test:51820")
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["status"], "planned")
        self.assertFalse(response.json()["available"])
        self.assertEqual(self.register().status_code, 409)
        stored = self.client.get("/api/network/gateways").json()
        self.assertEqual([entry["id"] for entry in stored], ["jp-01", LAB, "lab-02", "lab-03"])

    def test_registration_validation_and_role_permissions(self):
        for fields in (
            {"endpoint": "https://example.org:42"},
            {"endpoint": "example.org:65536"},
            {"public_key": "secret"},
            {"latitude": 12},
            {"region": "LAB"},
            {"label": ""},
            {"probe_url": "http://private.local"},
        ):
            with self.subTest(fields=fields):
                self.assertEqual(self.register(**fields).status_code, 422)
        for reserved in (LAB, "lab-02", "lab-03"):
            self.assertEqual(self.register(reserved).status_code, 422)
        self.actor = AuthUser(id=2, username="viewer", role="viewer")
        self.assertEqual(self.client.get("/api/network/gateways").status_code, 200)
        self.assertEqual(self.register().status_code, 403)
        self.assertEqual(self.client.post("/api/network/connect", json={"gateway_id": LAB}).status_code, 403)
        self.assertEqual(self.client.post("/api/network/disconnect").status_code, 403)
        self.assertEqual(self.client.get("/api/network/security/verify").status_code, 403)
        self.assertFalse(any(path == "/connect" for _, path, _, _ in self.calls))

    def test_routing_normalizes_and_excludes_unprovisioned_gateway(self):
        self.assertEqual(self.register().status_code, 201)
        recommendation = self.client.get("/api/network/routing/recommend").json()
        self.assertEqual(recommendation["selected_gateway_id"], LAB)
        self.assertEqual(recommendation["candidates"][0]["score"], 115)
        self.assertEqual(recommendation["candidates"][0]["components"], {
            "latency": 100, "packet_loss": 0, "load": 250, "bandwidth": 200,
        })
        self.assertFalse(recommendation["candidates"][1]["eligible"])
        self.assertIsNone(recommendation["candidates"][1]["score"])
        target = self.client.get("/api/network/routing/recommend", params={"region": "JP"}).json()
        self.assertIsNone(target["selected_gateway_id"])
        self.assertEqual(self.client.post("/api/network/connect", json={"region": "JP"}).status_code, 409)
        self.assertFalse(any(path == "/connect" for _, path, _, _ in self.calls))

    def test_custom_weights_and_unknown_gateway_metrics(self):
        self.metrics["load_pct"] = self.metrics["bandwidth_mbps"] = None
        response = self.client.post("/api/network/routing/recommend", json={
            "region": "lab",
            "weights": {"latency": 1, "packet_loss": 0, "load": 1, "bandwidth": 0},
        })
        self.assertEqual(response.status_code, 200, response.text)
        score = response.json()["candidates"][0]
        self.assertEqual(score["score"], 550)
        self.assertEqual(score["components"]["latency"], 100)
        self.assertIsNone(score["components"]["load"])
        self.assertTrue(score["eligible"])
        response = self.client.post("/api/network/routing/recommend", json={
            "weights": {"latency": 0, "packet_loss": 0, "load": 0, "bandwidth": 0},
        })
        self.assertEqual(response.status_code, 422)

    def test_stale_unhealthy_and_missing_metrics_block_connection(self):
        self.metrics["monitored_at"] = (datetime.now(timezone.utc) - timedelta(seconds=61)).isoformat()
        self.assertEqual(self.client.get("/api/network/gateways").json()[0]["status"], "stale")
        self.assertEqual(self.client.post("/api/network/connect", json={"gateway_id": LAB}).status_code, 409)
        self.metrics["monitored_at"] = datetime.now(timezone.utc).isoformat()
        self.metrics["packet_loss_pct"] = 100
        self.assertEqual(self.client.get("/api/network/gateways").json()[0]["status"], "unhealthy")
        self.assertEqual(self.client.post("/api/network/connect", json={"region": "LAB"}).status_code, 409)
        self.metrics["latency_ms"] = self.metrics["packet_loss_pct"] = None
        self.assertEqual(self.client.get("/api/network/gateways").json()[0]["status"], "unavailable")
        self.assertEqual(self.client.post("/api/network/connect", json={"region": "LAB"}).status_code, 409)
        self.assertFalse(any(path == "/connect" for _, path, _, _ in self.calls))

    def test_unavailable_agent_reports_unknown_not_disconnected(self):
        self.available = False
        status = self.client.get("/api/network/status").json()
        self.assertFalse(status["available"])
        self.assertEqual(status["state"], "unavailable")
        self.assertIsNone(status["rx_bytes"])
        self.assertEqual(self.client.get("/api/network/gateways").json()[0]["status"], "unavailable")
        self.assertEqual(self.client.post("/api/network/connect", json={}).status_code, 503)
        self.assertEqual(self.client.get("/api/network/security/verify").json()["checks"], {})

    def test_connection_reconnection_disconnect_and_history(self):
        self.actor = AuthUser(id=3, username="operator", role="operator")
        result = self.client.post("/api/network/connect", json={"region": "LAB"})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["gateway_id"], LAB)
        self.assertEqual(result.json()["state"], "connected")
        self.assertEqual(result.json()["rx_bytes"], 250)
        history = self.history()
        self.assertEqual(len(history), 1)
        self.assertIsNone(history[0]["ended_at"])
        self.assertEqual(history[0]["state"], "connected")

        self.assertEqual(self.client.post("/api/network/connect", json={"gateway_id": LAB}).status_code, 200)
        self.assertEqual(len(self.history()), 1)
        result = self.client.post("/api/network/reconnect", json={})
        self.assertEqual(result.status_code, 200, result.text)
        history = self.history()
        self.assertEqual(len(history), 2)
        self.assertFalse(any(path == "/disconnect" for _, path, _, _ in self.calls))
        self.assertTrue(any(path == "/reconnect" for _, path, _, _ in self.calls))
        self.assertEqual(history[0]["state"], "connected")
        self.assertEqual(history[1]["state"], "disconnected")
        self.assertIsNotNone(history[1]["ended_at"])
        self.assertEqual(self.client.post("/api/network/disconnect").status_code, 200)
        self.assertTrue(all(record["ended_at"] is not None for record in self.history()))

    def test_no_false_session_when_agent_fails_and_no_assumed_end_when_unreachable(self):
        self.agent_error = "Handshake failed"
        result = self.client.post("/api/network/connect", json={"gateway_id": LAB})
        self.assertEqual(result.status_code, 503)
        self.assertEqual(self.history(), [])
        self.agent_error = None
        result = self.client.post("/api/network/connect", json={"gateway_id": LAB})
        self.assertEqual(result.status_code, 200, result.text)
        self.available = False
        self.assertEqual(self.client.get("/api/network/status").json()["state"], "unavailable")
        self.assertIsNone(self.history()[0]["ended_at"])
        self.available = True
        self.state = "error"
        self.client.get("/api/network/status")
        self.assertEqual(self.history()[0]["state"], "error")
        self.assertIsNotNone(self.history()[0]["ended_at"])

    def test_security_evidence_and_explicit_public_ip(self):
        default = self.client.get("/api/network/security/verify").json()
        self.assertTrue(default["available"])
        self.assertEqual(default["checks"]["ipv6"]["status"], "unknown")
        self.assertNotIn("address", default["checks"]["public_ip"])
        response = self.client.get("/api/network/security/verify", params={"public_ip": "true"})
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        explicit = response.json()
        self.assertEqual(explicit["checks"]["public_ip"]["address"], "203.0.113.5")
        self.assertIn(("GET", "/verify", None, {"public_ip": "true"}), self.calls)
        with self.sessions() as session:
            events = list(session.scalars(select(NetworkAuditEvent)))
            self.assertEqual([event.action for event in events], ["network.security.verify"] * 2)
            self.assertTrue(all(event.subject is None for event in events))


    def test_recovery_opt_in_requires_operator_and_unavailable_is_unknown(self):
        initial = self.client.get("/api/network/recovery").json()
        self.assertTrue(initial["available"])
        self.assertFalse(initial["enabled"])
        self.actor = AuthUser(id=2, username="viewer", role="viewer")
        self.assertEqual(self.client.post("/api/network/recovery", json={"enabled": True}).status_code, 403)
        self.actor = AuthUser(id=3, username="operator", role="operator")
        enabled = self.client.post("/api/network/recovery", json={"enabled": True})
        self.assertEqual(enabled.status_code, 200)
        self.assertTrue(enabled.json()["enabled"])
        self.assertTrue(self.client.get("/api/network/recovery").json()["enabled"])
        self.assertEqual(self.client.post("/api/network/recovery", json={"enabled": False}).status_code, 200)
        self.available = False
        unavailable = self.client.get("/api/network/recovery").json()
        self.assertTrue(unavailable["available"])
        self.assertFalse(unavailable["enabled"])
        self.assertFalse(unavailable["armed"])


    def configure_multi(self):
        self.configured_gateway_ids = [LAB, "lab-02", "lab-03"]
        self.peer_metrics = {
            LAB: {**self.metrics, "healthy": True, "configured_delay_ms": 20, "configured_loss_pct": 0},
            "lab-02": {**self.metrics, "gateway_id": "lab-02", "latency_ms": 80, "load_pct": 90, "healthy": True,
                       "configured_delay_ms": 80, "configured_loss_pct": 2},
            "lab-03": {**self.metrics, "gateway_id": "lab-03", "latency_ms": 150, "load_pct": 10, "healthy": True,
                       "configured_delay_ms": 150, "configured_loss_pct": 5},
        }

    def monitor_once(self):
        async def observe():
            status = await network_control.observe_status()
            network_control.record_session(status)
            network_control.record_gateway_monitoring(status)
            await network_control.reconcile_recovery(status)
        asyncio.run(observe())

    def failover_events(self):
        response = self.client.get("/api/network/failover/events")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def enable_and_connect(self, weights=None):
        self.assertEqual(self.client.post("/api/network/recovery", json={"enabled": True}).status_code, 200)
        request = {"gateway_id": LAB, "region": "LAB"}
        if weights is not None:
            request["weights"] = weights
        self.assertEqual(self.client.post("/api/network/connect", json=request).status_code, 200)
        self.assertTrue(self.client.get("/api/network/recovery").json()["armed"])

    def test_multi_gateway_ranking_preference_and_stale_exclusion(self):
        self.configure_multi()
        gateways = self.client.get("/api/network/gateways").json()
        self.assertEqual([entry["status"] for entry in gateways], ["healthy"] * 3)
        self.assertEqual(gateways[1]["metrics"]["configured_delay_ms"], 80)
        latency_only = {"latency": 1, "packet_loss": 0, "load": 0, "bandwidth": 0}
        by_latency = self.client.post("/api/network/routing/recommend", json={"region": "LAB", "weights": latency_only}).json()
        self.assertEqual([item["gateway_id"] for item in by_latency["candidates"]], [LAB, "lab-02", "lab-03"])
        load_only = {"latency": 0, "packet_loss": 0, "load": 1, "bandwidth": 0}
        by_load = self.client.post("/api/network/routing/recommend", json={"region": "LAB", "weights": load_only}).json()
        self.assertEqual(by_load["selected_gateway_id"], "lab-03")
        self.peer_metrics["lab-03"]["monitored_at"] = (datetime.now(timezone.utc) - timedelta(seconds=61)).isoformat()
        self.assertEqual(self.client.post("/api/network/routing/recommend", json={"region": "LAB", "weights": load_only}).json()["selected_gateway_id"], LAB)
        request = {"gateway_id": "lab-02", "region": "JP"}
        self.assertEqual(self.client.post("/api/network/connect", json=request).status_code, 409)
        result = self.client.post("/api/network/connect", json={"region": "LAB", "weights": load_only}).json()
        self.assertEqual(result["gateway_id"], LAB)

    def test_reserved_ids_preserve_legacy_remote_metadata_under_unused_alias(self):
        with self.sessions.begin() as session:
            session.add(NetworkGateway(id="lab-02", label="Old Tokyo", country_code="JP", region="JP", kind="remote", latitude=40, longitude=120))
            session.add(NetworkGateway(id="lab-02-remote", label="Existing alias", region="US", kind="remote"))
        gateways = self.client.get("/api/network/gateways").json()
        reserved = next(item for item in gateways if item["id"] == "lab-02")
        self.assertEqual(reserved["region"], "LAB")
        self.assertEqual(reserved["kind"], "lab")
        self.assertIsNone(reserved["country_code"])
        self.assertIsNone(reserved["latitude"])
        preserved = next(item for item in gateways if item["id"] == "lab-02-remote-2")
        self.assertEqual(preserved["label"], "Old Tokyo")
        self.assertEqual(preserved["country_code"], "JP")
        self.assertEqual(preserved["latitude"], 40)
        self.assertEqual(preserved["status"], "planned")
        again = self.client.get("/api/network/gateways").json()
        self.assertEqual([item["id"] for item in gateways], [item["id"] for item in again])

    def test_failover_uses_connection_weights_and_persists_events(self):
        self.configure_multi()
        weights = {"latency": 0, "packet_loss": 0, "load": 1, "bandwidth": 0}
        self.enable_and_connect(weights)
        self.peer_metrics[LAB]["healthy"] = False
        self.state = "error"
        self.monitor_once()
        self.assertEqual(self.gateway_id, "lab-03")
        self.assertEqual(self.state, "connected")
        event = self.failover_events()[0]
        self.assertEqual((event["source_gateway_id"], event["target_gateway_id"], event["outcome"]), (LAB, "lab-03", "success"))
        self.assertIsNotNone(event["finished_at"])
        self.assertGreaterEqual(event["duration_ms"], 0)
        policy = self.client.get("/api/network/recovery").json()
        self.assertEqual(policy["weights"], weights)
        self.assertEqual(policy["attempts"], 1)
        self.assertEqual(policy["last_event"]["id"], event["id"])
        self.assertEqual(self.history()[0]["gateway_id"], "lab-03")
        self.assertEqual(self.history()[1]["state"], "error")
        history = self.client.get("/api/network/monitoring/gateways/history").json()
        self.assertEqual({sample["gateway_id"] for sample in history}, {LAB, "lab-02", "lab-03"})
        self.assertEqual(next(sample for sample in history if sample["gateway_id"] == LAB)["state"], "unhealthy")
        self.assertFalse(any(path == "/recovery" for _, path, _, _ in self.calls))
        self.assertEqual(self.client.post("/api/network/disconnect").status_code, 200)
        self.assertFalse(self.client.get("/api/network/recovery").json()["enabled"])
        self.monitor_once()
        self.assertEqual(len(self.failover_events()), 1)

    def test_all_peers_down_keeps_blocked_then_recovers_same_peer(self):
        self.configure_multi()
        self.enable_and_connect()
        self.state = "error"
        for metric in self.peer_metrics.values():
            metric["healthy"] = False
        for _ in range(3):
            self.monitor_once()
        self.assertEqual([event["outcome"] for event in self.failover_events()], ["no_candidate"])
        self.assertEqual(self.gateway_id, LAB)
        self.assertEqual(self.state, "error")
        self.assertEqual(self.client.get("/api/network/recovery").json()["attempts"], 0)
        self.peer_metrics[LAB]["healthy"] = True
        self.monitor_once()
        self.assertEqual(self.state, "connected")
        self.assertEqual([event["outcome"] for event in self.failover_events()], ["success", "no_candidate"])
        self.assertEqual(self.failover_events()[0]["target_gateway_id"], LAB)

    def test_failover_requires_kill_switch_and_limits_retries(self):
        self.configure_multi()
        self.enable_and_connect()
        self.state = "error"
        self.kill_switch = False
        self.monitor_once()
        self.assertEqual(self.failover_events(), [])
        self.kill_switch = True
        self.agent_error = "Test failure"
        with patch.object(network_control, "RECOVERY_BACKOFF_SECONDS", 0):
            for _ in range(5):
                self.monitor_once()
        self.assertEqual([event["outcome"] for event in self.failover_events()], ["failure"] * network_control.RECOVERY_ATTEMPT_LIMIT)
        recovery = self.client.get("/api/network/recovery").json()
        self.assertEqual(recovery["attempts"], network_control.RECOVERY_ATTEMPT_LIMIT)
        self.assertIn("hết", recovery["reason"])
        self.assertEqual(self.state, "error")
        self.client.post("/api/network/recovery", json={"enabled": False})
        self.monitor_once()
        self.assertEqual(len(self.failover_events()), network_control.RECOVERY_ATTEMPT_LIMIT)

    def test_pending_failover_is_reconciled_after_retry_or_backend_restart(self):
        self.configure_multi()
        self.enable_and_connect()
        self.state = "error"
        self.peer_metrics[LAB]["healthy"] = False
        original = self.fake_agent
        async def uncertain(method, path, body=None, params=None):
            result = await original(method, path, body, params)
            if path == "/reconnect":
                raise network_control.AgentError("Lost response")
            return result
        with patch.object(network_control, "agent_request", uncertain):
            self.monitor_once()
        self.assertEqual(self.failover_events()[0]["outcome"], "pending")
        # A newly started backend observes the already completed agent action and
        # uses the persisted pending record rather than issuing a duplicate.
        self.monitor_once()
        self.assertEqual(self.failover_events()[0]["outcome"], "success")
        self.assertEqual(sum(path == "/reconnect" for _, path, _, _ in self.calls), 1)
        self.state = "disconnected"
        self.gateway_id = None
        self.monitor_once()
        self.assertFalse(self.client.get("/api/network/recovery").json()["enabled"])
        self.assertFalse(self.client.get("/api/network/recovery").json()["armed"])


    def test_benchmark_roles_active_gateway_and_history(self):
        self.assertEqual(self.client.post("/api/network/benchmark").status_code, 409)
        self.state, self.gateway_id = "connected", LAB
        self.assertEqual(self.client.post("/api/network/benchmark", json={"gateway_id": "lab-02"}).status_code, 409)
        self.assertEqual(self.client.post("/api/network/benchmark", json={"host": "external"}).status_code, 422)
        self.kill_switch = False
        self.assertEqual(self.client.post("/api/network/benchmark").status_code, 409)
        self.assertFalse(any(path == "/benchmark" for _, path, _, _ in self.calls))

        self.kill_switch = True
        self.actor = AuthUser(id=2, username="operator", role="operator")
        first = self.client.post("/api/network/benchmark", json={"gateway_id": LAB})
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(first.headers["Cache-Control"], "no-store")
        self.assertEqual(first.json()["upload_mbps"], 82.25)
        self.assertEqual(first.json()["download_retransmits"], 0)
        self.assertIn(("POST", "/benchmark", {"gateway_id": LAB}, None), self.calls)
        self.assertEqual(self.metrics["bandwidth_mbps"], 80.0)
        self.assertEqual(self.metrics["throughput_mbps"], 0.12)

        self.actor = AuthUser(id=3, username="viewer", role="viewer")
        self.assertEqual(self.client.post("/api/network/benchmark").status_code, 403)
        history = self.client.get("/api/network/benchmarks")
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.headers["Cache-Control"], "no-store")
        self.assertEqual(history.json(), [first.json()])
        for invalid in (0, network_control.BENCHMARK_HISTORY_LIMIT + 1):
            self.assertEqual(self.client.get("/api/network/benchmarks", params={"limit": invalid}).status_code, 422)
        with self.sessions() as session:
            audits = list(session.scalars(select(NetworkAuditEvent).where(NetworkAuditEvent.action == "network.benchmark")))
            self.assertEqual([event.outcome for event in audits], ["failure", "failure", "failure", "success"])
            self.assertEqual(audits[-1].subject, LAB)

    def test_benchmark_export_only_includes_authorized_measurements(self):
        path = "/api/network/benchmarks/export-csv"
        self.state, self.gateway_id = "connected", LAB
        first = self.client.post("/api/network/benchmark").json()
        self.actor = AuthUser(id=3, username="viewer", role="viewer")
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertIn("geoguard-iperf3.csv", response.headers["Content-Disposition"])
        self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"))
        header, row = csv.reader(response.content.decode("utf-8-sig").splitlines())
        self.assertEqual(header, [
            "Mã phép đo", "Gateway", "Thời gian UTC", "Upload (Mbps)", "Download (Mbps)",
            "Thời lượng (ms)", "Gửi lại upload", "Gửi lại download",
        ])
        self.assertEqual(row[:2], [str(first["id"]), LAB])
        self.assertEqual(datetime.fromisoformat(row[2]), datetime.fromisoformat(first["measured_at"]))
        self.assertEqual(row[3:], [str(first[field]) for field in (
            "upload_mbps", "download_mbps", "duration_ms", "upload_retransmits", "download_retransmits",
        )])
        self.app.dependency_overrides.clear()
        self.assertEqual(self.client.get(path).status_code, 401)

    def test_benchmark_rejects_malformed_and_stale_agent_reports(self):
        self.state, self.gateway_id = "connected", LAB
        now = datetime.now(timezone.utc)
        base = self.benchmark_data.copy()
        for invalid in (
            {"gateway_id": "lab-02"},
            {"measured_at": (now - timedelta(minutes=2)).isoformat()},
            {"measured_at": (now + timedelta(minutes=2)).isoformat()},
            {"measured_at": now.replace(tzinfo=None).isoformat()},
            {"duration_ms": -1},
            {"duration_ms": 60_001},
            {"download_mbps": float("nan")},
            {"upload_mbps": "80.1"},
            {"upload_mbps": True},
            {"upload_mbps": 0},
            {"upload_retransmits": -1},
            {"download_retransmits": 2**63},
            {"download_retransmits": None},
            {"extra": "invalid"},
        ):
            with self.subTest(invalid=invalid):
                self.benchmark_data = {**base, **invalid}
                response = self.client.post("/api/network/benchmark")
                self.assertEqual(response.status_code, 502, response.text)
        self.assertEqual(self.client.get("/api/network/benchmarks").json(), [])

    def test_benchmark_rejects_disconnect_or_session_change_during_measurement(self):
        async def interrupted(method, path, body=None, params=None):
            data = await self.fake_agent(method, path, body, params)
            if path == "/benchmark":
                if transition == "disconnect":
                    self.state, self.gateway_id = "disconnected", None
                elif transition == "reconnect":
                    network_control.record_session(await network_control.observe_status(), force_new=True)
                else:
                    self.available = False
            return data

        with patch.object(network_control, "agent_request", interrupted):
            for transition, code in (("disconnect", 409), ("reconnect", 409), ("agent_down", 503)):
                with self.subTest(transition=transition):
                    self.state, self.gateway_id, self.available = "connected", LAB, True
                    response = self.client.post("/api/network/benchmark")
                    self.assertEqual(response.status_code, code, response.text)
        self.assertEqual(self.client.get("/api/network/benchmarks").json(), [])

    def test_benchmark_concurrency_preserves_monitoring_and_rejects_parallel_runs(self):
        self.state, self.gateway_id = "connected", LAB

        async def check_parallel():
            started, finish = asyncio.Event(), asyncio.Event()

            async def slow_agent(method, path, body=None, params=None):
                if path == "/benchmark":
                    started.set()
                    await finish.wait()
                return await self.fake_agent(method, path, body, params)

            with patch.object(network_control, "agent_request", slow_agent):
                first = asyncio.create_task(network_control.run_benchmark(Response(), user=self.actor))
                await asyncio.wait_for(started.wait(), timeout=1)
                try:
                    self.assertFalse(network_control.session_lock.locked())
                    with self.assertRaises(HTTPException) as conflict:
                        await network_control.run_benchmark(Response(), user=self.actor)
                    self.assertEqual(conflict.exception.status_code, 409)
                finally:
                    finish.set()
                    await first

        asyncio.run(check_parallel())
        self.assertEqual(sum(path == "/benchmark" for _, path, _, _ in self.calls), 1)
        self.assertEqual(len(self.client.get("/api/network/benchmarks").json()), 1)

    def test_benchmark_history_retains_only_latest_measurements(self):
        self.state, self.gateway_id = "connected", LAB
        with patch.object(network_control, "BENCHMARK_HISTORY_LIMIT", 2):
            for speed in (10, 20, 30):
                self.benchmark_data["upload_mbps"] = speed
                response = self.client.post("/api/network/benchmark")
                self.assertEqual(response.status_code, 201, response.text)
        history = self.client.get("/api/network/benchmarks").json()
        self.assertEqual([row["upload_mbps"] for row in history], [30, 20])
        self.assertEqual(self.client.get("/api/network/benchmarks?limit=1").json(), history[:1])


    def test_outage_permissions_and_fixed_inputs(self):
        url = "/api/network/lab/outage"
        self.configure_multi()
        self.enable_and_connect()
        for role in ("viewer", "operator"):
            self.actor = AuthUser(id=3, username=role, role=role)
            self.assertEqual(self.client.get(url).json(), self.outage)
            self.assertEqual(self.client.post(url, json={"gateway_id": LAB}).status_code, 403)
            self.assertEqual(self.client.post("/api/network/lab/restore", json={}).status_code, 403)
        self.actor = AuthUser(id=1, username="controller", role="admin")
        for body in ({}, {"gateway_id": "jp-01"}, {"gateway_id": LAB, "duration": 30},
                     {"gateway_id": LAB, "host": "localhost"}, {"gateway_id": LAB, "command": "stop"}):
            self.assertEqual(self.client.post(url, json=body).status_code, 422)
        self.assertEqual(self.client.post("/api/network/lab/restore", json={"gateway_id": LAB}).status_code, 422)
        self.assertFalse(any(method == "POST" and path.startswith("/lab/") for method, path, _, _ in self.calls))

    def test_outage_guards_active_tunnel_armed_policy_and_fresh_standby(self):
        self.configure_multi()
        url = "/api/network/lab/outage"
        data = {"gateway_id": LAB}
        self.assertEqual(self.client.post(url, json=data).status_code, 409)
        self.assertEqual(self.client.post("/api/network/connect", json=data).status_code, 200)
        self.assertEqual(self.client.post(url, json=data).status_code, 409)
        self.assertEqual(self.client.post("/api/network/recovery", json={"enabled": True}).status_code, 200)
        self.assertEqual(self.client.post(url, json={"gateway_id": "lab-02"}).status_code, 409)
        self.kill_switch = False
        self.assertEqual(self.client.post(url, json=data).status_code, 409)
        self.kill_switch = True
        self.peer_metrics["lab-02"]["healthy"] = False
        self.peer_metrics["lab-03"]["monitored_at"] = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
        self.assertEqual(self.client.post(url, json=data).status_code, 409)
        self.peer_metrics["lab-02"]["healthy"] = True
        async def hold_measurement():
            async with network_control.benchmark_lock:
                self.assertEqual(self.client.post(url, json=data).status_code, 409)
        asyncio.run(hold_measurement())
        self.assertFalse(any(path == "/lab/outage" for _, path, _, _ in self.calls))
        self.available = False
        self.assertEqual(self.client.post(url, json=data).status_code, 503)

    def test_outage_proxies_only_the_selected_peer_and_monitor_performs_failover(self):
        self.configure_multi()
        self.enable_and_connect({"latency": 1, "packet_loss": 0, "load": 0, "bandwidth": 0})
        url = "/api/network/lab/outage"
        start = self.client.post(url, json={"gateway_id": LAB})
        self.assertEqual(start.status_code, 200, start.text)
        self.assertEqual(start.headers["Cache-Control"], "no-store")
        self.assertTrue(start.json()["active"])
        self.assertEqual(self.client.get(url).json(), start.json())
        self.assertIn(("POST", "/lab/outage", {"gateway_id": LAB}, None), self.calls)
        self.assertFalse(any(path == "/reconnect" for _, path, _, _ in self.calls))
        self.assertEqual(self.failover_events(), [])
        self.assertEqual(self.client.post(url, json={"gateway_id": LAB}).status_code, 409)

        self.state = "error"
        self.peer_metrics[LAB]["healthy"] = False
        self.monitor_once()
        self.assertEqual(self.gateway_id, "lab-02")
        self.assertEqual(self.failover_events()[0]["outcome"], "success")
        self.assertEqual(self.client.post("/api/network/disconnect").status_code, 200)
        for _ in range(2):
            restored = self.client.post("/api/network/lab/restore", json={})
            self.assertEqual(restored.status_code, 200, restored.text)
            self.assertFalse(restored.json()["active"])
            self.assertEqual(restored.json(), self.client.get(url).json())
        self.assertIn(("POST", "/lab/restore", {}, None), self.calls)
        with self.sessions() as session:
            events = list(session.scalars(select(NetworkAuditEvent).where(
                NetworkAuditEvent.action.in_(["network.lab.outage", "network.lab.restore"]))))
            self.assertEqual([row.outcome for row in events], ["success", "failure", "success", "success"])
            self.assertEqual(events[0].subject, LAB)

    def test_outage_rejects_malformed_or_expired_agent_response(self):
        url = "/api/network/lab/outage"
        now = datetime.now(timezone.utc)
        for state in (
            {"active": True, "gateway_id": "jp-01", "started_at": now.isoformat(),
             "expires_at": (now + timedelta(seconds=60)).isoformat()},
            {"active": True, "gateway_id": LAB, "started_at": now.isoformat(),
             "expires_at": (now + timedelta(seconds=120)).isoformat()},
            {"active": True, "gateway_id": LAB, "started_at": (now - timedelta(seconds=61)).isoformat(),
             "expires_at": (now - timedelta(seconds=1)).isoformat()},
            {"active": True, "gateway_id": LAB, "started_at": None, "expires_at": None},
            {"active": False, "gateway_id": LAB, "started_at": None, "expires_at": None},
        ):
            with self.subTest(state=state):
                self.outage = state
                self.assertEqual(self.client.get(url).status_code, 502)
        self.available = False
        self.assertEqual(self.client.get(url).status_code, 503)
        self.assertEqual(self.client.post("/api/network/lab/restore", json={}).status_code, 503)


if __name__ == "__main__":
    unittest.main()
