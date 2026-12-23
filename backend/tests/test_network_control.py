import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine, select
from sqlalchemy.orm import sessionmaker

from app import database, network_auth, network_control
from app.network_auth import AuthUser, require_user
from app.network_auth_models import NetworkAuditEvent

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
        self.app.dependency_overrides[require_user] = lambda: self.actor
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

        self.state = "disconnected"
        self.gateway_id = None
        self.configured_gateway_ids = [LAB]
        self.available = True
        self.agent_error = None
        self.recovery_enabled = False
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
        }

    async def fake_agent(self, method, path, body=None, params=None):
        self.calls.append((method, path, body, params))
        if not self.available:
            raise network_control.AgentError("Không kết nối được VPN agent.")
        if path == "/status":
            return self.agent_status()
        if path == "/metrics":
            return self.metrics
        if path in ("/connect", "/reconnect"):
            self.state = "connected" if not self.agent_error else "error"
            self.gateway_id = body["gateway_id"]
            return self.agent_status()
        if path == "/disconnect":
            self.state = "disconnected"
            self.gateway_id = None
            return self.agent_status()
        if path == "/recovery":
            if method == "POST":
                self.recovery_enabled = body["enabled"]
            return {"enabled": self.recovery_enabled, "attempts": 0, "last_attempt_at": None}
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
        self.assertEqual(len(gateways), 1)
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
        self.assertEqual([entry["id"] for entry in stored], ["jp-01", LAB])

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
        self.assertEqual(self.register(LAB).status_code, 422)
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
        self.assertFalse(unavailable["available"])
        self.assertIsNone(unavailable["enabled"])


if __name__ == "__main__":
    unittest.main()
