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

    def test_valid_bounded_dc_sweep(self):
        for command in ("dc V1 0 5 1", "DC Idrive 1e-3 0 -1e-4", "dc V1 0 1 0.001"):
            with self.subTest(command=command):
                self.assertEqual(server.safe_spice_commands([command, "print $out"]), [command, "print $out"])

    def test_reject_invalid_or_oversized_dc_sweep(self):
        for command in ("dc V1 0 5 0", "dc V1 0 5 -1", "dc V1 5 0 1",
                        "dc V1 0 100 0.00001", "dc V1 0 1e99 1", "dc R1 0 5 1",
                        "dc V1 0 5 1; quit", "dc V1 0 5 NaN", "dc V1 0 5 1 extra"):
            with self.subTest(command=command):
                self.reject("multisim_run_spice_netlist", {"netlist_path": str(self.netlist), "commands": [command]})

    def test_dc_sweep_requires_single_print(self):
        for commands in (["dc V1 0 1 1"], ["dc V1 0 1 1", "op"],
                         ["op", "dc V1 0 1 1", "print $out"],
                         ["dc V1 0 1 1", "print $out", "print $in"]):
            self.reject("multisim_run_spice_netlist", {"netlist_path": str(self.netlist), "commands": commands})

    def test_parse_complete_dc_table_with_duplicate_rows(self):
        commands = ["dc V1 0 2 1", "print $out $in"]
        log = "header\n0 0 0 0\n0 0 0 0\n1 1 .5 1\n2 2 1 2\n2 2 1 2"
        parsed = server.parse_dc_sweep(log, commands)
        self.assertTrue(parsed["complete"])
        self.assertEqual(parsed["columns"], ["V1", "$out", "$in"])
        self.assertEqual(parsed["rows"], [[0, 0, 0], [1, .5, 1], [2, 1, 2]])

    def test_incomplete_or_conflicting_dc_table_not_success(self):
        commands = ["dc V1 0 2 1", "print $out"]
        for log in ("0 0 0\n2 2 1", "0 0 0\n1 1 .5\n1 1 .9\n2 2 1",
                    "0 0 0\n1 2 .5\n2 2 1"):
            with self.subTest(log=log):
                self.assertFalse(server.parse_dc_sweep(log, commands)["complete"])

    def test_call_returns_structured_dc_table(self):
        def mock_worker(action, args):
            folder = Path(args["output_dir"])
            (folder / "spice.log").write_text("0 0 0\n1 1 0.5\n2 2 1", encoding="ascii")
            return {"ok": True}
        self.worker.side_effect = mock_worker
        result = server.call_tool("multisim_run_spice_netlist", {"netlist_path": str(self.netlist),
                                  "commands": ["dc V1 0 2 1", "print $out"]})["structuredContent"]
        self.assertTrue(result["dcSweep"]["complete"])
        self.assertEqual(result["dcSweep"]["rows"][-1], [2, 1])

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
