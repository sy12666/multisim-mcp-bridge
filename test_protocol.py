"""Offline protocol checks. Never invokes the PowerShell worker or Multisim."""
import json
import os
import tempfile
import tomllib
from pathlib import Path
import subprocess
import sys
import unittest

SERVER = Path(__file__).resolve().with_name("multisim_mcp_server.py")
TOOLS = {"multisim_connect", "multisim_export_circuit",
         "multisim_run_ac_single_frequency", "multisim_run_spice_netlist"}


def messages(version):
    return [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": version, "capabilities": {},
                    "clientInfo": {"name": "offline-client", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "ping"},
        {"jsonrpc": "2.0", "id": 4, "method": "不存在"},
    ]


def run(payload):
    return subprocess.run([sys.executable, "-B", str(SERVER)], input=payload,
                          capture_output=True, timeout=10)


def line_payload(msgs):
    return b"".join(json.dumps(m, ensure_ascii=False).encode("utf-8") + b"\n" for m in msgs)


def framed_payload(msgs):
    out = []
    for m in msgs:
        b = json.dumps(m, ensure_ascii=False).encode("utf-8")
        out.append(f"Content-Length: {len(b)}\r\n\r\n".encode("ascii") + b)
    return b"".join(out)


def framed_responses(data):
    out = []
    while data:
        header, body = data.split(b"\r\n\r\n", 1)
        n = int(header.split(b":", 1)[1].strip())
        out.append(json.loads(body[:n]))
        data = body[n:]
    return out


class Protocol(unittest.TestCase):
    def check_replies(self, replies, version):
        self.assertEqual([m["id"] for m in replies], [1, 2, 3, 4])
        self.assertEqual(replies[0]["result"]["protocolVersion"], version)
        self.assertEqual({t["name"] for t in replies[1]["result"]["tools"]}, TOOLS)
        self.assertEqual(replies[2]["result"], {})
        self.assertEqual(replies[3]["error"]["code"], -32601)
        self.assertIn("不存在", replies[3]["error"]["message"])

    def test_latest_newline(self):
        r = run(line_payload(messages("2025-11-25")))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, b"")
        self.check_replies([json.loads(l) for l in r.stdout.splitlines()], "2025-11-25")

    def test_previous_newline(self):
        r = run(line_payload(messages("2025-06-18")))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.check_replies([json.loads(l) for l in r.stdout.splitlines()], "2025-06-18")

    def test_unknown_negotiation(self):
        r = run(line_payload(messages("1900-01-01")))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.check_replies([json.loads(l) for l in r.stdout.splitlines()], "2025-11-25")

    def test_legacy(self):
        r = run(framed_payload(messages("2024-11-05")))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.check_replies(framed_responses(r.stdout), "2024-11-05")

    def test_bad_json(self):
        r = run(b"{not json}\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, b"")
        self.assertIn(b"Invalid MCP message", r.stderr)

    def test_truncated_legacy(self):
        r = run(b"Content-Length: 100\r\n\r\n{}")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, b"")

    def test_mixed_transports(self):
        r = run(line_payload(messages("2025-11-25")[:1]) +
                framed_payload(messages("2024-11-05")[2:3]))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(b"Cannot mix", r.stderr)
        self.assertEqual(len(r.stdout.splitlines()), 1)

    def test_invalid_tool_argument_is_mcp_tool_error_and_session_survives(self):
        requests = messages("2025-11-25")[:2] + [
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "multisim_connect", "arguments": {"unexpected": "value"}}},
            {"jsonrpc": "2.0", "id": 3, "method": "ping"},
        ]
        r = run(line_payload(requests))
        self.assertEqual(r.returncode, 0, r.stderr)
        replies = [json.loads(line) for line in r.stdout.splitlines()]
        self.assertTrue(replies[1]["result"]["isError"])
        self.assertFalse(replies[1]["result"]["structuredContent"]["ok"])
        self.assertEqual(replies[2]["result"], {})

    def test_unknown_tool_is_invalid_params(self):
        requests = messages("2025-11-25")[:1] + [
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "missing", "arguments": {}}},
        ]
        r = run(line_payload(requests))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout.splitlines()[-1])["error"]["code"], -32602)

    def test_doctor_is_read_only_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "not-created"
            env = dict(os.environ, MULTISIM_MCP_OUTPUT_ROOT=str(output))
            r = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SERVER), "--doctor"],
                               capture_output=True, timeout=10, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            report = json.loads(r.stdout)
            self.assertTrue(report["workerPresent"])
            self.assertFalse(report["liveConnectionOrLicenseVerified"])
            self.assertFalse(output.exists())

    def test_config_is_parseable_toml_and_does_not_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "results with spaces"
            env = dict(os.environ, MULTISIM_MCP_OUTPUT_ROOT=str(output))
            r = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SERVER), "--print-config"],
                               capture_output=True, timeout=10, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            config = tomllib.loads(r.stdout.decode("utf-8"))["mcp_servers"]["multisim_bridge"]
            self.assertEqual(Path(config["args"][0]).resolve(), SERVER.resolve())
            self.assertEqual(Path(config["env"]["MULTISIM_MCP_OUTPUT_ROOT"]).resolve(), output.resolve())
            self.assertFalse(output.exists())

    def test_config_includes_explicit_input_root_when_configured(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, MULTISIM_MCP_INPUT_ROOT=tmp)
            r = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SERVER), "--print-config"],
                               capture_output=True, timeout=10, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            config = tomllib.loads(r.stdout.decode("utf-8"))["mcp_servers"]["multisim_bridge"]
            self.assertEqual(Path(config["env"]["MULTISIM_MCP_INPUT_ROOT"]).resolve(), Path(tmp).resolve())

    def test_blank_eof(self):
        r = run(b"\n\r\n")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, b"")


if __name__ == "__main__":
    unittest.main(verbosity=2)
