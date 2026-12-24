"""Internal controller for the dedicated GeoGuard Linux client namespace.

Only the three provisioned lab peers are accepted. No commands, endpoints, or WireGuard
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
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

GATEWAY_ID = "lab-01"
INTERFACE = "geoguard0"
GATEWAY_TUNNEL = "10.66.77.1"
CLIENT_TUNNEL = "10.66.77.2"
GATEWAY_IP = str(ipaddress.IPv4Address(os.environ["GEOGUARD_GATEWAY_IP"]))
UNDERLAY_PREFIX = GATEWAY_IP.rsplit(".", 1)[0]
GATEWAYS = {
    "lab-01": {"ip": GATEWAY_IP, "peer_key": "/keys/peer-public", "delay": 20, "loss": 0},
    "lab-02": {"ip": str(ipaddress.IPv4Address(os.environ.get("GEOGUARD_GATEWAY_02_IP", UNDERLAY_PREFIX + ".11"))),
               "peer_key": "/keys/peer-public-02", "delay": 80, "loss": 2},
    "lab-03": {"ip": str(ipaddress.IPv4Address(os.environ.get("GEOGUARD_GATEWAY_03_IP", UNDERLAY_PREFIX + ".12"))),
               "peer_key": "/keys/peer-public-03", "delay": 150, "loss": 5},
}
GATEWAY_IPS = [peer["ip"] for peer in GATEWAYS.values()]
HEALTH_PORT = 8089
BENCHMARK_PORT = 5201
BENCHMARK_SECONDS = 3
OUTAGE_SECONDS = 60
# These tags are reserved for explicit lab faults in the agent namespace only.
OUTAGE_PROTOCOL = "245"
OUTAGE_METRIC = 4242
UNDERLAY_IP = str(ipaddress.IPv4Address(os.environ["GEOGUARD_UNDERLAY_IP"]))
CONTROL_IP = str(ipaddress.IPv4Address(os.environ["GEOGUARD_CONTROL_IP"]))
CONTROL_SUBNET = str(ipaddress.IPv4Network(os.environ["GEOGUARD_CONTROL_SUBNET"]))
underlay = ipaddress.IPv4Network(UNDERLAY_IP + "/24", strict=False)
if (len(set(GATEWAY_IPS)) != len(GATEWAY_IPS)
        or any(ipaddress.IPv4Address(ip) not in underlay or ip == UNDERLAY_IP for ip in GATEWAY_IPS)):
    raise RuntimeError("Lab gateway endpoints must be unique peers on the dedicated underlay.")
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
]
# Only exact provisioned peer endpoints and the bounded telemetry probe can
# bypass the tunnel. In particular, cleartext HTTP on port 8088 stays blocked.
for peer_ip in GATEWAY_IPS:
    RULES.extend([
        ["-d", peer_ip, "-p", "udp", "--dport", "51820", "-j", "ACCEPT"],
        ["-d", peer_ip, "-p", "icmp", "--icmp-type", "echo-request", "-j", "ACCEPT"],
        ["-d", peer_ip, "-p", "tcp", "--dport", str(HEALTH_PORT), "-j", "ACCEPT"],
    ])
RULES.append(["-j", "REJECT"])
POLICY_RULES = [
    ["pref", "110", "to", CONTROL_SUBNET, "lookup", "main"],
    *[["pref", str(111 + index), "to", peer_ip + "/32", "lookup", "main"]
      for index, peer_ip in enumerate(GATEWAY_IPS)],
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


def setup_tunnel(gateway_id):
    gateway = GATEWAYS[gateway_id]
    run("ip", "link", "add", INTERFACE, "type", "wireguard")
    peer = Path(gateway["peer_key"]).read_text().strip()
    run("wg", "set", INTERFACE, "private-key", "/keys/private", "peer", peer,
        "endpoint", gateway["ip"] + ":51820", "allowed-ips", "0.0.0.0/0",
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


def http_probe(destination, source=None, timeout=2, health=False):
    args = ["curl", "--noproxy", "*", "-fsS", "--max-time", str(timeout)]
    if source:
        args.extend(["--interface", source])
    path = f"{HEALTH_PORT}/health" if health else "8088/probe"
    args.append(f"http://{destination}:{path}")
    try:
        result = run(*args, timeout=timeout + 1, check=False)
        if result.returncode == 0:
            response = json.loads(result.stdout)
            return response if isinstance(response, dict) else None
    except (subprocess.SubprocessError, json.JSONDecodeError):
        pass
    return None


def probe_matches(response, gateway_id, source, destination):
    return bool(response and response.get("source") == source
                and response.get("destination") == destination
                and response.get("gateway_id") == gateway_id)


def tunnel_proof(gateway_id):
    response = http_probe(GATEWAY_TUNNEL, CLIENT_TUNNEL)
    return probe_matches(response, gateway_id, CLIENT_TUNNEL, GATEWAY_TUNNEL)


def measure_ping(destination):
    try:
        result = run("ping", "-n", "-q", "-c", "5", "-i", "0.2", "-W", "1", "-w", "3",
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
BENCHMARK_LOCK = threading.Lock()
OUTAGE_LOCK = threading.Lock()
OUTAGE = None
OUTAGE_TIMER = None
STATE = {"state": "disconnected", "gateway_id": None, "error": None}


def new_metrics(gateway_id):
    gateway = GATEWAYS[gateway_id]
    return {
        "gateway_id": gateway_id, "latency_ms": None, "packet_loss_pct": None,
        "load_pct": None, "bandwidth_mbps": None, "monitored_at": None,
        "cpu_percent": None, "memory_percent": None, "throughput_mbps": None,
        "active_connections": 0, "cpu_scope": "agent", "memory_scope": "agent",
        "measurement_scope": "local_lab", "probe_kind": "underlay", "healthy": False,
        "configured_delay_ms": gateway["delay"], "configured_loss_pct": gateway["loss"],
    }


GATEWAY_METRICS = {gateway_id: new_metrics(gateway_id) for gateway_id in GATEWAYS}
TUNNEL_METRICS = None
UNDERLAY_HTTP_AVAILABLE = set()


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
            set_state("error", state["gateway_id"], "Tunnel or firewall disappeared.")
            state = get_state()
        return {
            "configured_gateway_ids": list(GATEWAYS), **state,
            "handshake_at": at, "rx_bytes": rx, "tx_bytes": tx,
            "checks": {"kill_switch_active": installed, "interface_exists": interface_exists()},
            "scope": "isolated_docker_lab",
        }


def recovery_policy():
    # Retained for old peers of the internal API. The Control Plane owns all
    # auto-failover decisions; the agent never performs autonomous reconnects.
    return {"enabled": False, "attempts": 0, "last_attempt_at": None, "controller": "backend"}


def clear_tunnel_metrics():
    global TUNNEL_METRICS
    with STATE_LOCK:
        TUNNEL_METRICS = None
        for metrics in GATEWAY_METRICS.values():
            metrics.update(active_connections=0, throughput_mbps=None)


def current_metrics():
    with STATE_LOCK:
        gateway_id = STATE["gateway_id"] or GATEWAY_ID
        if STATE["state"] == "connected" and TUNNEL_METRICS and TUNNEL_METRICS["gateway_id"] == gateway_id:
            return TUNNEL_METRICS.copy()
        # Don't publish a stale active-peer observation during a switch or failure.
        return GATEWAY_METRICS[gateway_id].copy()


def connect(gateway_id, force=False):
    if not isinstance(gateway_id, str) or gateway_id not in GATEWAYS:
        return 400, {"detail": "Gateway is not provisioned in this agent."}
    if not OPERATION_LOCK.acquire(timeout=OPERATION_WAIT_SECONDS):
        return 409, {"detail": "Another network operation is in progress."}
    try:
        state = get_state()
        if (not force and state["state"] == "connected" and state["gateway_id"] == gateway_id
                and firewall_installed() and tunnel_proof(gateway_id)):
            return 200, status()
        set_state("connecting", gateway_id)
        clear_tunnel_metrics()
        if state["state"] == "disconnected" and not firewall_installed():
            # Establish a direct cleartext baseline before the kill switch;
            # this must never reopen later during a peer switch.
            def baseline(peer_id):
                destination = GATEWAYS[peer_id]["ip"]
                response = http_probe(destination, UNDERLAY_IP)
                return peer_id if probe_matches(response, peer_id, UNDERLAY_IP, destination) else None

            with ThreadPoolExecutor(max_workers=len(GATEWAYS)) as executor:
                UNDERLAY_HTTP_AVAILABLE.update(peer_id for peer_id in executor.map(baseline, GATEWAYS) if peer_id)
        install_firewall()
        clean_tunnel()
        setup_tunnel(gateway_id)
        # A successful inner HTTP request identifies the selected peer and
        # proves actual handshake + decrypted traffic through that peer.
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if tunnel_proof(gateway_id) and wireguard_counters()[0]:
                set_state("connected", gateway_id)
                return 200, status()
            time.sleep(0.3)
        raise RuntimeError("WireGuard peer did not complete the lab traffic probe")
    except (subprocess.SubprocessError, OSError, RuntimeError, ValueError):
        safe_cleanup()
        set_state("error", gateway_id, "Could not establish the WireGuard tunnel. Retry or disconnect.")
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


def outage_route(gateway_id, action):
    prefix = GATEWAYS[gateway_id]["ip"] + "/32"
    run("ip", "-4", "route", action, "blackhole", prefix, "table", "main",
        "proto", OUTAGE_PROTOCOL, "metric", str(OUTAGE_METRIC), check=action == "add")


def has_outage_route(gateway_id):
    address = GATEWAYS[gateway_id]["ip"]
    result = run("ip", "-4", "-j", "route", "show", "table", "main",
                 "exact", address + "/32", "proto", OUTAGE_PROTOCOL, "type", "blackhole")
    routes = json.loads(result.stdout)
    if not isinstance(routes, list):
        raise ValueError("Invalid route listing.")
    return any(route.get("dst") in (address, address + "/32") and route.get("metric") == OUTAGE_METRIC
               for route in routes)


def remove_outage_route(gateway_id):
    outage_route(gateway_id, "del")
    if has_outage_route(gateway_id):
        raise RuntimeError("Lab outage route still present.")


def cleanup_stale_outages():
    # A restarted process has no timer. Remove only the lab's exact tagged
    # host routes, leaving the main routing table and kill switch intact.
    for gateway_id in GATEWAYS:
        if has_outage_route(gateway_id):
            remove_outage_route(gateway_id)


def outage_status():
    with OUTAGE_LOCK:
        if OUTAGE is not None:
            return OUTAGE.copy()
        return {"active": False, "gateway_id": None, "started_at": None, "expires_at": None}


def clear_outage_locked():
    global OUTAGE, OUTAGE_TIMER
    if OUTAGE is None:
        return True
    try:
        remove_outage_route(OUTAGE["gateway_id"])
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError):
        return False
    OUTAGE_TIMER.cancel()
    OUTAGE_TIMER = None
    OUTAGE = None
    return True


def expire_outage(outage):
    global OUTAGE_TIMER
    # Do not wait behind a long benchmark, connect or monitor cycle. A canceled
    # callback must never remove a route belonging to a later outage.
    with OUTAGE_LOCK:
        if OUTAGE is not outage:
            return
        if not clear_outage_locked():
            OUTAGE_TIMER = threading.Timer(1, expire_outage, args=(outage,))
            OUTAGE_TIMER.daemon = True
            OUTAGE_TIMER.start()


def restore_outage():
    with OUTAGE_LOCK:
        if not clear_outage_locked():
            return 503, {"detail": "Could not remove the lab outage route."}
        return 200, {"active": False, "gateway_id": None, "started_at": None, "expires_at": None}


def start_outage(gateway_id):
    global OUTAGE, OUTAGE_TIMER
    if not isinstance(gateway_id, str) or gateway_id not in GATEWAYS:
        return 400, {"detail": "Gateway is not provisioned in this agent."}
    if BENCHMARK_LOCK.locked() or not OPERATION_LOCK.acquire(timeout=OPERATION_WAIT_SECONDS):
        return 409, {"detail": "Another network operation is in progress."}
    try:
        state = get_state()
        if state["state"] != "connected" or state["gateway_id"] != gateway_id:
            return 409, {"detail": "An outage requires the selected active lab gateway."}
        with OUTAGE_LOCK:
            if OUTAGE is not None or has_outage_route(gateway_id):
                return 409, {"detail": "A lab outage is already active."}
            if not wireguard_counters()[0] or not firewall_verified():
                return 409, {"detail": "A protected WireGuard tunnel is required."}
            started_at = datetime.now(timezone.utc)
            outage = {
                "active": True, "gateway_id": gateway_id, "started_at": started_at.isoformat(),
                "expires_at": (started_at + timedelta(seconds=OUTAGE_SECONDS)).isoformat(),
            }
            # Arm the timer first, so a timeout or failure verifying a newly
            # installed route cannot leave the fault without a cleanup path.
            timer = threading.Timer(OUTAGE_SECONDS, expire_outage, args=(outage,))
            timer.daemon = True
            timer.start()
            OUTAGE, OUTAGE_TIMER = outage, timer
            try:
                outage_route(gateway_id, "add")
                if not has_outage_route(gateway_id):
                    raise RuntimeError("Lab outage route was not installed.")
            except (OSError, subprocess.SubprocessError, ValueError, RuntimeError):
                clear_outage_locked()
                raise
            return 200, outage.copy()
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError):
        return 503, {"detail": "Could not verify the lab outage route."}
    finally:
        OPERATION_LOCK.release()


def disconnect():
    # The Control Plane disarms failover before issuing a user disconnect.
    # Clear the kill switch only after removing the tunnel and cleaning DNS.
    if not OPERATION_LOCK.acquire(timeout=OPERATION_WAIT_SECONDS):
        return 409, {"detail": "Another network operation is in progress."}
    try:
        if restore_outage()[0] != 200:
            raise RuntimeError("Could not clear the lab outage route.")
        clean_tunnel()
        set_dns(ORIGINAL_DNS.read_bytes())
        remove_firewall()
        clear_tunnel_metrics()
        set_state("disconnected")
        return 200, status()
    except (subprocess.SubprocessError, OSError, RuntimeError):
        safe_cleanup()
        set_state("error", get_state()["gateway_id"] or GATEWAY_ID, "Network cleanup failed. The agent may remain blocked.")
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
        # Prefer a currently reachable peer with an observed pre-tunnel
        # cleartext baseline; port 8088 remains forbidden for every peer.
        with STATE_LOCK:
            candidates = [peer_id for peer_id in UNDERLAY_HTTP_AVAILABLE
                          if GATEWAY_METRICS[peer_id]["healthy"]]
        if candidates:
            bypass_blocked = all(http_probe(GATEWAYS[peer_id]["ip"], UNDERLAY_IP) is None
                                 for peer_id in candidates)
    egress = {"status": "unknown", "detail": "Explicit external lookup not requested."}
    if public:
        egress = observe_public_ip(active)
    return {
        "gateway_id": state["gateway_id"], "state": state["state"],
        "handshake_at": state["handshake_at"], "checked_at": utc_now(),
        "scope": "isolated_docker_lab",
        "route": {"status": "pass" if route_ok else "fail" if active else "unknown",
                  "interface": interface, "detail": "Kernel route to 1.1.1.1."},
        "tunnel_probe": {"status": "pass" if active and tunnel_proof(state["gateway_id"]) else "fail" if active else "unknown",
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


def iperf_measurement(reverse, timeout):
    # Bind both ends to WireGuard. The destination, port and test options never
    # come from an HTTP request. Use receiver goodput and sender retransmits.
    args = [
        "iperf3", "-c", GATEWAY_TUNNEL, "-p", str(BENCHMARK_PORT),
        "-4", "-B", CLIENT_TUNNEL, "--bind-dev", INTERFACE,
        "-t", str(BENCHMARK_SECONDS), "-P", "1", "-J",
        "--connect-timeout", "2000",
    ]
    # iPerf3 clients accept the receive timeout only when receiving (-R).
    if reverse:
        args.extend(["-R", "--rcv-timeout", "5000"])
    else:
        args.extend(["--snd-timeout", "5000"])
    result = json.loads(run(*args, timeout=timeout).stdout)
    if not isinstance(result, dict) or result.get("error"):
        raise ValueError("iPerf3 reported a failed test.")
    start = result["start"]
    connection = start["connected"][0]
    test = start["test_start"]
    if (connection["local_host"] != CLIENT_TUNNEL or connection["remote_host"] != GATEWAY_TUNNEL
            or connection["remote_port"] != BENCHMARK_PORT or test["protocol"] != "TCP"
            or test["duration"] != BENCHMARK_SECONDS or test["reverse"] != int(reverse)):
        raise ValueError("Benchmark path or direction does not match the requested tunnel.")
    receiver = result["end"]["sum_received"]
    rate = receiver["bits_per_second"]
    seconds = receiver["seconds"]
    retransmits = result["end"]["sum_sent"]["retransmits"]
    if (type(rate) not in (float, int) or not math.isfinite(rate) or rate <= 0
            or type(seconds) not in (float, int) or not math.isfinite(seconds) or seconds < BENCHMARK_SECONDS - 0.5
            or type(receiver["bytes"]) is not int or receiver["bytes"] <= 0
            or type(retransmits) is not int or retransmits < 0):
        raise ValueError("Incomplete iPerf3 statistics.")
    return rate / 1_000_000, retransmits


def benchmark(gateway_id):
    if not isinstance(gateway_id, str) or gateway_id not in GATEWAYS:
        return 400, {"detail": "Gateway is not provisioned in this agent."}
    busy = (409, {"detail": "Another network operation is in progress."})
    if not BENCHMARK_LOCK.acquire(blocking=False):
        return busy
    try:
        if not OPERATION_LOCK.acquire(timeout=OPERATION_WAIT_SECONDS):
            return busy
        try:
            if outage_status()["active"]:
                return 409, {"detail": "A lab outage is already active."}
            state = status()
            if state["state"] != "connected" or state["gateway_id"] != gateway_id:
                return 409, {"detail": "Benchmark requires the selected active WireGuard gateway."}
            if not (state["handshake_at"] and firewall_verified()
                    and route_interface(GATEWAY_TUNNEL) == INTERFACE and tunnel_proof(gateway_id)):
                raise RuntimeError("Tunnel verification failed.")
            started = time.monotonic()
            upload, upload_retransmits = iperf_measurement(False, timeout=8)
            download, download_retransmits = iperf_measurement(True, timeout=8)
            if not (wireguard_counters()[0] and firewall_verified()
                    and route_interface(GATEWAY_TUNNEL) == INTERFACE and tunnel_proof(gateway_id)):
                raise RuntimeError("Tunnel verification failed after measurement.")
            return 200, {
                "gateway_id": gateway_id,
                "measured_at": utc_now(),
                "duration_ms": round((time.monotonic() - started) * 1000),
                "upload_mbps": upload, "download_mbps": download,
                "upload_retransmits": upload_retransmits, "download_retransmits": download_retransmits,
            }
        except (subprocess.SubprocessError, OSError, RuntimeError, ValueError, TypeError, LookupError, OverflowError):
            return 503, {"detail": "Could not verify a complete iPerf3 measurement through WireGuard."}
        finally:
            OPERATION_LOCK.release()
    finally:
        BENCHMARK_LOCK.release()


def sample_underlay(gateway_id):
    gateway = GATEWAYS[gateway_id]
    destination = gateway["ip"]
    observed_at = utc_now()
    latency, loss = measure_ping(destination)
    response = http_probe(destination, UNDERLAY_IP, health=True)
    matches = probe_matches(response, gateway_id, UNDERLAY_IP, destination)
    ready = bool(matches and response.get("healthy") is True)
    return gateway_id, observed_at, latency, loss, ready, response.get("cpu_sample") if ready else None


def monitor():
    global TUNNEL_METRICS
    previous_transfer = None
    previous_agent_cpu = None
    previous_gateway_cpu = {}
    group = cgroup_path()
    missed_probes = 0
    last_active_gateway = None
    with ThreadPoolExecutor(max_workers=len(GATEWAYS) + 1) as executor:
        while True:
            if OPERATION_LOCK.acquire(blocking=False):
                try:
                    state = get_state()
                    active_id = state["gateway_id"] if state["state"] == "connected" else None
                    if active_id != last_active_gateway:
                        missed_probes = 0
                        previous_transfer = None
                    last_active_gateway = active_id
                    underlay_result = [executor.submit(sample_underlay, peer_id) for peer_id in GATEWAYS]
                    tunnel_future = executor.submit(measure_ping, GATEWAY_TUNNEL) if active_id else None
                    samples = [future.result() for future in underlay_result]
                    agent_cpu = cpu_sample(group)
                    agent_cpu_percent = cpu_utilization(previous_agent_cpu, agent_cpu)
                    previous_agent_cpu = agent_cpu
                    agent_memory = memory_utilization(group)
                    observed = {}
                    for peer_id, sampled_at, latency, loss, ready, gateway_cpu in samples:
                        gateway_load = cpu_utilization(previous_gateway_cpu.get(peer_id), gateway_cpu)
                        previous_gateway_cpu[peer_id] = gateway_cpu
                        metrics = new_metrics(peer_id)
                        metrics.update(
                            latency_ms=latency, packet_loss_pct=loss, monitored_at=sampled_at,
                            healthy=bool(ready and loss is not None and loss < 100 and latency is not None),
                            load_pct=gateway_load, cpu_percent=agent_cpu_percent, memory_percent=agent_memory,
                            active_connections=int(peer_id == active_id),
                        )
                        observed[peer_id] = metrics
                    tunnel_metrics = None
                    if tunnel_future is not None:
                        latency, loss = tunnel_future.result()
                        if loss is None or loss >= 100:
                            missed_probes += 1
                            if missed_probes >= 3:
                                set_state("error", active_id, "Repeated tunnel health probes failed.")
                                observed[active_id]["active_connections"] = 0
                        else:
                            missed_probes = 0
                        at, rx, tx = wireguard_counters()
                        now = time.monotonic()
                        throughput = None
                        if at and previous_transfer:
                            old_time, old_bytes = previous_transfer
                            if now > old_time and rx + tx >= old_bytes:
                                throughput = (rx + tx - old_bytes) * 8 / (now - old_time) / 1000000
                        previous_transfer = (now, rx + tx) if at else None
                        if get_state()["state"] == "connected":
                            tunnel_metrics = {
                                **observed[active_id], "probe_kind": "tunnel",
                                "latency_ms": latency, "packet_loss_pct": loss,
                                "throughput_mbps": throughput,
                                "healthy": bool(loss is not None and loss < 100 and latency is not None),
                            }
                            observed[active_id]["throughput_mbps"] = throughput
                    with STATE_LOCK:
                        GATEWAY_METRICS.update(observed)
                        TUNNEL_METRICS = tunnel_metrics
                except (OSError, subprocess.SubprocessError, ValueError):
                    with STATE_LOCK:
                        GATEWAY_METRICS.update({peer_id: new_metrics(peer_id) for peer_id in GATEWAYS})
                        TUNNEL_METRICS = None
                finally:
                    OPERATION_LOCK.release()
            time.sleep(3)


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
                self.send_json(200, current_metrics())
            elif path.path == "/gateways/metrics":
                with STATE_LOCK:
                    metrics = [item.copy() for item in GATEWAY_METRICS.values()]
                self.send_json(200, {"gateways": metrics})
            elif path.path == "/lab/outage":
                self.send_json(200, outage_status())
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
        elif path == "/benchmark":
            if data.keys() != {"gateway_id"}:
                self.send_json(400, {"detail": "Only gateway_id is accepted for a benchmark."})
                return
            self.send_json(*benchmark(data["gateway_id"]))
        elif path == "/lab/outage":
            if data.keys() != {"gateway_id"}:
                self.send_json(400, {"detail": "Only gateway_id is accepted for a lab outage."})
                return
            self.send_json(*start_outage(data["gateway_id"]))
        elif path == "/lab/restore":
            if data:
                self.send_json(400, {"detail": "A lab restore requires an empty request."})
                return
            self.send_json(*restore_outage())
        elif path == "/disconnect":
            self.send_json(*disconnect())
        elif path == "/recovery":
            if type(data.get("enabled")) is not bool:
                self.send_json(400, {"detail": "Recovery enabled must be a boolean."})
            else:
                self.send_json(200, recovery_policy())
        else:
            self.send_json(404, {"detail": "Unknown agent endpoint."})


def main():
    cleanup_stale_outages()
    ensure_original_dns()
    if firewall_installed() or interface_exists():
        set_state("error", GATEWAY_ID, "Recovered an incomplete lab network state. Disconnect or retry.")
    threading.Thread(target=monitor, daemon=True).start()
    ThreadingHTTPServer((CONTROL_IP, 8090), Handler).serve_forever()


if __name__ == "__main__":
    main()
