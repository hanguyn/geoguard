"""Acceptance test for a freshly created, explicitly isolated GeoGuard Network Lab."""

import json
import os
import secrets
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


def check(condition: bool, description: str) -> None:
    if not condition:
        raise RuntimeError(description)


def test_origin() -> str:
    value = os.environ.get("GEOGUARD_NETWORK_SMOKE_URL", "").strip().rstrip("/")
    parsed = urlsplit(value)
    check(os.environ.get("GEOGUARD_NETWORK_SMOKE_ISOLATED") == "1",
          "Set GEOGUARD_NETWORK_SMOKE_ISOLATED=1 for a fresh isolated Docker test project.")
    check(
        parsed.scheme == "http"
        and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        and parsed.port is not None
        and parsed.port not in {80, 443, 5173, 8000, 8001, 8080}
        and not parsed.username and not parsed.password
        and not parsed.path and not parsed.query and not parsed.fragment,
        "Specify GEOGUARD_NETWORK_SMOKE_URL, e.g. http://localhost:8081. Main ports are not permitted.",
    )
    return value


class LocalOnlyRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class API:
    def __init__(self, origin: str):
        self.base = origin + "/api/network"
        self.token = None
        self.opener = build_opener(ProxyHandler({}), LocalOnlyRedirectHandler())

    def request(self, method: str, path: str, body=None, expected=200):
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        payload = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body).encode()
        req = Request(self.base + path, data=payload, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=35) as response:
                status = response.status
                data = response.read()
        except HTTPError as exc:
            status = exc.code
            data = exc.read()
        check(status == expected, f"{method} {path}: expected {expected}, received {status}")
        return json.loads(data) if data else None


def ready_gateway(api: API, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        gateways = api.request("GET", "/gateways")
        lab = next((entry for entry in gateways if entry["id"] == "lab-01"), None)
        if lab and lab["status"] == "healthy" and lab["available"]:
            return lab
        time.sleep(2)
    raise RuntimeError("lab-01 never reported fresh, healthy telemetry; check Docker services.")


def await_disconnected(api: API):
    last = None
    for _ in range(3):
        try:
            last = api.request("POST", "/disconnect")
            if last["state"] == "disconnected":
                return
        except RuntimeError:
            time.sleep(2)
    raise RuntimeError("Could not confirm a clean disconnect in the isolated lab.")


def run():
    origin = test_origin()
    username = os.environ.get("GEOGUARD_NETWORK_SMOKE_USERNAME", "")
    password = os.environ.get("GEOGUARD_NETWORK_SMOKE_PASSWORD", "")
    check(bool(username) and 15 <= len(password) <= 256,
          "Set GEOGUARD_NETWORK_SMOKE_USERNAME and GEOGUARD_NETWORK_SMOKE_PASSWORD.")

    api = API(origin)
    check(api.request("GET", "/auth/status") == {"configured": False, "user": None},
          "This database is not fresh. Create a separate test project.")
    api.request("GET", "/status", expected=401)

    login = api.request("POST", "/auth/bootstrap", {"username": username, "password": password}, expected=201)
    check(login["user"]["role"] == "admin" and bool(login["token"]), "Admin bootstrap failed.")
    api.token = login["token"]
    viewer = API(origin)
    operator = API(origin)
    may_be_connected = False
    try:
        check(api.request("GET", "/auth/status")["user"]["role"] == "admin", "Bearer session failed.")
        viewers_password = secrets.token_urlsafe(24)
        operators_password = secrets.token_urlsafe(24)
        api.request("POST", "/auth/users", {"username": "smoke-viewer", "password": viewers_password, "role": "viewer"}, 201)
        api.request("POST", "/auth/users", {"username": "smoke-operator", "password": operators_password, "role": "operator"}, 201)
        viewer.token = viewer.request("POST", "/auth/login", {"username": "smoke-viewer", "password": viewers_password})["token"]
        operator.token = operator.request("POST", "/auth/login", {"username": "smoke-operator", "password": operators_password})["token"]

        viewer.request("GET", "/status")
        viewer.request("POST", "/connect", {"region": "LAB"}, 403)
        viewer.request("POST", "/recovery", {"enabled": True}, 403)
        viewer.request("GET", "/security/verify", expected=403)
        operator.request("GET", "/auth/users", expected=403)
        print("PASS: authentication and role enforcement")

        lab = ready_gateway(api)
        check(lab["region"] == "LAB", "Unexpected local gateway region.")
        remote = api.request("POST", "/gateways", {
            "id": "jp-smoke-01", "label": "Tokyo test inventory", "region": "JP",
            "country_code": "JP", "city": "Tokyo", "latitude": 35.68, "longitude": 139.76,
        }, 201)
        check(remote["status"] == "planned" and not remote["available"], "Unprovisioned gateway was treated as active.")
        jp = api.request("POST", "/routing/recommend", {"region": "JP"})
        check(jp["selected_gateway_id"] is None, "Routing falsely selected a remote region.")
        operator.request("POST", "/connect", {"region": "JP"}, 409)
        recommendation = operator.request("POST", "/routing/recommend", {"region": "LAB"})
        check(recommendation["selected_gateway_id"] == "lab-01", "Routing failed to select the healthy lab peer.")
        print("PASS: gateway inventory and measured routing selection")

        prior = operator.request("GET", "/status")
        check(prior["state"] == "disconnected", "The isolated client was already in use.")
        check(not operator.request("GET", "/recovery")["enabled"], "Recovery should be disabled by default.")
        may_be_connected = True
        session = operator.request("POST", "/connect", {"gateway_id": "lab-01"})
        check(session["state"] == "connected" and session["gateway_id"] == "lab-01", "Agent did not confirm tunnel.")
        check(bool(session["handshake_at"]) and session["rx_bytes"] > 0 and session["tx_bytes"] > 0,
              "Handshake or actual transferred bytes were missing.")

        report = operator.request("GET", "/security/verify?public_ip=false")
        check(report["available"], "Agent security report unavailable.")
        for name in ("route", "tunnel_probe", "dns", "ipv6", "kill_switch"):
            check(report["checks"].get(name, {}).get("status") == "pass", f"Lab security evidence failed: {name}")
        check(report["checks"].get("webrtc", {}).get("status") == "unknown", "WebRTC scope was misreported.")
        if os.environ.get("GEOGUARD_NETWORK_SMOKE_PUBLIC_IP") == "1":
            observation = operator.request("GET", "/security/verify?public_ip=true")
            check(observation["checks"]["public_ip"]["status"] == "observed", "External Public IP lookup unavailable.")
            print("PASS: real Data Plane egress lookup (address omitted)")
        check(report["checks"].get("location", {}).get("status") == "unknown",
              "Location of a local lab peer was reported as a verified country.")
        print("PASS: real WireGuard handshake, traffic, route, DNS, IPv6 and kill switch")

        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            history = viewer.request("GET", "/monitoring/history?limit=100")
            if any(item["state"] == "connected" and item["gateway_id"] == "lab-01" and
                   item["metrics"]["monitored_at"] and item["metrics"]["probe_kind"] == "tunnel"
                   for item in history):
                break
            time.sleep(2)
        else:
            raise RuntimeError("No measured tunnel telemetry persisted in monitoring history.")
        print("PASS: independent persisted monitoring")

        policy = operator.request("POST", "/recovery", {"enabled": True})
        check(policy["enabled"] is True, "Agent did not enable recovery.")
        policy = operator.request("GET", "/recovery")
        check(policy["enabled"] is True, "Recovery state did not persist while active.")
        if os.environ.get("GEOGUARD_NETWORK_SMOKE_OUTAGE") == "1":
            input("Stop only vpn-gateway in the isolated project, then press Enter. ")
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                failed = operator.request("GET", "/status")
                if failed["state"] == "error":
                    break
                time.sleep(3)
            check(failed["state"] == "error", "Agent did not report gateway outage.")
            check(failed["checks"]["kill_switch_active"], "Kill switch was not retained during outage.")
            input("Restart the isolated vpn-gateway, then press Enter. ")
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                recovered = operator.request("GET", "/status")
                if recovered["state"] == "connected":
                    break
                time.sleep(3)
            check(recovered["state"] == "connected", "Agent did not recover its lab tunnel.")
            check(operator.request("GET", "/recovery")["attempts"] > 0, "No automatic recovery attempt observed.")
            print("PASS: opt-in automatic recovery after isolated gateway outage")
        await_disconnected(operator)
        may_be_connected = False
        check(not operator.request("GET", "/recovery")["enabled"], "Disconnect did not disarm automatic recovery.")
        sessions = api.request("GET", "/sessions")
        check(any(item["gateway_id"] == "lab-01" and item["ended_at"] for item in sessions),
              "Disconnected session was not recorded.")
        logs = api.request("GET", "/auth/audit")
        check(any(item["action"] == "network.connect" and item["outcome"] == "success" for item in logs),
              "Connect audit record missing.")
        check(any(item["action"] == "network.disconnect" and item["outcome"] == "success" for item in logs),
              "Disconnect audit record missing.")
        print("PASS: recovery policy, disconnect, session history and audit")
    finally:
        if may_be_connected and operator.token:
            await_disconnected(operator)
        for client in (viewer, operator, api):
            if client.token:
                client.request("POST", "/auth/logout", expected=204)


if __name__ == "__main__":
    run()
