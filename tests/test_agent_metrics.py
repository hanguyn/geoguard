from datetime import datetime
from io import BytesIO
import importlib.util
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {
        "GEOGUARD_GATEWAY_IP": "172.29.240.10",
        "GEOGUARD_UNDERLAY_IP": "172.29.240.20",
        "GEOGUARD_CONTROL_IP": "172.29.241.20",
        "GEOGUARD_CONTROL_SUBNET": "172.29.241.0/24",
        "GEOGUARD_AGENT_TOKEN": "test-only-token" * 3,
    }):
        spec.loader.exec_module(module)
    return module


agent = load_module("lab_agent_under_test", "agent/server.py")
gateway = load_module("lab_gateway_under_test", "gateway/probe.py")


class AgentMetricsTests(unittest.TestCase):
    def test_actual_cgroup_cpu_quota_and_affinity(self):
        with TemporaryDirectory() as directory:
            group = Path(directory)
            group.joinpath("cpu.stat").write_text("usage_usec 2500000\nuser_usec 2000000\nsystem_usec 500000\n")
            group.joinpath("cpu.max").write_text("150000 100000\n")
            with patch.object(os, "sched_getaffinity", return_value={0, 1, 2, 3}, create=True):
                for module in (agent, gateway):
                    sample = module.cpu_sample(group)
                    self.assertEqual(sample["cores"], 1.5)
                    self.assertEqual(sample["usage_usec"], 2_500_000)
                group.joinpath("cpu.max").write_text("max 100000\n")
                self.assertEqual(agent.cpu_sample(group)["cores"], 4)
                group.joinpath("cpu.stat").write_text("invalid data\n")
                self.assertIsNone(gateway.cpu_sample(group))

    def test_cpu_usage_uses_interval_and_real_capacity(self):
        previous = {"sampled_at": 100.0, "usage_usec": 5_000_000, "cores": 2}
        current = {"sampled_at": 102.0, "usage_usec": 7_000_000, "cores": 2}
        self.assertEqual(agent.cpu_utilization(previous, current), 50.0)
        self.assertIsNone(agent.cpu_utilization(None, current))
        self.assertIsNone(agent.cpu_utilization(previous, {**current, "usage_usec": 1}))
        self.assertIsNone(agent.cpu_utilization(previous, {**current, "cores": 1}))
        self.assertIsNone(agent.cpu_utilization(previous, {**current, "sampled_at": float("nan")}))
        self.assertIsNone(agent.cpu_utilization(previous, {**current, "sampled_at": 100.0}))
        self.assertEqual(agent.cpu_utilization(previous, {**current, "usage_usec": 50_000_000}), 100.0)

    def test_memory_usage_requires_a_limit(self):
        with TemporaryDirectory() as directory:
            group = Path(directory)
            group.joinpath("memory.max").write_text("1000\n")
            group.joinpath("memory.current").write_text("300\n")
            self.assertEqual(agent.memory_utilization(group), 30.0)
            group.joinpath("memory.max").write_text("max\n")
            self.assertIsNone(agent.memory_utilization(group))
            group.joinpath("memory.max").write_text("0\n")
            self.assertIsNone(agent.memory_utilization(group))
            self.assertIsNone(agent.memory_utilization(None))

    def test_status_waits_for_active_transition_and_is_reentrant(self):
        entered = threading.Event()
        finished = threading.Event()
        snapshots = []

        def observe():
            entered.set()
            snapshots.append(agent.status())
            finished.set()

        with patch.object(agent, "wireguard_counters", return_value=(None, 0, 0)), \
             patch.object(agent, "firewall_installed", return_value=False), \
             patch.object(agent, "interface_exists", return_value=False):
            with agent.OPERATION_LOCK:
                agent.set_state("connected", agent.GATEWAY_ID)
                reader = threading.Thread(target=observe, daemon=True)
                reader.start()
                self.assertTrue(entered.wait(1))
                self.assertFalse(finished.wait(.1))
                # A transition removed the tunnel and committed its final state.
                agent.set_state("disconnected")
                self.assertEqual(agent.status()["state"], "disconnected")
            self.assertTrue(finished.wait(1))
            reader.join()
            self.assertEqual(snapshots[0]["state"], "disconnected")
            self.assertEqual(agent.get_state()["state"], "disconnected")

    def test_all_gateway_routes_and_narrow_firewall_exceptions(self):
        self.assertEqual(list(agent.GATEWAYS), ["lab-01", "lab-02", "lab-03"])
        self.assertEqual(len({peer["peer_key"] for peer in agent.GATEWAYS.values()}), 3)
        self.assertEqual(len(set(agent.GATEWAY_IPS)), 3)
        for destination in agent.GATEWAY_IPS:
            self.assertIn(["-d", destination, "-p", "udp", "--dport", "51820", "-j", "ACCEPT"], agent.RULES)
            self.assertIn(["-d", destination, "-p", "tcp", "--dport", "8089", "-j", "ACCEPT"], agent.RULES)
            self.assertNotIn(["-d", destination, "-p", "tcp", "--dport", "8088", "-j", "ACCEPT"], agent.RULES)
            self.assertTrue(any(destination + "/32" in rule and "main" in rule for rule in agent.POLICY_RULES))
        self.assertEqual(agent.RULES[-1], ["-j", "REJECT"])

    def test_peer_switch_reuses_installed_kill_switch_and_verifies_identity(self):
        agent.set_state("connected", "lab-01")
        try:
            with patch.object(agent, "firewall_installed", return_value=True), \
                 patch.object(agent, "install_firewall") as install, \
                 patch.object(agent, "remove_firewall") as remove, \
                 patch.object(agent, "clean_tunnel") as clean, \
                 patch.object(agent, "setup_tunnel") as setup, \
                 patch.object(agent, "tunnel_proof", return_value=True) as proof, \
                 patch.object(agent, "http_probe") as direct_probe, \
                 patch.object(agent, "wireguard_counters", return_value=("2026-01-01T00:00:00+00:00", 100, 200)), \
                 patch.object(agent, "interface_exists", return_value=True):
                status_code, result = agent.connect("lab-02")
                self.assertEqual(status_code, 200)
                self.assertEqual(result["gateway_id"], "lab-02")
                self.assertEqual(result["configured_gateway_ids"], list(agent.GATEWAYS))
                install.assert_called_once()
                clean.assert_called_once()
                setup.assert_called_once_with("lab-02")
                proof.assert_called_once_with("lab-02")
                remove.assert_not_called()
                direct_probe.assert_not_called()
                rejected, _ = agent.connect("unconfigured")
                self.assertEqual(rejected, 400)
        finally:
            agent.set_state("disconnected")

    def test_setup_uses_only_selected_local_peer_key_and_endpoint(self):
        with patch.object(agent, "Path") as key_path, patch.object(agent, "run") as run, patch.object(agent, "set_dns"):
            key_path.return_value.read_text.return_value = "peer-03-public"
            agent.setup_tunnel("lab-03")
            key_path.assert_called_once_with("/keys/peer-public-03")
            wg_call = next(call for call in run.call_args_list if call.args[:2] == ("wg", "set"))
            self.assertIn("peer-03-public", wg_call.args)
            self.assertIn(agent.GATEWAYS["lab-03"]["ip"] + ":51820", wg_call.args)
            self.assertNotIn(agent.GATEWAYS["lab-01"]["ip"] + ":51820", wg_call.args)

    def test_underlay_health_requires_matching_gateway_identity(self):
        target = "lab-03"
        address = agent.GATEWAYS[target]["ip"]
        response = {"gateway_id": target, "source": agent.UNDERLAY_IP, "destination": address,
                    "healthy": True, "cpu_sample": {"usage_usec": 100}}
        with patch.object(agent, "measure_ping", return_value=(152, 20)), patch.object(agent, "http_probe", return_value=response) as probe:
            sample = agent.sample_underlay(target)
            self.assertEqual(sample[:1], (target,))
            self.assertEqual(sample[2:], (152, 20, True, {"usage_usec": 100}))
            probe.assert_called_once_with(address, agent.UNDERLAY_IP, health=True)
        with patch.object(agent, "measure_ping", return_value=(152, 20)), \
             patch.object(agent, "http_probe", return_value={**response, "gateway_id": "lab-02"}):
            self.assertEqual(agent.sample_underlay(target)[4:], (False, None))
        profile = agent.new_metrics(target)
        self.assertEqual((profile["configured_delay_ms"], profile["configured_loss_pct"]), (150, 5))
        self.assertIsNone(profile["latency_ms"])
        self.assertIsNone(profile["bandwidth_mbps"])

    def test_failed_switch_keeps_kill_switch_and_failed_target(self):
        agent.set_state("connected", "lab-01")
        try:
            with patch.object(agent, "firewall_installed", return_value=True), \
                 patch.object(agent, "install_firewall") as install, \
                 patch.object(agent, "remove_firewall") as remove, \
                 patch.object(agent, "clean_tunnel"), \
                 patch.object(agent, "setup_tunnel", side_effect=RuntimeError("peer down")), \
                 patch.object(agent, "wireguard_counters", return_value=(None, 0, 0)), \
                 patch.object(agent, "interface_exists", return_value=False):
                status_code, result = agent.connect("lab-03", force=True)
                self.assertEqual(status_code, 200)
                self.assertEqual(result["state"], "error")
                self.assertEqual(result["gateway_id"], "lab-03")
                self.assertTrue(result["checks"]["kill_switch_active"])
                self.assertEqual(install.call_count, 2)
                remove.assert_not_called()
                self.assertFalse(agent.recovery_policy()["enabled"])
        finally:
            agent.set_state("disconnected")

    def test_public_ip_egress_optional_coordinates_are_validated(self):
        base = {"success": True, "ip": "8.8.8.8", "country_code": "US"}
        for extra, expected in (
            ({"latitude": 0, "longitude": 180}, (0, 180)),
            ({"latitude": 91, "longitude": 0}, None),
            ({"latitude": 1, "longitude": False}, None),
            ({"latitude": float("nan"), "longitude": 0}, None),
            ({"latitude": 1}, None),
        ):
            with patch.object(agent, "run", return_value=SimpleNamespace(stdout=json.dumps({**base, **extra}))) as run:
                report = agent.observe_public_ip(False)
                self.assertEqual(report["status"], "observed")
                self.assertIn("latitude,longitude", run.call_args.args[-1])
                if expected:
                    self.assertEqual((report["latitude"], report["longitude"]), expected)
                else:
                    self.assertNotIn("latitude", report)
                    self.assertNotIn("longitude", report)


class AgentBenchmarkTests(unittest.TestCase):
    def setUp(self):
        state = {"state": "connected", "gateway_id": "lab-02", "handshake_at": "2026-01-01T00:00:00+00:00"}
        for name, result in (
            ("status", state), ("firewall_verified", True), ("route_interface", agent.INTERFACE),
            ("tunnel_proof", True), ("wireguard_counters", (state["handshake_at"], 100, 200)),
        ):
            override = patch.object(agent, name, return_value=result)
            setattr(self, name, override.start())
            self.addCleanup(override.stop)

    def measurement(self, reverse=False):
        return {
            "start": {
                "connected": [{"local_host": agent.CLIENT_TUNNEL, "remote_host": agent.GATEWAY_TUNNEL,
                               "remote_port": 5201}],
                "test_start": {"protocol": "TCP", "reverse": int(reverse), "duration": 3},
            },
            "end": {
                "sum_received": {"bits_per_second": 36_000_000 if reverse else 12_500_000,
                                 "seconds": 3.01, "bytes": 4_700_000},
                "sum_sent": {"retransmits": 4 if reverse else 2},
            },
        }

    def test_tcp_benchmark_uses_only_fixed_tunnel_and_receiver_rates(self):
        results = [SimpleNamespace(stdout=json.dumps(self.measurement(reverse))) for reverse in (False, True)]
        with patch.object(agent, "run", side_effect=results) as run, \
             patch.object(agent.time, "monotonic", side_effect=[100, 107.5]):
            code, report = agent.benchmark("lab-02")
        self.assertEqual(code, 200)
        self.assertEqual(report["gateway_id"], "lab-02")
        self.assertEqual(report["duration_ms"], 7500)
        self.assertEqual((report["upload_mbps"], report["download_mbps"]), (12.5, 36.0))
        self.assertEqual((report["upload_retransmits"], report["download_retransmits"]), (2, 4))
        self.assertTrue(report["measured_at"].endswith("+00:00"))
        self.assertEqual(run.call_count, 2)
        for index, call in enumerate(run.call_args_list):
            args = call.args
            self.assertEqual(args[:5], ("iperf3", "-c", "10.66.77.1", "-p", "5201"))
            self.assertEqual(args[args.index("-B") + 1], "10.66.77.2")
            self.assertEqual(args[args.index("--bind-dev") + 1], "geoguard0")
            self.assertEqual(args[args.index("-t") + 1], "3")
            self.assertEqual("-R" in args, bool(index))
            self.assertEqual("--rcv-timeout" in args, bool(index))
            self.assertEqual("--snd-timeout" in args, not index)
            self.assertLessEqual(call.kwargs["timeout"], 8)
        self.assertEqual(self.tunnel_proof.call_count, 2)
        self.assertEqual(self.firewall_verified.call_count, 2)

    def test_rejects_unconfigured_mismatched_or_disconnected_peer_and_concurrency(self):
        with patch.object(agent, "run") as run:
            self.assertEqual(agent.benchmark("unconfigured")[0], 400)
            self.assertEqual(agent.benchmark("lab-01")[0], 409)
            self.status.return_value = {"state": "disconnected", "gateway_id": None}
            self.assertEqual(agent.benchmark("lab-02")[0], 409)
            with agent.BENCHMARK_LOCK:
                self.assertEqual(agent.benchmark("lab-02")[0], 409)
            run.assert_not_called()

    def test_rejects_unverified_tunnel_before_or_after_measurement(self):
        with patch.object(agent, "iperf_measurement", return_value=(15.5, 0)) as measure:
            self.route_interface.return_value = "eth0"
            self.assertEqual(agent.benchmark("lab-02")[0], 503)
            measure.assert_not_called()
            self.route_interface.return_value = agent.INTERFACE
            self.tunnel_proof.side_effect = [True, False]
            code, report = agent.benchmark("lab-02")
            self.assertEqual(code, 503)
            self.assertNotIn("upload_mbps", report)
            self.assertFalse(agent.BENCHMARK_LOCK.locked())

    def test_bad_or_incomplete_output_never_publishes_partial_data(self):
        for broken in ({"error": "test interrupted"}, {"end": {}}, None):
            with self.subTest(broken=broken), patch.object(agent, "run", side_effect=[
                SimpleNamespace(stdout=json.dumps(self.measurement())),
                SimpleNamespace(stdout=json.dumps(broken)),
            ]):
                code, report = agent.benchmark("lab-02")
                self.assertEqual(code, 503)
                self.assertNotIn("upload_mbps", report)
        for field, value in (("bits_per_second", float("nan")), ("seconds", 0.1), ("bytes", -1)):
            sample = self.measurement()
            sample["end"]["sum_received"][field] = value
            with self.subTest(field=field), patch.object(agent, "run", return_value=SimpleNamespace(stdout=json.dumps(sample))):
                self.assertEqual(agent.benchmark("lab-02")[0], 503)
        with patch.object(agent, "run", side_effect=subprocess.TimeoutExpired("iperf3", 8)):
            self.assertEqual(agent.benchmark("lab-02")[0], 503)
            self.assertFalse(agent.BENCHMARK_LOCK.locked())

    def test_browser_cannot_pass_extra_command_or_destination_arguments(self):
        body = json.dumps({"gateway_id": "lab-02", "destination": "example.org"}).encode()
        request = object.__new__(agent.Handler)
        request.path = "/benchmark"
        request.headers = {"Content-Length": str(len(body)), "Authorization": "Bearer " + agent.TOKEN}
        request.rfile = BytesIO(body)
        request.send_json = Mock()
        with patch.object(agent, "benchmark") as measure:
            request.do_POST()
            self.assertEqual(request.send_json.call_args.args[0], 400)
            measure.assert_not_called()

    def test_gateway_supervises_tunnel_server_and_stops_resolver_if_it_exits(self):
        resolver, benchmark = Mock(), Mock()
        resolver.poll.return_value = None
        benchmark.poll.return_value = 1
        with patch.object(gateway.subprocess, "Popen", side_effect=[resolver, benchmark]) as start, \
             patch.object(gateway.signal, "signal"), patch.object(gateway, "ThreadingHTTPServer"), \
             patch.object(gateway.threading, "Thread"):
            self.assertEqual(gateway.main(), 1)
        server_args = start.call_args_list[1].args[0]
        self.assertEqual(server_args[:8], ["iperf3", "-s", "-4", "-B", "10.66.77.1", "--bind-dev", "geoguard0", "-p"])
        self.assertEqual(server_args[8], "5201")
        resolver.terminate.assert_called_once()
        resolver.wait.assert_called_once_with(timeout=2)


class AgentOutageTests(unittest.TestCase):
    def setUp(self):
        self.routes = set()
        self.fail_add = False
        self.fail_delete = False
        self.timers = []
        agent.set_state("connected", "lab-02")
        self.addCleanup(agent.set_state, "disconnected")
        for module, name, kwargs in (
            (agent, "run", {"side_effect": self.route_command}),
            (agent, "wireguard_counters", {"return_value": ("2026-01-01T00:00:00Z", 10, 20)}),
            (agent, "firewall_verified", {"return_value": True}),
            (agent.threading, "Timer", {"side_effect": self.make_timer}),
        ):
            override = patch.object(module, name, **kwargs)
            setattr(self, name, override.start())
            self.addCleanup(override.stop)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.fail_delete = False
        agent.restore_outage()

    def make_timer(self, delay, callback, args):
        timer = Mock(delay=delay, callback=callback, args=args)
        self.timers.append(timer)
        return timer

    def route_command(self, *args, **kwargs):
        if args[4] == "show":
            address = args[args.index("exact") + 1].split("/")[0]
            self.assertEqual(args[-4:], ("proto", agent.OUTAGE_PROTOCOL, "type", "blackhole"))
            rows = [{"dst": address, "metric": agent.OUTAGE_METRIC}] if address in self.routes else []
            return SimpleNamespace(stdout=json.dumps(rows))
        action, prefix = args[3], args[5]
        self.assertEqual(args[4], "blackhole")
        self.assertEqual(args[6:], ("table", "main", "proto", agent.OUTAGE_PROTOCOL,
                                    "metric", str(agent.OUTAGE_METRIC)))
        self.assertTrue(prefix.endswith("/32"))
        address = prefix.split("/")[0]
        self.assertIn(address, agent.GATEWAY_IPS)
        if action == "add":
            self.routes.add(address)
            if self.fail_add:
                raise subprocess.TimeoutExpired("ip", 3)
        elif action == "del":
            if not self.fail_delete:
                self.routes.discard(address)
        else:
            self.fail("Unexpected route operation")

    def test_only_active_peer_is_affected_and_restore_is_idempotent(self):
        code, outage = agent.start_outage("lab-02")
        self.assertEqual(code, 200)
        self.assertTrue(outage["active"])
        self.assertEqual((datetime.fromisoformat(outage["expires_at"]) -
                          datetime.fromisoformat(outage["started_at"])).total_seconds(), 60)
        self.assertEqual(self.routes, {agent.GATEWAYS["lab-02"]["ip"]})
        self.assertEqual(self.timers[0].delay, 60)
        self.timers[0].start.assert_called_once()
        self.assertEqual(agent.outage_status(), outage)
        self.assertEqual(agent.start_outage("lab-02")[0], 409)
        self.assertEqual(agent.benchmark("lab-02")[0], 409)
        agent.set_state("connected", "lab-01")
        self.assertEqual(agent.start_outage("lab-01")[0], 409)
        self.assertEqual(agent.restore_outage(), (200, {"active": False, "gateway_id": None,
                                                         "started_at": None, "expires_at": None}))
        self.assertFalse(self.routes)
        self.timers[0].cancel.assert_called_once()
        self.assertEqual(agent.restore_outage()[0], 200)

    def test_expiry_ignores_canceled_timer_and_retries_failed_cleanup(self):
        agent.start_outage("lab-02")
        old = self.timers[0]
        agent.restore_outage()
        agent.start_outage("lab-02")
        old.callback(*old.args)
        self.assertTrue(agent.outage_status()["active"])
        self.fail_delete = True
        current = self.timers[-1]
        current.callback(*current.args)
        self.assertTrue(agent.outage_status()["active"])
        self.assertEqual(self.timers[-1].delay, 1)
        retry = self.timers[-1]
        self.fail_delete = False
        retry.callback(*retry.args)
        self.assertFalse(self.routes)
        self.assertFalse(agent.outage_status()["active"])

    def test_add_timeout_rolls_back_route_and_timer(self):
        self.fail_add = True
        self.assertEqual(agent.start_outage("lab-02")[0], 503)
        self.assertFalse(self.routes)
        self.assertFalse(agent.outage_status()["active"])
        self.timers[0].cancel.assert_called_once()

    def test_invalid_or_unprotected_fault_requests_are_rejected(self):
        for invalid in ("172.29.240.11", "lab-04", None, ["lab-01"]):
            self.assertEqual(agent.start_outage(invalid)[0], 400)
        self.assertEqual(agent.start_outage("lab-03")[0], 409)
        with agent.BENCHMARK_LOCK:
            self.assertEqual(agent.start_outage("lab-02")[0], 409)
        self.firewall_verified.return_value = False
        self.assertEqual(agent.start_outage("lab-02")[0], 409)
        agent.set_state("disconnected")
        self.assertEqual(agent.start_outage("lab-02")[0], 409)
        self.assertFalse(self.routes)
        self.assertFalse(self.timers)

    def test_disconnect_and_restart_clean_only_tagged_routes(self):
        agent.start_outage("lab-02")
        with patch.object(agent, "clean_tunnel"), patch.object(agent, "set_dns"), \
             patch.object(agent, "ORIGINAL_DNS"), patch.object(agent, "remove_firewall"), \
             patch.object(agent, "status", return_value={"state": "disconnected"}):
            self.assertEqual(agent.disconnect()[0], 200)
        self.assertFalse(agent.outage_status()["active"])
        self.assertFalse(self.routes)
        self.routes.update([agent.GATEWAYS["lab-01"]["ip"], agent.GATEWAYS["lab-03"]["ip"], "172.29.240.99"])
        agent.cleanup_stale_outages()
        self.assertEqual(self.routes, {"172.29.240.99"})

    def test_http_requires_auth_and_rejects_extra_fields(self):
        for path, data in (("/lab/outage", {"gateway_id": "lab-02", "duration": 120}),
                           ("/lab/outage", {"gateway_id": "lab-02", "ip": "172.29.240.10"}),
                           ("/lab/restore", {"gateway_id": "lab-02"})):
            body = json.dumps(data).encode()
            request = object.__new__(agent.Handler)
            request.path = path
            request.headers = {"Content-Length": str(len(body))}
            request.rfile = BytesIO(body)
            request.send_json = Mock()
            request.do_POST()
            self.assertEqual(request.send_json.call_args.args[0], 401)
            request.headers["Authorization"] = "Bearer " + agent.TOKEN
            request.do_POST()
            self.assertEqual(request.send_json.call_args.args[0], 400)
        self.assertFalse(self.routes)


if __name__ == "__main__":
    unittest.main()
