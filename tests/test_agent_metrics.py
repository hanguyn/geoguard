import importlib.util
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch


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


if __name__ == "__main__":
    unittest.main()
