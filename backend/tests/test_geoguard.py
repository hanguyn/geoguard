import csv
import io
import math
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine, text
from sqlalchemy.orm import sessionmaker

from app import database, main, results
from app.schemas import Coordinates, GeoIPProfile
from app.services import simulation
from app.services.analyzer import EARTH_RADIUS_M, geoip_warning, haversine_m
from app.services.verifier import RADIUS_M, TTL_SECONDS, assess


INSIDE = "Trong vùng"
OUTSIDE = "Ngoài vùng"
UNCERTAIN = "Cần xác minh"
TARGET = {"latitude": 10.7546, "longitude": 106.683}
HANOI = {"latitude": 21.0285, "longitude": 105.8542}
CSV_HEADERS = [
    "Mã ca thử",
    "Nguồn dữ liệu có nhãn",
    "Thời gian",
    "Khoảng cách d (m)",
    "Sai số giả định a (m)",
    "Kết quả xét vùng",
    "Cảnh báo GeoIP",
    "Giải thích",
]


def point_north_of(target: dict, meters: float) -> dict:
    return {
        "latitude": target["latitude"] + math.degrees(meters / EARTH_RADIUS_M),
        "longitude": target["longitude"],
    }


class GeofenceRulesTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.target = Coordinates(latitude=0, longitude=0)

    def evaluate(self, distance, accuracy, observed_at):
        device = Coordinates.model_validate(point_north_of(self.target.model_dump(), distance))
        return assess(device, self.target, accuracy, observed_at, self.now)

    def test_haversine_reference_distance_symmetry_and_identity(self):
        origin = Coordinates(latitude=0, longitude=0)
        one_degree = Coordinates(latitude=0, longitude=1)
        distance = haversine_m(origin, one_degree)
        self.assertAlmostEqual(distance, 111194.9266, places=3)
        self.assertEqual(distance, haversine_m(one_degree, origin))
        self.assertEqual(haversine_m(origin, origin), 0)

    def test_three_demo_cases(self):
        for distance, status in [(30, INSIDE), (95, UNCERTAIN), (180, OUTSIDE)]:
            with self.subTest(distance=distance):
                evaluation, reason = self.evaluate(distance, 10, self.now)
                self.assertAlmostEqual(evaluation.distance_m, distance, places=6)
                self.assertEqual(evaluation.radius_m, RADIUS_M)
                self.assertEqual(evaluation.status, status)
                self.assertIn("d =", reason)

    def test_uncertainty_interval_boundaries(self):
        # Derive the accuracy from the measured d to test exact floating-point boundaries.
        device = Coordinates.model_validate(point_north_of(self.target.model_dump(), 90))
        distance = haversine_m(device, self.target)
        evaluation, _ = assess(device, self.target, RADIUS_M - distance, self.now, self.now)
        self.assertEqual(evaluation.status, INSIDE)  # d + a = R

        device = Coordinates.model_validate(point_north_of(self.target.model_dump(), 110))
        distance = haversine_m(device, self.target)
        evaluation, _ = assess(device, self.target, distance - RADIUS_M, self.now, self.now)
        self.assertEqual(evaluation.status, UNCERTAIN)  # d - a = R
        evaluation, _ = assess(device, self.target, distance - RADIUS_M - 0.001, self.now, self.now)
        self.assertEqual(evaluation.status, OUTSIDE)  # d - a > R

    def test_accuracy_missing_and_zero(self):
        evaluation, reason = self.evaluate(30, None, self.now)
        self.assertEqual(evaluation.status, UNCERTAIN)
        self.assertIn("Thiếu sai số", reason)
        evaluation, _ = self.evaluate(30, 0, self.now)
        self.assertEqual(evaluation.status, INSIDE)

    def test_ttl_boundaries_and_invalid_observation_times(self):
        evaluation, _ = self.evaluate(30, 10, self.now - timedelta(seconds=TTL_SECONDS))
        self.assertEqual(evaluation.status, INSIDE)
        evaluation, reason = self.evaluate(
            30, 10, self.now - timedelta(seconds=TTL_SECONDS, microseconds=1),
        )
        self.assertEqual(evaluation.status, UNCERTAIN)
        self.assertIn("vượt TTL", reason)
        for observed_at, expected_reason in [
            (None, "Thiếu thời điểm"),
            (self.now + timedelta(seconds=1), "tương lai"),
        ]:
            with self.subTest(observed_at=observed_at):
                evaluation, reason = self.evaluate(30, 10, observed_at)
                self.assertEqual(evaluation.status, UNCERTAIN)
                self.assertIn(expected_reason, reason)

    def test_geoip_threshold_and_disabled_profile(self):
        for distance, warning_expected in [(49999, False), (50001, True)]:
            profile = GeoIPProfile(
                id="test",
                label="GeoIP mẫu kiểm thử",
                coordinates=Coordinates.model_validate(point_north_of(self.target.model_dump(), distance)),
            )
            with self.subTest(distance=distance):
                self.assertEqual(bool(geoip_warning(self.target, profile)), warning_expected)
        profile = GeoIPProfile(id="none", label="Không dùng GeoIP", coordinates=None)
        self.assertIsNone(geoip_warning(self.target, profile))


class ApiAcceptanceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="geoguard-tests-")
        self.addCleanup(directory.cleanup)
        self.engine = create_engine(URL.create("sqlite", database=str(Path(directory.name) / "test.db")))
        self.addCleanup(self.engine.dispose)
        sessions = sessionmaker(bind=self.engine)
        patches = [
            patch.object(main, "initialize_database", lambda: database.initialize_database(self.engine)),
            patch.object(main, "SessionLocal", sessions),
            patch.object(results, "SessionLocal", sessions),
            patch.object(simulation, "current_session", simulation.SimulationStatus()),
        ]
        for override in patches:
            override.start()
            self.addCleanup(override.stop)
        client = TestClient(main.app)
        self.client = client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)

    def start(self, point):
        response = self.client.post("/api/simulation/start", json=point)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def verify(self, session_id=None, **kwargs):
        payload = {"target": TARGET, "accuracy_m": 10, **kwargs}
        if session_id is not None:
            payload["session_id"] = session_id
        response = self.client.post("/api/verify", json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def history(self):
        response = self.client.get("/api/results")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_tc01_changing_location_replaces_old_session(self):
        previous = self.start(HANOI)
        outside = self.verify(previous["session_id"])
        self.assertEqual(outside["status"], OUTSIDE)
        current = self.start(TARGET)
        self.assertNotEqual(current["session_id"], previous["session_id"])
        self.assertEqual(self.client.get("/api/simulation/status").json()["coordinates"], TARGET)
        actual = self.verify(current["session_id"])
        self.assertEqual(actual["status"], INSIDE)
        self.assertEqual(actual["distance_m"], 0)
        response = self.client.post("/api/verify", json={"target": TARGET, "session_id": previous["session_id"]})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(len(self.history()), 2)

    def test_tc02_tc03_tc04_three_classifications_with_correct_distance(self):
        for distance, status in [(30, INSIDE), (180, OUTSIDE), (95, UNCERTAIN)]:
            with self.subTest(distance=distance):
                started = self.start(point_north_of(TARGET, distance))
                result = self.verify(started["session_id"])
                self.assertEqual(result["status"], status)
                self.assertAlmostEqual(result["distance_m"], distance, places=5)

    def test_tc05_waiting_for_new_real_position(self):
        status = self.client.get("/api/simulation/status").json()
        self.assertFalse(status["active"])
        self.assertIsNone(status["coordinates"])
        self.assertEqual(status["source"], "waiting")
        response = self.client.post("/api/verify", json={"target": TARGET, "accuracy_m": 10})
        self.assertEqual(response.status_code, 409)
        self.assertIn("chờ vị trí mới", response.json()["detail"])
        self.assertEqual(self.history(), [])

    def test_tc06_independent_geoip_warning_and_profile_coordinates(self):
        response = self.client.get("/api/geoip/profiles")
        self.assertEqual(response.status_code, 200)
        profiles = {profile["id"]: profile for profile in response.json()}
        self.assertEqual(set(profiles), {"none", "hanoi-vnpt", "hcm-viettel"})
        self.assertIsNone(profiles["none"]["coordinates"])
        self.assertEqual(profiles["hanoi-vnpt"]["coordinates"], HANOI)
        self.assertEqual(profiles["hcm-viettel"]["coordinates"], TARGET)
        for profile in profiles.values():
            self.assertEqual(set(profile), {"id", "label", "coordinates"})

        started = self.start(TARGET)
        far = self.verify(started["session_id"], geoip_profile_id="hanoi-vnpt")
        near = self.verify(started["session_id"], geoip_profile_id="hcm-viettel")
        off = self.verify(started["session_id"])
        for result in (far, near, off):
            self.assertEqual(result["status"], INSIDE)
            self.assertEqual(result["distance_m"], 0)
        self.assertIn("ngưỡng 50 km", far["geoip_warning"])
        self.assertIsNone(near["geoip_warning"])
        self.assertIsNone(off["geoip_warning"])

    def test_tc07_stop_clears_session_and_restores_real_position(self):
        started = self.start(HANOI)
        self.assertEqual(started["coordinates"], HANOI)
        self.assertTrue(started["active"])
        self.assertIsNotNone(started["started_at"])
        self.assertEqual(self.verify(started["session_id"])["status"], OUTSIDE)

        stopped = self.client.post("/api/simulation/stop").json()
        self.assertEqual(stopped, self.client.get("/api/simulation/status").json())
        self.assertFalse(stopped["active"])
        self.assertIsNone(stopped["coordinates"])
        self.assertIsNone(stopped["session_id"])
        response = self.client.post("/api/verify", json={"target": TARGET, "session_id": started["session_id"]})
        self.assertEqual(response.status_code, 409)
        real = self.verify(device=TARGET, observed_at=datetime.now(timezone.utc).isoformat())
        self.assertEqual(real["status"], INSIDE)
        self.assertIn("Thiết bị thật", real["source_label"])

    def test_tc08_geocode_network_failure_keeps_saved_history(self):
        result = self.verify(device=TARGET, observed_at=datetime.now(timezone.utc).isoformat())
        request = httpx.Request("GET", "https://nominatim.openstreetmap.org/search")
        with patch("app.services.geocoder.httpx.AsyncClient") as client:
            client.return_value.__aenter__.return_value.get = AsyncMock(
                side_effect=httpx.ConnectError("offline", request=request)
            )
            response = self.client.get("/api/geocode", params={"q": "TP.HCM"})
        self.assertEqual(response.status_code, 503)
        self.assertIn("kiểm tra mạng", response.json()["detail"])
        self.assertEqual(self.history(), [result])

    def test_geocode_address_normalization_and_upstream_responses(self):
        self.assertEqual(self.client.get("/api/geocode", params={"q": "   "}).status_code, 400)
        url = "https://nominatim.openstreetmap.org/search"
        request = httpx.Request("GET", url)
        payload = [{"display_name": "TP.HCM", "lat": "10.7546", "lon": "106.6830"}]
        cases = [
            (httpx.Response(200, json=payload, request=request), 200),
            (httpx.Response(200, json=[], request=request), 404),
            (httpx.Response(200, json=[{"unexpected": True}], request=request), 502),
            (httpx.Response(500, request=request), 502),
            (httpx.ReadTimeout("slow", request=request), 504),
        ]
        for response_or_error, expected_status in cases:
            with self.subTest(response=response_or_error):
                with patch("app.services.geocoder.httpx.AsyncClient") as client:
                    client_instance = client.return_value.__aenter__.return_value
                    if isinstance(response_or_error, Exception):
                        get = AsyncMock(side_effect=response_or_error)
                    else:
                        get = AsyncMock(return_value=response_or_error)
                    client_instance.get = get
                    response = self.client.get("/api/geocode", params={"q": "  TP.HCM  "})
                self.assertEqual(response.status_code, expected_status)
                self.assertEqual(get.call_args.args[0], url)
                self.assertEqual(get.call_args.kwargs["params"]["q"], "TP.HCM")
                if expected_status == 200:
                    self.assertEqual(response.json(), [{"display_name": "TP.HCM", "lat": 10.7546, "lon": 106.683}])

    def test_expired_simulation_and_missing_accuracy_are_persisted(self):
        started = self.start(TARGET)
        simulation.current_session = simulation.current_session.model_copy(update={
            "started_at": datetime.now(timezone.utc) - timedelta(seconds=61),
        })
        stale = self.verify(started["session_id"])
        self.assertEqual(stale["status"], UNCERTAIN)
        self.assertIn("vượt TTL", stale["reason"])

        started = self.start(TARGET)
        missing = self.verify(started["session_id"], accuracy_m=None)
        self.assertIsNone(missing["accuracy_m"])
        self.assertEqual(missing["status"], UNCERTAIN)
        self.assertIn("Thiếu sai số", missing["reason"])
        self.assertEqual(self.history(), [missing, stale])

    def test_invalid_requests_are_not_recorded(self):
        for payload in [
            {"target": {"latitude": 91, "longitude": 0}},
            {"target": TARGET, "accuracy_m": -1},
            {"target": TARGET, "geoip_profile_id": "missing"},
            {"target": TARGET, "session_id": str(uuid4())},
            {"target": TARGET, "observed_at": "2026-01-01T00:00:00"},
        ]:
            with self.subTest(payload=payload):
                response = self.client.post("/api/verify", json=payload)
                self.assertIn(response.status_code, (409, 422))
        self.assertEqual(self.history(), [])

    def test_history_csv_privacy_and_persistence(self):
        real = {"latitude": 10.12345678, "longitude": 106.98765432}
        verified = self.verify(device=real, observed_at=datetime.now(timezone.utc).isoformat())
        legacy = self.client.post("/evaluate", json={"target": TARGET, "device": real, "accuracy_m": 10})
        self.assertEqual(legacy.status_code, 200)
        before = self.history()
        self.assertEqual(len(before), 2)
        self.assertEqual(before[1], verified)
        self.assertNotIn("coordinates", verified)

        with self.engine.connect() as connection:
            rows = connection.execute(text(
                "SELECT device_latitude, device_longitude, target_latitude, target_longitude FROM test_runs"
            )).fetchall()
        self.assertEqual([tuple(row) for row in rows], [(None, None, None, None)] * 2)

        # A second application lifespan must keep records and migration must be idempotent.
        with TestClient(main.app) as restarted:
            self.assertEqual(restarted.get("/api/results").json(), before)
            response = restarted.get("/api/results/export-csv")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-disposition"], 'attachment; filename="geoguard-results.csv"')
        self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"))
        decoded = response.content.decode("utf-8-sig")
        csv_rows = list(csv.reader(io.StringIO(decoded)))
        self.assertEqual(csv_rows[0], CSV_HEADERS)
        self.assertEqual(len(csv_rows), 3)
        self.assertTrue(all(len(row) == 8 for row in csv_rows))
        self.assertNotIn(str(real["latitude"]), decoded)
        self.assertNotIn(str(real["longitude"]), decoded)
        self.assertNotIn(str(TARGET["latitude"]), decoded)
        self.assertNotIn(str(TARGET["longitude"]), decoded)
        self.assertNotIn("IP thô", decoded)

        response = self.client.delete("/api/results")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.history(), [])
        empty_export = self.client.get("/api/results/export-csv").content.decode("utf-8-sig")
        self.assertEqual(list(csv.reader(io.StringIO(empty_export))), [CSV_HEADERS])


class DatabaseMigrationTests(unittest.TestCase):
    def test_old_schema_is_migrated_without_losing_data(self):
        with tempfile.TemporaryDirectory(prefix="geoguard-legacy-") as directory:
            engine = create_engine(URL.create("sqlite", database=str(Path(directory) / "legacy.db")))
            try:
                with engine.begin() as connection:
                    connection.exec_driver_sql("""
                        CREATE TABLE test_runs (
                            id INTEGER PRIMARY KEY,
                            created_at DATETIME NOT NULL,
                            device_latitude FLOAT NOT NULL,
                            device_longitude FLOAT NOT NULL,
                            target_latitude FLOAT NOT NULL,
                            target_longitude FLOAT NOT NULL,
                            accuracy_m FLOAT NOT NULL,
                            distance_m FLOAT NOT NULL,
                            status VARCHAR NOT NULL
                        )
                    """)
                    connection.exec_driver_sql(
                        "INSERT INTO test_runs VALUES (7, ?, ?, ?, ?, ?, ?, ?, ?)",
                        ("2026-01-01 00:00:00", 10.12, 106.34, 10.56, 106.78, 10, 50, INSIDE),
                    )
                database.initialize_database(engine)
                database.initialize_database(engine)
                with engine.connect() as connection:
                    rows = connection.execute(text(
                        "SELECT id, distance_m, accuracy_m, status, source_label, reason, device_latitude FROM test_runs"
                    )).mappings().all()
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["id"], 7)
                self.assertEqual(rows[0]["status"], INSIDE)
                self.assertEqual(rows[0]["distance_m"], 50)
                self.assertTrue(rows[0]["source_label"])
                self.assertTrue(rows[0]["reason"])
                self.assertEqual(rows[0]["device_latitude"], 10.12)
            finally:
                engine.dispose()


if __name__ == "__main__":
    unittest.main()
