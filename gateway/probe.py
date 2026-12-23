"""A local, observable HTTP and DNS probe on the lab gateway."""
import json
import os
import signal
import subprocess
import threading
import time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GATEWAY_TUNNEL = "10.66.77.1"
UNDERLAY_IP = os.environ["GEOGUARD_UNDERLAY_IP"]
GATEWAY_ID = os.environ.get("GEOGUARD_GATEWAY_ID", "lab-01")
AGENT_UNDERLAY_IP = os.environ.get("GEOGUARD_AGENT_UNDERLAY_IP", UNDERLAY_IP.rsplit(".", 1)[0] + ".20")
DELAY_MS = float(os.environ.get("GEOGUARD_DELAY_MS", "20"))
LOSS_PCT = float(os.environ.get("GEOGUARD_LOSS_PCT", "0"))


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


class ProbeHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        # The dedicated underlay telemetry port serves only the known agent.
        # Port 8088 remains the tunnel/cleartext verification probe.
        health = self.server.server_port == 8089
        if self.path != ("/health" if health else "/probe"):
            self.send_error(404)
            return
        if health and self.client_address[0] != AGENT_UNDERLAY_IP:
            self.send_error(403)
            return
        data = json.dumps({
            "gateway_id": GATEWAY_ID,
            "source": self.client_address[0],
            "destination": self.server.server_address[0],
            "cpu_sample": cpu_sample(cgroup_path()),
            "healthy": Path("/sys/class/net/geoguard0").is_dir(),
            "configured_delay_ms": DELAY_MS,
            "configured_loss_pct": LOSS_PCT,
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


def main():
    # Resolver is reachable only through the VPN interface. The reserved .test
    # name produces deterministic local DNS-path proof without external DNS.
    resolver = subprocess.Popen([
        "dnsmasq", "--keep-in-foreground", "--user=root", "--group=root",
        "--no-hosts", "--no-resolv", "--server=127.0.0.11",
        "--listen-address=" + GATEWAY_TUNNEL, "--bind-interfaces",
        "--address=/probe.geoguard.test/" + GATEWAY_TUNNEL,
        "--pid-file=",
    ])
    servers = [ThreadingHTTPServer((host, 8088), ProbeHandler)
               for host in (GATEWAY_TUNNEL, UNDERLAY_IP)]
    servers.append(ThreadingHTTPServer((UNDERLAY_IP, 8089), ProbeHandler))
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        signal.signal(signal.SIGTERM, lambda *_: resolver.terminate())
        exit_code = resolver.wait()
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        if resolver.poll() is None:
            resolver.terminate()
            resolver.wait()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
