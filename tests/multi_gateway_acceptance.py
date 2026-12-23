"""Real multi-gateway acceptance against the dedicated, disposable Docker project."""

import os
import secrets
import subprocess
import time
from pathlib import Path

from network_smoke import API, await_disconnected, check


PROJECT = "geoguard-multi-qa"
REPO = Path(__file__).resolve().parents[1]
ORIGIN = "http://127.0.0.1:8081"
SERVICES = {"lab-01": "vpn-gateway", "lab-02": "vpn-gateway-02", "lab-03": "vpn-gateway-03"}
PROFILES = {"lab-01": (20, 0), "lab-02": (80, 2), "lab-03": (150, 5)}
LATENCY_WEIGHTS = {"latency": 1, "packet_loss": 0, "load": 0, "bandwidth": 0}
COMPOSE = ["docker", "compose", "-p", PROJECT, "-f", "compose.yaml",
           "-f", "compose.test.yaml", "-f", "compose.network.yaml"]


def compose(*args, allowed_failure=False):
    result = subprocess.run([*COMPOSE, *args], cwd=REPO, text=True, capture_output=True, timeout=60)
    if not allowed_failure:
        check(result.returncode == 0, f"Isolated Compose command failed: {args[0]}")
    return result


def wait_until(description, observe, predicate, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = observe()
        except (RuntimeError, OSError):
            time.sleep(2)
            continue
        if predicate(value):
            return value
        time.sleep(2)
    raise RuntimeError(f"Timed out waiting for {description}")


def isolated_setup():
    check(os.environ.get("GEOGUARD_MULTIGATEWAY_TEST") == "1",
          "Set GEOGUARD_MULTIGATEWAY_TEST=1 for the dedicated test project only.")
    os.environ.setdefault("GEOGUARD_LAB_UNDERLAY_PREFIX", "172.29.242")
    os.environ.setdefault("GEOGUARD_LAB_CONTROL_PREFIX", "172.29.243")
    check(compose("port", "frontend", "80").stdout.strip() == "127.0.0.1:8081",
          "Expected isolated test frontend at port 8081.")
    for service in (*SERVICES.values(), "vpn-agent", "backend"):
        container = compose("ps", "-q", service).stdout.strip()
        check(bool(container), f"Missing isolated service: {service}")
        label = subprocess.run(["docker", "inspect", "--format",
                                '{{ index .Config.Labels "com.docker.compose.project" }}', container],
                               text=True, capture_output=True, check=True, timeout=10).stdout.strip()
        check(label == PROJECT, "Refusing to operate on a different Docker project.")


def cleartext_backend_reachable():
    address = os.environ["GEOGUARD_LAB_CONTROL_PREFIX"] + ".10"
    return compose("exec", "-T", "vpn-agent", "curl", "--noproxy", "*", "-fsS",
                   "--max-time", "3", f"http://{address}:8000/health", allowed_failure=True).returncode == 0


def gateway_map(api):
    return {gateway["id"]: gateway for gateway in api.request("GET", "/gateways")}


def confirmed_connection(api, gateway):
    state = wait_until(f"verified connection to {gateway}", lambda: api.request("GET", "/status"),
                       lambda s: s["state"] == "connected" and s["gateway_id"] == gateway,
                       timeout=100)
    check(bool(state["handshake_at"]) and state["rx_bytes"] > 0 and state["tx_bytes"] > 0,
          "WireGuard handshake or real traffic counters missing.")
    check(state["checks"]["kill_switch_active"], "Kill switch absent from connected tunnel.")
    required = ("route", "tunnel_probe", "dns", "ipv6", "kill_switch")
    report = wait_until(f"security evidence for {gateway}", lambda: api.request("GET", "/security/verify"),
                        lambda value: value["gateway_id"] == gateway and value["available"] and
                        all(value["checks"].get(name, {}).get("status") == "pass" for name in required), timeout=30)
    check(report["checks"]["kill_switch"]["status"] == "pass", "Kill-switch evidence is missing.")
    check(not cleartext_backend_reachable(), "Cleartext bypass allowed while protection was active.")
    return state


def successful_event(api, source, target):
    return wait_until(f"recorded failover {source} -> {target}",
                      lambda: api.request("GET", "/failover/events"),
                      lambda items: any(item["source_gateway_id"] == source and item["target_gateway_id"] == target
                                        and item["outcome"] == "success" and item["duration_ms"] is not None
                                        for item in items), timeout=45)


def run():
    isolated_setup()
    api = API(ORIGIN)
    check(api.request("GET", "/auth/status")["configured"] is False, "Test DB must be fresh.")
    login = api.request("POST", "/auth/bootstrap", {"username": "multi-qa-admin",
                        "password": secrets.token_urlsafe(24)}, expected=201)
    api.token = login["token"]
    stopped = set()
    try:
        check(api.request("GET", "/status")["state"] == "disconnected", "Lab must start disconnected.")
        check(cleartext_backend_reachable(), "Could not establish cleartext baseline for kill switch checks.")
        observed = wait_until("fresh telemetry for all 3 gateways", lambda: gateway_map(api),
                              lambda entries: all(gid in entries and entries[gid]["available"]
                                                  and entries[gid]["metrics"]["latency_ms"] is not None
                                                  for gid in SERVICES))
        for gateway, (delay, loss) in PROFILES.items():
            metric = observed[gateway]["metrics"]
            check(metric["configured_delay_ms"] == delay and metric["configured_loss_pct"] == loss,
                  f"Configured netem profile absent for {gateway}.")
            print(f"{gateway}: observed latency {metric['latency_ms']:.2f} ms, packet loss {metric['packet_loss_pct']}%, configured {delay} ms / {loss}%", flush=True)
        recommendation = api.request("POST", "/routing/recommend", {"region": "LAB", "weights": LATENCY_WEIGHTS})
        check(recommendation["selected_gateway_id"] == "lab-01", "Latency-only ranking did not select fast gateway.")
        eligible = [candidate["gateway_id"] for candidate in recommendation["candidates"] if candidate["eligible"]]
        check(eligible[:3] == list(SERVICES), "Latency ranking of all candidates is incorrect.")
        print("PASS: three real gateway measurements and weighted ranking", flush=True)

        connected = api.request("POST", "/connect", {"gateway_id": "lab-01", "region": "LAB", "weights": LATENCY_WEIGHTS})
        check(connected["state"] == "connected", "Initial connection failed.")
        confirmed_connection(api, "lab-01")
        check(api.request("POST", "/recovery", {"enabled": True})["enabled"], "Automatic failover did not enable.")

        for source, target in (("lab-01", "lab-02"), ("lab-02", "lab-03")):
            started = time.monotonic()
            compose("stop", SERVICES[source])
            stopped.add(source)
            confirmed_connection(api, target)
            successful_event(api, source, target)
            print(f"PASS: real automatic failover {source} -> {target} ({time.monotonic() - started:.1f}s end-to-end)", flush=True)

        compose("stop", SERVICES["lab-03"])
        stopped.add("lab-03")
        failed = wait_until("protected error with all gateways unavailable", lambda: api.request("GET", "/status"),
                            lambda s: s["state"] == "error" and s["checks"].get("kill_switch_active"), timeout=90)
        check(failed["gateway_id"] == "lab-03", "Unexpected failed peer.")
        check(not cleartext_backend_reachable(), "Cleartext bypass permitted during full outage.")
        wait_until("no candidate recorded", lambda: api.request("GET", "/failover/events"),
                   lambda items: any(event["outcome"] == "no_candidate" for event in items), timeout=65)
        check(api.request("POST", "/routing/recommend", {"region": "LAB", "weights": LATENCY_WEIGHTS})["selected_gateway_id"] is None,
              "Routing returned a dead peer.")
        print("PASS: all gateways down, kill switch retained and route unavailable", flush=True)

        compose("start", SERVICES["lab-02"])
        stopped.remove("lab-02")
        confirmed_connection(api, "lab-02")
        successful_event(api, "lab-03", "lab-02")
        print("PASS: automatic recovery after a standby returns", flush=True)

        peers_history = wait_until("per-gateway persisted monitoring", lambda: api.request("GET", "/monitoring/gateways/history?limit=100"),
                                   lambda rows: set(SERVICES).issubset({row["gateway_id"] for row in rows}), timeout=45)
        check(any(row["metrics"].get("latency_ms") is not None for row in peers_history), "No observed history values.")
        before = api.request("GET", "/failover/events")
        compose("restart", "backend")
        wait_until("backend health and stored history", lambda: api.request("GET", "/failover/events"),
                   lambda rows: {event["id"] for event in before}.issubset({event["id"] for event in rows}), timeout=45)
        confirmed_connection(api, "lab-02")
        await_disconnected(api)
        check(api.request("GET", "/recovery")["enabled"] is False, "Explicit disconnect did not disarm recovery.")
        check(cleartext_backend_reachable(), "Disconnect did not restore baseline routing.")
        print("PASS: monitoring/event persistence, backend restart, disconnect and recovery disarm", flush=True)
    finally:
        for gateway in stopped:
            compose("start", SERVICES[gateway], allowed_failure=True)
        await_disconnected(api)
        api.request("POST", "/auth/logout", expected=204)


if __name__ == "__main__":
    run()
