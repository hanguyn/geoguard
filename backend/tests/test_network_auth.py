import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import time
from typing import Annotated
from unittest.mock import patch

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine, select, update
from sqlalchemy.orm import sessionmaker

from app import database, network_auth
from app.network_auth import AuthUser
from app.network_auth_models import NetworkAuthSession, NetworkAuditEvent, NetworkUser

PASSWORD = "long-example-admin-pass"
SECOND_PASSWORD = "strong-example-second-pass"
BASE = "/api/network/auth"


class NetworkAuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.engine = create_engine(URL.create("sqlite", database=str(Path(self.temp.name) / "auth.db")))
        self.addCleanup(self.engine.dispose)
        database.initialize_database(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        session_patch = patch.object(network_auth, "SessionLocal", self.Session)
        session_patch.start()
        self.addCleanup(session_patch.stop)
        self.reset_throttle()

        app = FastAPI()
        app.include_router(network_auth.router)

        @app.get("/access/user")
        def user(actor: Annotated[AuthUser, Depends(network_auth.require_user)]):
            return actor

        @app.get("/access/operator")
        def operator(actor: Annotated[AuthUser, Depends(network_auth.require_operator)]):
            return actor

        @app.get("/access/admin")
        def admin(actor: Annotated[AuthUser, Depends(network_auth.require_admin)]):
            return actor

        self.app = app
        self.client = TestClient(app, base_url="http://localhost")
        self.addCleanup(self.client.close)

    def reset_throttle(self):
        with network_auth._attempt_lock:
            network_auth._account_attempts.clear()
            network_auth._global_attempts.clear()

    def post(self, endpoint, **body):
        return self.client.post(BASE + endpoint, json=body)

    def headers(self, token):
        return {"Authorization": "Bearer " + token}

    def bootstrap(self, username="admin", password=PASSWORD):
        response = self.post("/bootstrap", username=username, password=password)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def login(self, username="admin", password=PASSWORD):
        response = self.post("/login", username=username, password=password)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def create_user(self, admin, username, role, password=SECOND_PASSWORD):
        response = self.client.post(BASE + "/users", headers=self.headers(admin["token"]),
                                    json={"username": username, "role": role, "password": password})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def update_user(self, admin, user_id, **body):
        return self.client.patch(f"{BASE}/users/{user_id}", headers=self.headers(admin["token"]), json=body)

    def test_bootstrap_status_and_login(self):
        self.assertEqual(self.client.get(BASE + "/status").json(), {"configured": False, "user": None})
        self.assertEqual(self.client.get("/access/user").status_code, 401)
        self.assertEqual(self.post("/bootstrap", username="admin", password="short").status_code, 422)
        admin = self.bootstrap("Admin")
        self.assertEqual(admin["user"], {"id": 1, "username": "admin", "role": "admin"})
        self.assertNotIn("password", str(admin))
        self.assertEqual(self.client.get(BASE + "/status", headers=self.headers(admin["token"])).json(),
                         {"configured": True, "user": admin["user"]})
        self.assertEqual(self.post("/bootstrap", username="other", password=SECOND_PASSWORD).status_code, 409)
        login = self.login("ADMIN")
        self.assertEqual(login["user"], admin["user"])
        self.assertNotEqual(login["token"], admin["token"])
        response = self.client.get(BASE + "/status", headers=self.headers(login["token"]))
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_bootstrap_rejects_remote_hostname_and_origin(self):
        credentials = {"username": "admin", "password": PASSWORD}
        response = self.client.post("http://external.example" + BASE + "/bootstrap", json=credentials)
        self.assertEqual(response.status_code, 403)
        response = self.client.post(BASE + "/bootstrap", json=credentials,
                                    headers={"Origin": "https://external.example"})
        self.assertEqual(response.status_code, 403)
        response = self.client.post(BASE + "/bootstrap", json=credentials,
                                    headers={"Origin": "http://127.0.0.1:5173"})
        self.assertEqual(response.status_code, 201)

    def test_simultaneous_bootstrap_creates_one_admin(self):
        def setup(username):
            with TestClient(self.app, base_url="http://localhost") as client:
                return client.post(BASE + "/bootstrap", json={"username": username, "password": PASSWORD}).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(setup, ("admin-a", "admin-b")))
        self.assertCountEqual(results, [201, 409])
        with self.Session() as session:
            users = session.scalars(select(NetworkUser)).all()
            self.assertEqual(len(users), 1)
            self.assertEqual(users[0].role, "admin")

    def test_rbac_and_audit(self):
        admin = self.bootstrap()
        operator = self.create_user(admin, "Operator", "operator")
        viewer = self.create_user(admin, "viewer", "viewer")
        operator_login = self.login("operator", SECOND_PASSWORD)
        viewer_login = self.login("viewer", SECOND_PASSWORD)
        for route, token, code in (
            ("user", admin["token"], 200), ("admin", admin["token"], 200),
            ("operator", operator_login["token"], 200), ("admin", operator_login["token"], 403),
            ("user", viewer_login["token"], 200), ("operator", viewer_login["token"], 403),
            ("admin", viewer_login["token"], 403),
        ):
            with self.subTest(route=route, code=code):
                self.assertEqual(self.client.get("/access/" + route, headers=self.headers(token)).status_code, code)
        self.assertEqual(self.client.get(BASE + "/users", headers=self.headers(viewer_login["token"])).status_code, 403)
        self.assertEqual(self.client.get(BASE + "/audit", headers=self.headers(operator_login["token"])).status_code, 403)

        network_auth.audit_event(network_auth.AuthUser(**operator_login["user"]), "network.gateway.connect", subject="lab-01")
        response = self.client.get(BASE + "/audit", headers=self.headers(admin["token"]))
        self.assertEqual(response.status_code, 200)
        rows = response.json()
        self.assertTrue(any(row["action"] == "network.gateway.connect" and row["subject"] == "lab-01" for row in rows))
        self.assertTrue(any(row["action"] == "auth.access" and row["outcome"] == "denied" for row in rows))
        self.assertTrue(any(row["actor_id"] == operator["id"] for row in rows))
        self.assertNotIn(PASSWORD, response.text)
        self.assertNotIn(SECOND_PASSWORD, response.text)
        self.assertNotIn(operator_login["token"], response.text)
        self.assertEqual(viewer["role"], "viewer")
        self.assertEqual(self.client.get(BASE + "/audit?limit=1", headers=self.headers(admin["token"])).json(),
                         rows[:1])
        match = self.client.get(BASE + "/users", headers=self.headers(admin["token"])).json()
        self.assertEqual(len(match), 3)
        self.assertEqual(set(match[0]), {"id", "username", "role", "active", "created_at"})

    def test_duplicate_user_and_role_validation(self):
        admin = self.bootstrap()
        response = self.client.post(BASE + "/users", headers=self.headers(admin["token"]),
                                    json={"username": "ADMIN", "password": SECOND_PASSWORD, "role": "viewer"})
        self.assertEqual(response.status_code, 409)
        response = self.client.post(BASE + "/users", headers=self.headers(admin["token"]),
                                    json={"username": "root", "password": SECOND_PASSWORD, "role": "root"})
        self.assertEqual(response.status_code, 422)

    def test_last_admin_role_and_activation_invariant(self):
        admin = self.bootstrap()
        self.assertEqual(self.update_user(admin, admin["user"]["id"], role="viewer").status_code, 409)
        self.assertEqual(self.update_user(admin, admin["user"]["id"], active=False).status_code, 409)
        other = self.create_user(admin, "other-admin", "admin")
        response = self.update_user(admin, admin["user"]["id"], role="viewer")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["role"], "viewer")
        self.assertEqual(self.client.get("/access/user", headers=self.headers(admin["token"])).status_code, 401)
        other_auth = self.login(other["username"], SECOND_PASSWORD)
        self.assertEqual(self.client.get("/access/admin", headers=self.headers(other_auth["token"])).status_code, 200)

    def test_role_update_deactivation_and_password_reset_revoke_sessions(self):
        admin = self.bootstrap()
        viewer = self.create_user(admin, "viewer", "viewer")
        initial = self.login("viewer", SECOND_PASSWORD)
        response = self.update_user(admin, viewer["id"], role="operator")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/access/user", headers=self.headers(initial["token"])).status_code, 401)
        updated = self.login("viewer", SECOND_PASSWORD)
        self.assertEqual(self.client.get("/access/operator", headers=self.headers(updated["token"])).status_code, 200)

        response = self.update_user(admin, viewer["id"], password=PASSWORD)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/access/user", headers=self.headers(updated["token"])).status_code, 401)
        self.assertEqual(self.post("/login", username="viewer", password=SECOND_PASSWORD).status_code, 401)
        with_new_password = self.login("viewer", PASSWORD)
        self.assertEqual(self.update_user(admin, viewer["id"], active=False).status_code, 200)
        self.assertEqual(self.client.get("/access/user", headers=self.headers(with_new_password["token"])).status_code, 401)
        self.assertEqual(self.post("/login", username="viewer", password=PASSWORD).status_code, 401)

    def test_password_and_token_storage_and_logout(self):
        admin = self.bootstrap()
        self.create_user(admin, "second", "viewer", password=PASSWORD)
        with self.Session() as session:
            users = session.scalars(select(NetworkUser).order_by(NetworkUser.id)).all()
            self.assertEqual(len(users[0].password_salt), 32)
            self.assertEqual(len(users[0].password_hash), 64)
            self.assertNotEqual(users[0].password_salt, users[1].password_salt)
            self.assertNotEqual(users[0].password_hash, users[1].password_hash)
            self.assertNotEqual(users[0].password_hash, PASSWORD)
            tokens = session.scalars(select(NetworkAuthSession)).all()
            self.assertEqual(len(tokens), 1)
            self.assertEqual(len(tokens[0].token_hash), 64)
            self.assertNotEqual(tokens[0].token_hash, admin["token"])

        response = self.client.post(BASE + "/logout", headers=self.headers(admin["token"]))
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.client.post(BASE + "/logout", headers=self.headers(admin["token"])).status_code, 204)
        self.assertEqual(self.client.get("/access/user", headers=self.headers(admin["token"])).status_code, 401)
        with self.Session() as session:
            self.assertEqual(session.scalars(select(NetworkAuthSession)).all(), [])
            events = session.scalars(select(NetworkAuditEvent)).all()
            self.assertTrue(any(event.action == "auth.logout" for event in events))

    def test_expired_session_invalid_tokens_and_missing_authorization(self):
        admin = self.bootstrap()
        with self.Session.begin() as session:
            session.execute(update(NetworkAuthSession).values(expires_at=int(time()) - 1))
        self.assertEqual(self.client.get("/access/user", headers=self.headers(admin["token"])).status_code, 401)
        self.assertEqual(self.client.get(BASE + "/status", headers=self.headers(admin["token"])).json()["user"], None)
        for token in ("", "invalid", "A" * 43, "非ASCII"):
            if token == "非ASCII":
                # TestClient's HTTP header encoding disallows these characters.
                continue
            self.assertEqual(self.client.get("/access/user", headers=self.headers(token)).status_code, 401)
        self.assertEqual(self.client.get("/access/operator").status_code, 401)

    def test_credential_validation_and_audit_redact_sensitive_input(self):
        # A missing username would normally cause validation to include the
        # entire request body, including its password.
        response = self.client.post(BASE + "/bootstrap", json={"password": PASSWORD})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn(PASSWORD, response.text)
        self.assertEqual(response.headers["Cache-Control"], "no-store")

        admin = self.bootstrap()
        actor = AuthUser(**admin["user"])
        for subject in ("198.51.100.5", admin["token"], "private key = secret"):
            network_auth.audit_event(actor, "network.redacted", subject=subject)
        response = self.client.get(BASE + "/audit", headers=self.headers(admin["token"]))
        events = [row for row in response.json() if row["action"] == "network.redacted"]
        self.assertEqual(len(events), 3)
        self.assertTrue(all(row["subject"] is None for row in events))
        self.assertNotIn("198.51.100.5", response.text)
        self.assertNotIn(admin["token"], response.text)
        self.assertNotIn("private key = secret", response.text)

    def test_throttle_and_failed_login_privacy(self):
        self.bootstrap()
        with patch.object(network_auth, "LOGIN_ACCOUNT_LIMIT", 2):
            for _ in range(2):
                response = self.post("/login", username="not-a-user", password=SECOND_PASSWORD)
                self.assertEqual(response.status_code, 401)
            blocked = self.post("/login", username="not-a-user", password=SECOND_PASSWORD)
            self.assertEqual(blocked.status_code, 429)
            self.assertEqual(blocked.headers["Retry-After"], "60")
        with self.Session() as session:
            events = session.scalars(select(NetworkAuditEvent).where(NetworkAuditEvent.action == "auth.login")).all()
            self.assertEqual(len(events), 2)
            self.assertTrue(all(event.actor_username is None and event.subject is None and
                                event.outcome == "failure" for event in events))


if __name__ == "__main__":
    unittest.main()
