import asyncio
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
from app.network_control_models import NetworkGateway, NetworkMonitoringSnapshot
from app.network_control_schemas import GatewayMetrics, NetworkStatus


class NetworkMonitoringTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="geoguard-monitoring-")
        self.addCleanup(directory.cleanup)
        self.engine = create_engine(URL.create("sqlite", database=str(Path(directory.name) / "test.db")))
        self.addCleanup(self.engine.dispose)
        database.initialize_database(self.engine)
        self.sessions = sessionmaker(bind=self.engine)
        for module in (network_control, network_auth):
            override = patch.object(module, "SessionLocal", self.sessions)
            override.start()
            self.addCleanup(override.stop)
        self.app = FastAPI()
        self.app.include_router(network_control.router)
        self.app.dependency_overrides[require_user] = lambda: AuthUser(id=1, username="user", role="admin")
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def observed(self, **metrics):
        return NetworkStatus(
            state="connected", available=True, gateway_id="lab-01", configured_gateway_ids=["lab-01"],
            metrics=GatewayMetrics(**{
                "gateway_id": "lab-01", "latency_ms": 25, "packet_loss_pct": 0,
                "monitored_at": datetime.now(timezone.utc), "probe_kind": "tunnel", **metrics,
            }),
            reason="sensitive diagnostic 203.0.113.8", checks={"public_ip": "203.0.113.8"},
        )

    def history(self, limit=100):
        result = self.client.get("/api/network/monitoring/history", params={"limit": limit})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def test_records_observations_without_repeated_samples_or_sensitive_fields(self):
        measured = self.observed(cpu_scope="203.0.113.8", memory_scope="agent")
        network_control.record_monitoring_snapshot(measured)
        network_control.record_monitoring_snapshot(measured)
        unavailable = NetworkStatus(state="unavailable", available=False, metrics=measured.metrics)
        network_control.record_monitoring_snapshot(unavailable)
        network_control.record_monitoring_snapshot(unavailable)
        history = self.history()
        self.assertEqual([entry["state"] for entry in history], ["unavailable", "connected"])
        self.assertTrue(all(value is None for value in history[0]["metrics"].values()))
        self.assertIsNone(history[0]["gateway_id"])
        self.assertEqual(history[1]["metrics"]["latency_ms"], 25)
        self.assertEqual(history[1]["metrics"]["memory_scope"], "agent")
        self.assertIsNone(history[1]["metrics"]["cpu_scope"])
        with self.sessions() as session:
            records = list(session.scalars(select(NetworkMonitoringSnapshot)))
            self.assertEqual(len(records), 2)
            self.assertNotIn("203.0.113.8", str([entry.metrics for entry in records]))
        self.app.dependency_overrides.clear()
        self.assertEqual(self.client.get("/api/network/monitoring/history").status_code, 401)

    def test_prunes_oldest_and_drops_stale_metrics(self):
        with patch.object(network_control, "MONITOR_HISTORY_LIMIT", 3):
            for index in range(4):
                network_control.record_monitoring_snapshot(self.observed(latency_ms=index))
            network_control.record_monitoring_snapshot(self.observed(
                monitored_at=datetime.now(timezone.utc) - timedelta(minutes=10),
            ))
        history = self.history()
        self.assertEqual(len(history), 3)
        self.assertEqual([entry["metrics"]["latency_ms"] for entry in history], [None, 3, 2])
        self.assertEqual(len(self.history(limit=1)), 1)
        self.assertEqual(self.client.get("/api/network/monitoring/history?limit=0").status_code, 422)

    def test_background_monitor_retries_and_reconciles_without_browser(self):
        async def run():
            observed = self.observed()
            finished = asyncio.Event()
            observations = iter((RuntimeError("temporary failure"), observed,
                                 NetworkStatus(available=False, state="unavailable"),
                                 NetworkStatus(available=True, state="disconnected")))

            async def observe():
                try:
                    result = next(observations)
                except StopIteration:
                    finished.set()
                    return NetworkStatus(available=True, state="disconnected")
                if isinstance(result, Exception):
                    raise result
                return result

            with (patch.object(network_control, "observe_status", observe),
                  patch.object(network_control, "MONITOR_INTERVAL_SECONDS", 0.001),
                  patch.object(network_control, "session_lock", asyncio.Lock())):
                task = asyncio.create_task(network_control.monitor_network())
                try:
                    await asyncio.wait_for(finished.wait(), timeout=2)
                finally:
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task

        asyncio.run(run())
        self.assertEqual([item["state"] for item in self.history()], ["disconnected", "unavailable", "connected"])
        sessions = self.client.get("/api/network/sessions").json()
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["state"], "disconnected")
        self.assertIsNotNone(sessions[0]["ended_at"])

    def test_location_verification_uses_explicit_country_observation(self):
        with self.sessions.begin() as session:
            session.add(NetworkGateway(id="jp-01", label="Tokyo", region="JP", country_code="JP"))

        payload = {
            "state": "connected", "gateway_id": "jp-01", "checked_at": datetime.now(timezone.utc).isoformat(),
            "route": {"status": "pass"}, "public_ip": {"status": "observed", "country_code": "jp"},
        }

        async def request(*args, **kwargs):
            return payload

        def verify(explicit=True):
            response = self.client.get("/api/network/security/verify", params={"public_ip": explicit})
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()["checks"]["location"]

        with patch.object(network_control, "agent_request", request):
            self.assertEqual(verify()["status"], "pass")
            self.assertEqual(verify(False)["status"], "unknown")
            payload["public_ip"]["country_code"] = "VN"
            result = verify()
            self.assertEqual(result["status"], "fail")
            self.assertEqual(result["expected_country_code"], "JP")
            self.assertEqual(result["observed_country_code"], "VN")
            payload["public_ip"]["country_code"] = None
            self.assertEqual(verify()["status"], "unknown")
            payload["gateway_id"] = "lab-01"
            self.assertIn("Docker lab", verify()["detail"])
            payload["state"] = "disconnected"
            payload["gateway_id"] = "jp-01"
            payload["public_ip"]["country_code"] = "JP"
            self.assertEqual(verify()["status"], "unknown")


if __name__ == "__main__":
    unittest.main()
