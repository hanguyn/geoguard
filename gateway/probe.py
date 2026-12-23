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
        if self.path != "/probe":
            self.send_error(404)
            return
        data = json.dumps({
            "gateway_id": "lab-01",
            "source": self.client_address[0],
            "destination": self.server.server_address[0],
            "cpu_sample": cpu_sample(cgroup_path()),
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
