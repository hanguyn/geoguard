"""Internal controller for the dedicated GeoGuard Linux client namespace.

Only the provisioned lab peer is accepted. No commands, endpoints, or WireGuard
configuration are supplied by HTTP callers. Keys remain on read-only volumes.
"""
import hmac
import ipaddress
import json
import math
import os
import re
import subprocess
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

GATEWAY_ID = "lab-01"
INTERFACE = "geoguard0"
GATEWAY_TUNNEL = "10.66.77.1"
CLIENT_TUNNEL = "10.66.77.2"
GATEWAY_IP = str(ipaddress.IPv4Address(os.environ["GEOGUARD_GATEWAY_IP"]))
UNDERLAY_IP = str(ipaddress.IPv4Address(os.environ["GEOGUARD_UNDERLAY_IP"]))
CONTROL_IP = str(ipaddress.IPv4Address(os.environ["GEOGUARD_CONTROL_IP"]))
CONTROL_SUBNET = str(ipaddress.IPv4Network(os.environ["GEOGUARD_CONTROL_SUBNET"]))
ROUTE_TABLE = "51820"
KILL_CHAIN = "GEOGUARD_KS"
OPERATION_WAIT_SECONDS = 6
RESOLV_CONF = Path("/etc/resolv.conf")
ORIGINAL_DNS = Path("/run/geoguard-original-resolv.conf")
TUNNEL_DNS = f"nameserver {GATEWAY_TUNNEL}\noptions timeout:2 attempts:1\n"
TOKEN = os.environ.get("GEOGUARD_AGENT_TOKEN") or Path(
    os.environ["GEOGUARD_AGENT_TOKEN_FILE"]
).read_text().strip()
if len(TOKEN) < 32:
    raise RuntimeError("Internal agent token missing or too short")

RULES = [
    ["-d", "127.0.0.11", "-j", "REJECT"],  # Block Docker's embedded resolver.
    ["-o", "lo", "-j", "ACCEPT"],
    ["-o", INTERFACE, "-j", "ACCEPT"],
    ["-d", CONTROL_SUBNET, "-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT"],
    ["-d", GATEWAY_IP, "-p", "udp", "--dport", "51820", "-j", "ACCEPT"],
    # Known local gateway liveness only. No public-network bypass.
    ["-d", GATEWAY_IP, "-p", "icmp", "--icmp-type", "echo-request", "-j", "ACCEPT"],
    ["-j", "REJECT"],
]
POLICY_RULES = [
    ["pref", "110", "to", CONTROL_SUBNET, "lookup", "main"],
    ["pref", "111", "to", GATEWAY_IP + "/32", "lookup", "main"],
    ["pref", "200", "lookup", ROUTE_TABLE],
]


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def run(*args, timeout=3, check=True):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=check)


def iptables(*args, check=True):
    return run("iptables", "-w", "2", *args, check=check)


def ensure_original_dns():
    if not ORIGINAL_DNS.exists():
        ORIGINAL_DNS.write_bytes(RESOLV_CONF.read_bytes())
        ORIGINAL_DNS.chmod(0o600)


def set_dns(value):
    # The resolver is a container-private bind provided by Docker.
    RESOLV_CONF.write_bytes(value)


def interface_exists():
    return run("ip", "link", "show", "dev", INTERFACE, check=False).returncode == 0


def firewall_installed():
    return iptables("-C", "OUTPUT", "-j", KILL_CHAIN, check=False).returncode == 0


def firewall_verified():
    if not firewall_installed():
        return False
    rules = iptables("-S", KILL_CHAIN, check=False)
    if rules.returncode:
        return False
    installed = [line for line in rules.stdout.splitlines() if line.startswith("-A ")]
    output_rules = iptables("-S", "OUTPUT").stdout.splitlines()
    first_rule = next((line for line in output_rules if line.startswith("-A ")), "")
    return (
        len(installed) == len(RULES)
        and first_rule == "-A OUTPUT -j " + KILL_CHAIN
        and all(iptables("-C", KILL_CHAIN, *rule, check=False).returncode == 0
                for rule in RULES)
        and installed[-1] == "-A " + KILL_CHAIN + " -j REJECT --reject-with icmp-port-unreachable"
    )


def install_firewall():
    if firewall_installed():
        if not firewall_verified():
            raise RuntimeError("Unexpected existing firewall rules")
        return
    # Build the complete chain before attaching it. No incomplete allow rules
    # are active on the output chain during setup.
    iptables("-N", KILL_CHAIN, check=False)
    iptables("-F", KILL_CHAIN)
    for rule in RULES:
        iptables("-A", KILL_CHAIN, *rule)
    iptables("-I", "OUTPUT", "1", "-j", KILL_CHAIN)
    if not firewall_verified():
        raise RuntimeError("Kill switch failed its local rule verification")


def remove_firewall():
    while firewall_installed():
        iptables("-D", "OUTPUT", "-j", KILL_CHAIN)
    iptables("-F", KILL_CHAIN, check=False)
    iptables("-X", KILL_CHAIN, check=False)


def clean_tunnel():
    if interface_exists():
        run("ip", "link", "delete", "dev", INTERFACE)
    run("ip", "-4", "route", "flush", "table", ROUTE_TABLE, check=False)
    for rule in POLICY_RULES:
        run("ip", "-4", "rule", "del", *rule, check=False)


def setup_tunnel():
    run("ip", "link", "add", INTERFACE, "type", "wireguard")
    peer = Path("/keys/peer-public").read_text().strip()
    run("wg", "set", INTERFACE, "private-key", "/keys/private", "peer", peer,
        "endpoint", GATEWAY_IP + ":51820", "allowed-ips", "0.0.0.0/0",
        "persistent-keepalive", "25")
    run("ip", "-4", "address", "add", CLIENT_TUNNEL + "/32", "dev", INTERFACE)
    run("ip", "link", "set", INTERFACE, "mtu", "1420", "up")
    run("ip", "-4", "route", "add", "default", "dev", INTERFACE, "table", ROUTE_TABLE)
    for rule in POLICY_RULES:
        run("ip", "-4", "rule", "add", *rule)
    set_dns(TUNNEL_DNS.encode())


def wireguard_counters():
    if not interface_exists():
        return None, 0, 0
    handshake = run("wg", "show", INTERFACE, "latest-handshakes", check=False)
    transfer = run("wg", "show", INTERFACE, "transfer", check=False)
    timestamp = 0
    rx = tx = 0
    for line in handshake.stdout.splitlines():
        fields = line.split()
        if len(fields) == 2:
            timestamp = max(timestamp, int(fields[1]))
    for line in transfer.stdout.splitlines():
        fields = line.split()
        if len(fields) == 3:
            rx += int(fields[1])
            tx += int(fields[2])
    at = datetime.fromtimestamp(timestamp, timezone.utc).isoformat() if timestamp else None
    return at, rx, tx


def route_interface(destination):
    result = run("ip", "-4", "-j", "route", "get", destination, check=False)
    if result.returncode:
        return None
    return json.loads(result.stdout)[0].get("dev")


def http_probe(destination, source=None, timeout=2):
    args = ["curl", "--noproxy", "*", "-fsS", "--max-time", str(timeout)]
    if source:
        args.extend(["--interface", source])
    args.append(f"http://{destination}:8088/probe")
    try:
        result = run(*args, timeout=timeout + 1, check=False)
        if result.returncode == 0:
            response = json.loads(result.stdout)
            return response if isinstance(response, dict) else None
    except (subprocess.SubprocessError, json.JSONDecodeError):
        pass
    return None


def tunnel_proof():
    response = http_probe(GATEWAY_TUNNEL, CLIENT_TUNNEL)
    return bool(response and response.get("source") == CLIENT_TUNNEL
                and response.get("destination") == GATEWAY_TUNNEL
                and response.get("gateway_id") == GATEWAY_ID)


def measure_ping(destination):
    try:
        result = run("ping", "-n", "-q", "-c", "2", "-W", "1", "-w", "3",
                     destination, timeout=4, check=False)
        loss = re.search(r"(\d+(?:\.\d+)?)% packet loss", result.stdout)
        rtt = re.search(r"= [0-9.]+/([0-9.]+)/", result.stdout)
        return (
            float(rtt.group(1)) if rtt else None,
            float(loss.group(1)) if loss else None,
        )
    except subprocess.SubprocessError:
        return None, None


def cgroup_path():
    """Resolve the caller's cgroup v2 rather than host-wide counters."""
    try:
        for line in Path("/proc/self/cgroup").read_text().splitlines():
            if line.startswith("0::"):
                relative = Path(line[3:].lstrip("/"))
                if ".." not in relative.parts:
                    group = Path("/sys/fs/cgroup") / relative
                    if (group / "cgroup.controllers").is_file():
                        return group
    except OSError:
        pass
    return None


def cpu_sample(group):
    if group is None:
        return None
    try:
        values = dict(line.split() for line in (group / "cpu.stat").read_text().splitlines())
        usage = int(values["usage_usec"])
        quota, period = (group / "cpu.max").read_text().split()
        cores = len(os.sched_getaffinity(0))
        if quota != "max":
            cores = min(cores, int(quota) / int(period))
        if usage < 0 or cores <= 0:
            return None
        return {"usage_usec": usage, "cores": cores, "sampled_at": time.monotonic()}
    except (OSError, ValueError, KeyError, ZeroDivisionError, AttributeError):
        return None


def cpu_utilization(previous, current):
    if not isinstance(previous, dict) or not isinstance(current, dict):
        return None
    try:
        elapsed = float(current["sampled_at"]) - float(previous["sampled_at"])
        usage = float(current["usage_usec"]) - float(previous["usage_usec"])
        cores = float(current["cores"])
        if (
            not all(math.isfinite(number) for number in (elapsed, usage, cores))
            or elapsed <= 0 or usage < 0 or cores <= 0
            or cores != float(previous["cores"])
        ):
            return None
        return min(100.0, usage / 1_000_000 / elapsed / cores * 100)
    except (TypeError, ValueError, KeyError, OverflowError):
        return None


def memory_utilization(group):
    if group is None:
        return None
    try:
        limit = (group / "memory.max").read_text().strip()
        if limit == "max":
            return None
        maximum = int(limit)
        current = int((group / "memory.current").read_text().strip())
        if maximum > 0 and current >= 0:
            return min(100.0, current / maximum * 100)
    except (OSError, ValueError, OverflowError):
        pass
    return None


STATE_LOCK = threading.Lock()
OPERATION_LOCK = threading.RLock()
STATE = {"state": "disconnected", "gateway_id": None, "error": None}
METRICS = {
    "gateway_id": GATEWAY_ID, "latency_ms": None, "packet_loss_pct": None,
    "load_pct": None, "bandwidth_mbps": None, "monitored_at": None,
    "cpu_percent": None, "memory_percent": None, "throughput_mbps": None,
    "active_connections": 0, "cpu_scope": "agent", "memory_scope": "agent",
    "measurement_scope": "local_lab", "probe_kind": None,
}
UNDERLAY_HTTP_AVAILABLE = False
RECOVERY = {"enabled": False, "attempts": 0, "last_attempt_at": None}
RECOVERY_FAILURES = 0
RECOVERY_AFTER = 0.0


def set_state(state, gateway_id=None, error=None):
    with STATE_LOCK:
        STATE.update(state=state, gateway_id=gateway_id, error=error)


def get_state():
    with STATE_LOCK:
        return STATE.copy()


def status():
    # A public status read must never see or overwrite partial connect/disconnect
    # operations. RLock also permits foreground operations to report their final state.
    with OPERATION_LOCK:
        state = get_state()
        at, rx, tx = wireguard_counters()
        installed = firewall_installed()
        if state["state"] == "connected" and (not at or not installed):
            if not installed:
                try:
                    install_firewall()
                    installed = firewall_installed()
                except (subprocess.SubprocessError, OSError, RuntimeError):
                    pass
            set_state("error", GATEWAY_ID, "Tunnel or firewall disappeared.")
            state = get_state()
        return {
            "configured_gateway_ids": [GATEWAY_ID], **state,
            "handshake_at": at, "rx_bytes": rx, "tx_bytes": tx,
            "checks": {"kill_switch_active": installed, "interface_exists": interface_exists()},
            "scope": "isolated_docker_lab",
        }


def recovery_policy(enabled=None):
    global RECOVERY_FAILURES, RECOVERY_AFTER
    with STATE_LOCK:
        if enabled is not None:
            if enabled and not RECOVERY["enabled"]:
                RECOVERY_FAILURES = 0
                RECOVERY_AFTER = 0.0
                RECOVERY.update(attempts=0, last_attempt_at=None)
            RECOVERY["enabled"] = enabled
        return RECOVERY.copy()


def connect(gateway_id, force=False, automatic=False):
    global UNDERLAY_HTTP_AVAILABLE, RECOVERY_FAILURES, RECOVERY_AFTER
    if gateway_id != GATEWAY_ID:
        return 400, {"detail": "Gateway is not provisioned in this agent."}
    if not OPERATION_LOCK.acquire(timeout=OPERATION_WAIT_SECONDS):
        return 409, {"detail": "Another network operation is in progress."}
    try:
        if automatic:
            with STATE_LOCK:
                if not RECOVERY["enabled"] or STATE["state"] != "error":
                    return 409, {"detail": "Automatic recovery is not active."}
                if RECOVERY_FAILURES >= 3 or time.monotonic() < RECOVERY_AFTER:
                    return 409, {"detail": "Automatic recovery is waiting or exhausted."}
                RECOVERY_FAILURES += 1
                RECOVERY["attempts"] += 1
                RECOVERY["last_attempt_at"] = utc_now()
                RECOVERY_AFTER = time.monotonic() + 10 * (2 ** (RECOVERY_FAILURES - 1))
        if not force and get_state()["state"] == "connected" and firewall_installed() and tunnel_proof():
            return 200, status()
        set_state("connecting", GATEWAY_ID)
        if not firewall_installed():
            baseline = http_probe(GATEWAY_IP, UNDERLAY_IP)
            UNDERLAY_HTTP_AVAILABLE = bool(
                baseline and baseline.get("destination") == GATEWAY_IP
            )
        install_firewall()
        clean_tunnel()
        setup_tunnel()
        # A successful inner HTTP request is evidence of an actual handshake
        # and decrypted traffic, not just interface creation.
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if tunnel_proof() and wireguard_counters()[0]:
                set_state("connected", GATEWAY_ID)
                with STATE_LOCK:
                    RECOVERY_FAILURES = 0
                    RECOVERY_AFTER = 0.0
                return 200, status()
            time.sleep(0.3)
        raise RuntimeError("WireGuard peer did not complete the lab traffic probe")
    except (subprocess.SubprocessError, OSError, RuntimeError, ValueError):
        safe_cleanup()
        set_state("error", GATEWAY_ID, "Could not establish the WireGuard tunnel. Retry or disconnect.")
        return 200, status()
    finally:
        OPERATION_LOCK.release()


def safe_cleanup():
    # A failed connection removes the tunnel but deliberately leaves the kill
    # switch connected. If its installation itself failed, attempt it again.
    try:
        install_firewall()
    except (subprocess.SubprocessError, RuntimeError):
        pass
    try:
        clean_tunnel()
    except subprocess.SubprocessError:
        pass


def disconnect():
    # A user disconnect always disarms retry, even if a previous operation
    # is still finishing and the caller must retry the disconnect itself.
    recovery_policy(False)
    if not OPERATION_LOCK.acquire(timeout=OPERATION_WAIT_SECONDS):
        return 409, {"detail": "Another network operation is in progress."}
    try:
        clean_tunnel()
        set_dns(ORIGINAL_DNS.read_bytes())
        remove_firewall()
        set_state("disconnected")
        return 200, status()
    except (subprocess.SubprocessError, OSError, RuntimeError):
        safe_cleanup()
        set_state("error", GATEWAY_ID, "Network cleanup failed. The agent may remain blocked.")
        return 200, status()
    finally:
        OPERATION_LOCK.release()


def verification(public=False):
    state = status()
    active = state["state"] == "connected"
    interface = route_interface("1.1.1.1")
    route_ok = active and interface == INTERFACE
    dns_interface = route_interface(GATEWAY_TUNNEL) if active else None
    dns_config = RESOLV_CONF.read_text().splitlines()
    nameservers = [line.split()[1] for line in dns_config
                   if line.startswith("nameserver ") and len(line.split()) > 1]
    if active and nameservers == [GATEWAY_TUNNEL] and dns_interface == INTERFACE:
        try:
            answer = run("dig", "+short", "+time=2", "+tries=1",
                         "probe.geoguard.test", "A", timeout=3, check=False)
            dns_ok = GATEWAY_TUNNEL in answer.stdout.splitlines()
        except subprocess.SubprocessError:
            dns_ok = False
    else:
        dns_ok = False
    ipv6_disabled = (
        Path("/proc/sys/net/ipv6/conf/all/disable_ipv6").read_text().strip() == "1"
        and Path("/proc/sys/net/ipv6/conf/default/disable_ipv6").read_text().strip() == "1"
        and not run("ip", "-6", "route", "show", "default").stdout.strip()
    )
    firewall_ok = firewall_verified()
    bypass_blocked = None
    if firewall_ok and UNDERLAY_HTTP_AVAILABLE:
        bypass_blocked = http_probe(GATEWAY_IP, UNDERLAY_IP) is None
    egress = {"status": "unknown", "detail": "Explicit external lookup not requested."}
    if public:
        egress = observe_public_ip(active)
    return {
        "gateway_id": state["gateway_id"], "state": state["state"],
        "handshake_at": state["handshake_at"], "checked_at": utc_now(),
        "scope": "isolated_docker_lab",
        "route": {"status": "pass" if route_ok else "fail" if active else "unknown",
                  "interface": interface, "detail": "Kernel route to 1.1.1.1."},
        "tunnel_probe": {"status": "pass" if active and tunnel_proof() else "fail" if active else "unknown",
                         "detail": "Gateway HTTP probe must observe the client VPN source address."},
        "dns": {"status": "pass" if dns_ok else "fail" if active else "unknown",
                "resolver": GATEWAY_TUNNEL if active else None, "route_interface": dns_interface,
                "detail": "Reserved test name through the gateway resolver. Browser and external recursive-resolver leaks are unmeasured."},
        "ipv6": {"status": "pass" if ipv6_disabled else "fail",
                 "detail": "IPv6 disabled in the client container and no IPv6 default route."},
        "kill_switch": {
            "status": "pass" if firewall_ok and bypass_blocked else "fail" if active and (
                not firewall_ok or bypass_blocked is False) else "unknown",
            "active": firewall_ok, "bypass_blocked": bypass_blocked,
            "detail": "Checks exact container OUTPUT chain and attempts a known cleartext underlay HTTP probe.",
        },
        "public_ip": egress,
        "webrtc": {"status": "unknown", "detail": "The browser runs outside this Linux client namespace."},
    }


def observe_public_ip(active):
    if active and route_interface("1.1.1.1") != INTERFACE:
        return {"status": "fail", "detail": "Refused external lookup: tunnel route not verified."}
    args = ["curl", "--noproxy", "*", "-4", "-fsS", "--max-time", "7"]
    if active:
        args.extend(["--interface", CLIENT_TUNNEL])
    args.append("https://ipwho.is/?fields=success,ip,country,country_code,city,latitude,longitude")
    try:
        result = run(*args, timeout=8)
        data = json.loads(result.stdout)
        address = ipaddress.ip_address(data["ip"])
        if not data.get("success") or not address.is_global or address.is_multicast or address.version != 4:
            raise ValueError("Unusable external response")
        observation = {
            "status": "observed", "address": str(address),
            "country": data.get("country"), "country_code": data.get("country_code"), "city": data.get("city"),
            "detail": "Agent egress observed by ipwho.is; both local lab paths may share the same host IP.",
        }
        latitude, longitude = data.get("latitude"), data.get("longitude")
        if (
            type(latitude) in (int, float) and -90 <= latitude <= 90
            and type(longitude) in (int, float) and -180 <= longitude <= 180
        ):
            observation.update(latitude=latitude, longitude=longitude)
        return observation
    except (subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return {"status": "unknown", "detail": "External IP provider was unavailable from the agent path."}


def monitor():
    previous_transfer = None
    previous_agent_cpu = None
    previous_gateway_cpu = None
    group = cgroup_path()
    missed_probes = 0
    while True:
        should_recover = False
        if OPERATION_LOCK.acquire(blocking=False):
            try:
                state = get_state()["state"]
                connected = state == "connected"
                destination = GATEWAY_TUNNEL if connected else GATEWAY_IP
                measured_at = utc_now()
                latency, loss = measure_ping(destination)
                # The gateway reports raw CPU counters from its own cgroup.
                # Use the known, isolated HTTP peer for load; do not equate
                # the client agent's CPU usage with gateway utilization.
                source = CLIENT_TUNNEL if connected else UNDERLAY_IP
                gateway = http_probe(destination, source, timeout=1)
                gateway_cpu = None
                if (gateway and gateway.get("gateway_id") == GATEWAY_ID
                        and gateway.get("source") == source
                        and gateway.get("destination") == destination):
                    gateway_cpu = gateway.get("cpu_sample")
                agent_cpu = cpu_sample(group)
                gateway_load = cpu_utilization(previous_gateway_cpu, gateway_cpu)
                agent_cpu_percent = cpu_utilization(previous_agent_cpu, agent_cpu)
                previous_gateway_cpu = gateway_cpu
                previous_agent_cpu = agent_cpu
                agent_memory = memory_utilization(group)
                if connected and (loss is None or loss >= 100):
                    missed_probes += 1
                    if missed_probes >= 3:
                        set_state("error", GATEWAY_ID, "Repeated tunnel health probes failed.")
                else:
                    missed_probes = 0
                at, rx, tx = wireguard_counters()
                now = time.monotonic()
                throughput = None
                if connected and at and previous_transfer:
                    old_time, old_bytes = previous_transfer
                    if now > old_time and rx + tx >= old_bytes:
                        throughput = (rx + tx - old_bytes) * 8 / (now - old_time) / 1000000
                previous_transfer = (now, rx + tx) if connected and at else None
                with STATE_LOCK:
                    METRICS.update(
                        latency_ms=latency, packet_loss_pct=loss, monitored_at=measured_at,
                        throughput_mbps=throughput, active_connections=int(STATE["state"] == "connected"),
                        load_pct=gateway_load, cpu_percent=agent_cpu_percent, memory_percent=agent_memory,
                        probe_kind="tunnel" if connected else "underlay",
                    )
                    should_recover = (
                        state == "error" and RECOVERY["enabled"] and RECOVERY_FAILURES < 3
                        and time.monotonic() >= RECOVERY_AFTER and loss is not None and loss < 100
                    )
            except (OSError, subprocess.SubprocessError, ValueError):
                with STATE_LOCK:
                    METRICS.update(latency_ms=None, packet_loss_pct=None, monitored_at=None,
                                   load_pct=None, cpu_percent=None, memory_percent=None)
            finally:
                OPERATION_LOCK.release()
        if should_recover:
            connect(GATEWAY_ID, automatic=True)
        time.sleep(5)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send_json(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        header = self.headers.get("Authorization", "")
        # Compare bytes to handle malformed non-ASCII header input safely.
        return hmac.compare_digest(header.encode(), ("Bearer " + TOKEN).encode())

    def do_GET(self):
        path = urlsplit(self.path)
        if path.path == "/health":
            self.send_json(200, {"status": "ok"})
            return
        if not self.authorized():
            self.send_json(401, {"detail": "Unauthorized agent request."})
            return
        try:
            if path.path == "/status":
                self.send_json(200, status())
            elif path.path == "/metrics":
                with STATE_LOCK:
                    metrics = METRICS.copy()
                self.send_json(200, metrics)
            elif path.path == "/recovery":
                self.send_json(200, recovery_policy())
            elif path.path == "/verify":
                if not OPERATION_LOCK.acquire(timeout=OPERATION_WAIT_SECONDS):
                    self.send_json(409, {"detail": "Network operation in progress."})
                    return
                try:
                    public = parse_qs(path.query).get("public_ip") == ["true"]
                    self.send_json(200, verification(public))
                finally:
                    OPERATION_LOCK.release()
            else:
                self.send_json(404, {"detail": "Unknown agent endpoint."})
        except (subprocess.SubprocessError, OSError, ValueError, RuntimeError):
            self.send_json(503, {"detail": "Could not inspect the lab network."})

    def do_POST(self):
        if not self.authorized():
            self.send_json(401, {"detail": "Unauthorized agent request."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > 4096:
                raise ValueError("Invalid request length")
            data = json.loads(self.rfile.read(length)) if length else {}
            if not isinstance(data, dict):
                raise ValueError("Invalid request")
        except (ValueError, json.JSONDecodeError):
            self.send_json(400, {"detail": "Invalid JSON request."})
            return
        path = urlsplit(self.path).path
        if path == "/connect":
            self.send_json(*connect(data.get("gateway_id")))
        elif path == "/reconnect":
            self.send_json(*connect(data.get("gateway_id"), force=True))
        elif path == "/disconnect":
            self.send_json(*disconnect())
        elif path == "/recovery":
            if type(data.get("enabled")) is not bool:
                self.send_json(400, {"detail": "Recovery enabled must be a boolean."})
            else:
                self.send_json(200, recovery_policy(data["enabled"]))
        else:
            self.send_json(404, {"detail": "Unknown agent endpoint."})


def main():
    ensure_original_dns()
    if firewall_installed() or interface_exists():
        set_state("error", GATEWAY_ID, "Recovered an incomplete lab network state. Disconnect or retry.")
    threading.Thread(target=monitor, daemon=True).start()
    ThreadingHTTPServer((CONTROL_IP, 8090), Handler).serve_forever()


if __name__ == "__main__":
    main()
