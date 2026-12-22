import csv
import io
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine, text
from sqlalchemy.orm import sessionmaker

from app import database, main, results
from app.services import live_geoip, simulation

TARGET = {"latitude": 10.7546, "longitude": 106.683}
PROVIDER_PAYLOAD = {
    "success": True,
    "ip": "8.8.4.4",
    "city": "Sample Provider City",
    "region": "Sample Provider Region",
    "country": "Sample Provider Country",
    "latitude": 37.3860517,
    "longitude": -122.0838511,
    "connection": {"asn": 15169, "isp": "Sample ISP", "org": "Sample Organization"},
}


class LiveGeoIPAcceptanceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="geoguard-live-")
        self.addCleanup(directory.cleanup)
        self.engine = create_engine(URL.create("sqlite", database=str(Path(directory.name) / "test.db")))
        self.addCleanup(self.engine.dispose)
        sessions = sessionmaker(bind=self.engine)
        for override in [
            patch.object(main, "initialize_database", lambda: database.initialize_database(self.engine)),
            patch.object(main, "SessionLocal", sessions),
            patch.object(results, "SessionLocal", sessions),
            patch.object(simulation, "current_session", simulation.SimulationStatus()),
            patch.object(live_geoip, "live_profiles", live_geoip.LiveGeoIPStore()),
            patch.object(live_geoip, "LOOKUP_INTERVAL_SECONDS", 0),
        ]:
            override.start()
            self.addCleanup(override.stop)

        client = TestClient(main.app)
        self.client = client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)

    def mocked_lookup(self, response=None, error=None):
        with patch("app.services.live_geoip.httpx.AsyncClient") as factory:
            get = AsyncMock(side_effect=error) if error is not None else AsyncMock(return_value=response)
            factory.return_value.__aenter__.return_value.get = get
            actual = self.client.post("/api/geoip/live")
            if get.called:
                self.assertEqual(get.call_args.args, (live_geoip.PROVIDER_URL,))
                self.assertEqual(get.call_args.kwargs, {"params": {"fields": live_geoip.PROVIDER_FIELDS}})
            return actual, get.call_count

    def provider_response(self, payload=PROVIDER_PAYLOAD, status=200):
        request = httpx.Request("GET", live_geoip.PROVIDER_URL)
        return httpx.Response(status, request=request, json=payload)

    def lookup(self, payload=PROVIDER_PAYLOAD):
        response, count = self.mocked_lookup(self.provider_response(payload))
        self.assertEqual(count, 1)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def verify(self, profile_id, session_id):
        return self.client.post("/api/verify", json={
            "target": TARGET,
            "accuracy_m": 10,
            "session_id": session_id,
            "geoip_profile_id": profile_id,
        })

    def test_explicit_https_lookup_and_sample_api_stays_separate(self):
        lookup = self.lookup()
        self.assertEqual(set(lookup), {
            "profile", "public_ip", "city", "region", "country", "isp", "asn", "retrieved_at", "expires_at",
        })
        self.assertEqual(lookup["public_ip"], PROVIDER_PAYLOAD["ip"])
        self.assertEqual(lookup["city"], PROVIDER_PAYLOAD["city"])
        self.assertEqual(lookup["region"], PROVIDER_PAYLOAD["region"])
        self.assertEqual(lookup["country"], PROVIDER_PAYLOAD["country"])
        self.assertEqual(lookup["isp"], PROVIDER_PAYLOAD["connection"]["isp"])
        self.assertEqual(lookup["asn"], 15169)
        profile = lookup["profile"]
        self.assertTrue(profile["id"].startswith("live:"))
        self.assertNotIn(lookup["public_ip"], profile["id"])
        self.assertEqual(profile["label"], live_geoip.LIVE_LABEL)
        self.assertEqual(profile["coordinates"], {"latitude": 37.3860517, "longitude": -122.0838511})
        age = datetime.fromisoformat(lookup["expires_at"]) - datetime.fromisoformat(lookup["retrieved_at"])
        self.assertEqual(age.total_seconds(), live_geoip.LIVE_TTL_SECONDS)
        self.assertTrue(live_geoip.PROVIDER_URL.startswith("https://"))
        self.assertEqual(len(self.client.get("/api/geoip/profiles").json()), 3)
        self.assertEqual(self.client.get("/api/results").json(), [])

    def test_optional_provider_metadata_and_fresh_lookup(self):
        first = self.lookup()
        update = {
            "success": True, "ip": "2001:4860:4860:0:0:0:0:8888",
            "latitude": 52.52, "longitude": 13.405, "connection": {"org": "Fallback Organization"},
        }
        second = self.lookup(update)
        self.assertNotEqual(first["profile"]["id"], second["profile"]["id"])
        self.assertEqual(second["public_ip"], "2001:4860:4860::8888")
        self.assertEqual(second["isp"], "Fallback Organization")
        for field in ("city", "region", "country", "asn"):
            self.assertIsNone(second[field])

    def test_live_geoip_warning_independent_of_geofence_and_history_privacy(self):
        lookup = self.lookup()
        started = self.client.post("/api/simulation/start", json=TARGET).json()
        verified = self.verify(lookup["profile"]["id"], started["session_id"])
        self.assertEqual(verified.status_code, 201, verified.text)
        comparison = verified.json()
        self.assertEqual(comparison["status"], "Trong vùng")
        self.assertEqual(comparison["distance_m"], 0)
        self.assertIn(live_geoip.LIVE_LABEL, comparison["source_label"])
        self.assertIn("ngưỡng 50 km", comparison["geoip_warning"])

        no_geoip = self.verify("none", started["session_id"]).json()
        self.assertEqual(no_geoip["status"], comparison["status"])
        self.assertEqual(no_geoip["distance_m"], comparison["distance_m"])
        self.assertIsNone(no_geoip["geoip_warning"])

        export = self.client.get("/api/results/export-csv")
        self.assertTrue(export.content.startswith(b"\xef\xbb\xbf"))
        csv_text = export.content.decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(csv_text)))
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(len(row) == 8 for row in rows))
        history = self.client.get("/api/results")
        for secret in (
            lookup["public_ip"], lookup["city"], lookup["region"], lookup["isp"],
            str(PROVIDER_PAYLOAD["latitude"]), str(PROVIDER_PAYLOAD["longitude"]),
            lookup["profile"]["id"],
        ):
            self.assertNotIn(secret, history.text)
            self.assertNotIn(secret, csv_text)

        with self.engine.connect() as connection:
            stored = connection.execute(text("SELECT * FROM test_runs")).mappings().all()
        self.assertEqual(len(stored), 2)
        self.assertTrue(all(row["device_latitude"] is None and row["device_longitude"] is None
                            and row["target_latitude"] is None and row["target_longitude"] is None
                            for row in stored))
        for secret in (lookup["public_ip"], lookup["city"], str(PROVIDER_PAYLOAD["latitude"])):
            self.assertNotIn(secret, repr(stored))

    def test_expired_and_unknown_live_profile_ids_fail_without_saving(self):
        lookup = self.lookup()
        started = self.client.post("/api/simulation/start", json=TARGET).json()
        session_id = started["session_id"]
        expiry = datetime.fromisoformat(lookup["expires_at"])
        with patch.object(live_geoip, "datetime", wraps=datetime) as clock:
            clock.now.return_value = expiry
            expired = self.verify(lookup["profile"]["id"], session_id)
        self.assertEqual(expired.status_code, 409)
        self.assertIn("tra cứu lại", expired.json()["detail"])
        unknown = self.verify("live:unknown", session_id)
        self.assertEqual(unknown.status_code, 409)
        missing_sample = self.verify("unknown", session_id)
        self.assertEqual(missing_sample.status_code, 422)
        self.assertEqual(self.client.get("/api/results").json(), [])

    def test_live_cache_bounded(self):
        with patch.object(live_geoip, "LIVE_CACHE_LIMIT", 2):
            first, second, third = self.lookup(), self.lookup(), self.lookup()
        started = self.client.post("/api/simulation/start", json=TARGET).json()
        session_id = started["session_id"]
        self.assertEqual(self.verify(first["profile"]["id"], session_id).status_code, 409)
        self.assertEqual(self.verify(second["profile"]["id"], session_id).status_code, 201)
        self.assertEqual(self.verify(third["profile"]["id"], session_id).status_code, 201)

    def test_rate_limit_blocks_repeated_lookup_without_network_request(self):
        self.lookup()
        with patch.object(live_geoip, "LOOKUP_INTERVAL_SECONDS", 10):
            response, count = self.mocked_lookup(self.provider_response())
        self.assertEqual(count, 0)
        self.assertEqual(response.status_code, 429)
        self.assertIn("chờ", response.json()["detail"])

    def test_provider_network_and_malformed_data_errors(self):
        request = httpx.Request("GET", live_geoip.PROVIDER_URL)
        cases = [
            (self.provider_response(status=429), None, 429),
            (self.provider_response(status=500), None, 502),
            (None, httpx.ReadTimeout("slow", request=request), 504),
            (None, httpx.ConnectError("offline", request=request), 503),
            (httpx.Response(200, request=request, text="not JSON"), None, 502),
            (self.provider_response({"success": False, "message": "private provider error"}), None, 502),
            (self.provider_response([1, 2]), None, 502),
            (self.provider_response({**PROVIDER_PAYLOAD, "ip": "127.0.0.1"}), None, 502),
            (self.provider_response({**PROVIDER_PAYLOAD, "ip": "not-an-ip"}), None, 502),
            (self.provider_response({**PROVIDER_PAYLOAD, "latitude": None}), None, 502),
            (self.provider_response({**PROVIDER_PAYLOAD, "longitude": 181}), None, 502),
            (self.provider_response({**PROVIDER_PAYLOAD, "latitude": True}), None, 502),
            (self.provider_response({**PROVIDER_PAYLOAD, "latitude": "nan"}), None, 502),
        ]
        for response, error, status in cases:
            with self.subTest(response=response, error=error):
                actual, count = self.mocked_lookup(response, error)
                self.assertEqual(count, 1)
                self.assertEqual(actual.status_code, status, actual.text)
                self.assertIn("GeoIP", actual.json()["detail"])
                self.assertNotIn("private provider error", actual.text)
                self.assertNotIn(PROVIDER_PAYLOAD["ip"], actual.text)
        self.assertEqual(self.client.get("/api/results").json(), [])


if __name__ == "__main__":
    unittest.main()
