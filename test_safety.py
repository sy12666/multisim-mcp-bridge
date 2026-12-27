"""Offline safety regressions; no COM or actual tool subprocesses."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import multisim_mcp_server as server


class Safety(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bridge-test-")
        self.addCleanup(self.temp.cleanup)
        # Windows runner temp paths may use 8.3 aliases or junctions.
        # The production code compares resolved paths; assert that same identity.
        self.root = Path(self.temp.name).resolve()
        self.approved = self.root / "runs"
        self.approved.mkdir()
        self.circuit = self.root / "source.ms14"
        self.circuit.write_bytes(b"dummy circuit for an offline mock")
        self.netlist = self.root / "divider.cir"
        self.netlist.write_text("* synthetic\nV1 IN 0 DC 5\nR1 IN OUT 1000\nR2 OUT 0 1000\n.END\n", encoding="ascii")
        self.env = patch.dict(os.environ, {"MULTISIM_MCP_OUTPUT_ROOT": str(self.approved), "MULTISIM_MCP_SPICE_TEMP_ROOT": str(self.root / "spice-temp")})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.worker = patch.object(server, "run_worker", return_value={"ok": True}).start()
        self.addCleanup(patch.stopall)

    def reject(self, name, arguments):
        with self.assertRaises((ValueError, RuntimeError)):
            server.call_tool(name, arguments)
        self.worker.assert_not_called()

    def test_export_isolated_circuit_and_unique_output(self):
        for _ in range(2):
            server.call_tool("multisim_export_circuit", {"sample_path": str(self.circuit)})
        first, second = [call.args[1] for call in self.worker.call_args_list]
        a, b = Path(first["output_dir"]), Path(second["output_dir"])
        self.assertNotEqual(a, b)
        self.assertTrue(a.is_relative_to(self.approved))
        self.assertTrue(b.is_relative_to(self.approved))
        self.assertNotEqual(Path(first["sample_path"]), self.circuit)
        self.assertEqual(Path(first["sample_path"]).read_bytes(), self.circuit.read_bytes())

    def test_ac_isolated(self):
        server.call_tool("multisim_run_ac_single_frequency", {"sample_path": str(self.circuit), "frequency_hz": 1000})
        args = self.worker.call_args.args[1]
        self.assertNotEqual(Path(args["sample_path"]), self.circuit)
        self.assertEqual(Path(args["sample_path"]).read_bytes(), self.circuit.read_bytes())

    def test_outside_root_rejected(self):
        self.reject("multisim_export_circuit", {"sample_path": str(self.circuit), "output_dir": str(self.root / "outside")})

    def test_unrecognized_argument_rejected(self):
        self.reject("multisim_run_spice_netlist", {"netlist_path": str(self.netlist), "temp_dir": str(self.root / "outside")})

    def test_invalid_input_extension(self):
        self.reject("multisim_export_circuit", {"sample_path": str(self.netlist)})

    def test_bad_frequency(self):
        for value in (0, -100, float("nan"), True, 1e15, "1000"):
            self.reject("multisim_run_ac_single_frequency", {"sample_path": str(self.circuit), "frequency_hz": value})

    def test_safe_spice(self):
        server.call_tool("multisim_run_spice_netlist", {"netlist_path": str(self.netlist), "commands": ["op", "print $out"]})
        args = self.worker.call_args.args[1]
        self.assertNotEqual(Path(args["netlist_path"]), self.netlist)
        self.assertEqual(Path(args["netlist_path"]).read_bytes(), self.netlist.read_bytes())
        self.assertTrue(Path(args["output_dir"]).is_relative_to(self.approved))
        self.assertEqual(args["commands"], ["op", "print $out"])

    def test_invalid_spice_commands(self):
        for command in ("shell dir", "source something", "write otherfile", "op; quit", "op\nquit", "print $out > log.txt"):
            self.reject("multisim_run_spice_netlist", {"netlist_path": str(self.netlist), "commands": [command]})

    def test_external_netlist_directive(self):
        self.netlist.write_text("* synthetic\n.include private.lib\n.END\n", encoding="ascii")
        self.reject("multisim_run_spice_netlist", {"netlist_path": str(self.netlist)})

    def test_control_netlist_directive(self):
        self.netlist.write_text("* synthetic\n.control\nshell dir\n.endc\n.END\n", encoding="ascii")
        self.reject("multisim_run_spice_netlist", {"netlist_path": str(self.netlist)})

    def test_approved_subdir_preserves_existing_artifacts(self):
        sub = self.approved / "existing"
        sub.mkdir()
        sentinel = sub / "circuit.png"
        sentinel.write_bytes(b"keep")
        server.call_tool("multisim_export_circuit", {"sample_path": str(self.circuit), "output_dir": str(sub)})
        self.assertEqual(sentinel.read_bytes(), b"keep")
        output = Path(self.worker.call_args.args[1]["output_dir"])
        self.assertTrue(output.is_relative_to(sub))
        self.assertNotEqual(output, sub)


if __name__ == "__main__":
    unittest.main(verbosity=2)
