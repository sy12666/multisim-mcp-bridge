"""Independent offline evidence for branch 48afeab; all inputs synthetic."""
import json
import os
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

import multisim_mcp_server as server


class IndependentRegressions(unittest.TestCase):
    def test_dc_axes_must_distinguish_requested_points(self):
        commands = ['dc V1 1 1.000001 0.0000005', 'print $out']
        self.assertFalse(server.parse_dc_sweep('0 1 0.5\n1 1 0.5\n2 1 0.5', commands)['complete'])
        self.assertTrue(server.parse_dc_sweep('0 1 .5\n1 1.0000005 .5\n2 1.000001 .5', commands)['complete'])

    def test_dc_axis_must_distinguish_large_offset(self):
        commands = ['dc V1 999999 1000000 0.5', 'print $out']
        self.assertFalse(server.parse_dc_sweep('0 999999 1\n1 999999 1\n2 999999 1', commands)['complete'])
        self.assertTrue(server.parse_dc_sweep('0 999999 1\n1 999999.5 1\n2 1000000 1', commands)['complete'])

    def test_dc_decimal_boundary_contract(self):
        cases = [
            ("dc V1 0.1 0.3 0.1", [0.1, 0.2, 0.3]),
            ("dc V1 0.3 0.1 -0.1", [0.3, 0.2, 0.1]),
            ("dc V1 0 0.3 0.01", [i / 100 for i in range(31)]),
            ("dc V1 0 0.3 0.08", [0.0, 0.08, 0.16, 0.24]),
        ]
        for command, axis in cases:
            with self.subTest(command=command):
                commands = [command, "print $out"]
                self.assertEqual(server.safe_spice_commands(commands), commands)
                lines = [f"{i} {x:.10g} {x/2:.10g}" for i, x in enumerate(axis)]
                result = server.parse_dc_sweep("\n".join(lines), commands)
                self.assertTrue(result["complete"])
                self.assertEqual(result["parsedPoints"], len(axis))
                self.assertEqual(result["rows"][-1][0], axis[-1])
                self.assertFalse(server.parse_dc_sweep("\n".join(lines[:-1]), commands)["complete"])
                self.assertFalse(server.parse_dc_sweep("\n".join(lines + [f"{len(axis)} 0.3 0.15"]), commands)["complete"])

    def test_dc_step_cannot_underflow_to_zero(self):
        with self.assertRaises(ValueError):
            server.safe_spice_commands(['dc V1 0 0 1e-999', 'print $out'])

    def test_dc_adjacent_double_values_must_be_distinguishable(self):
        with self.assertRaises(ValueError):
            server.safe_spice_commands(['dc V1 1 1.00000000000000001 0.00000000000000001', 'print $out'])

    def test_ac_result_must_have_matching_positive_frequency(self):
        for f in (0, -1e-13, 1e-13):
            with self.subTest(f=f), self.assertRaises(RuntimeError):
                server.describe_ac_result({'ready': True, 'data': [f, 3, 4]}, 5e-13, 'V(mock)')
        result = server.describe_ac_result({'ready': True, 'data': [5e-13, 3, 4]}, 5e-13, 'V(mock)')
        self.assertEqual(result['magnitude'], 5)

    def test_worker_timeout_does_not_include_the_encoded_request(self):
        with tempfile.TemporaryDirectory(prefix='qa-', dir='.') as t:
            root=Path(t).resolve()
            source=root/'synthetic.ms14'
            source.write_bytes(b'dummy offline circuit')
            captured={}
            def timeout(argv, **kwargs):
                captured['encoded']=argv[-1]
                raise subprocess.TimeoutExpired(argv, kwargs['timeout'])
            with patch.dict(os.environ, {'MULTISIM_MCP_OUTPUT_ROOT':str(root/'runs'), 'MULTISIM_MCP_INPUT_ROOT':str(root)}), patch.object(server.subprocess,'run',side_effect=timeout):
                response=server.handle_request({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'multisim_run_ac_single_frequency','arguments':{'sample_path':str(source),'output_name':'V(synthetic-probe)','frequency_hz':1000}}})
            self.assertTrue(response['result']['isError'])
            error_text=json.dumps(response,ensure_ascii=False)
            self.assertNotIn(captured['encoded'],error_text)
            self.assertIn('timed out',error_text.lower())

    def test_spice_validates_the_actual_isolated_copy(self):
        with tempfile.TemporaryDirectory(prefix='qa-', dir='.') as t:
            root = Path(t).resolve()
            source = root / 'synthetic.cir'
            source.write_text('* demo\nV1 in 0 DC 1\nR1 in 0 1000\n.end\n', encoding='ascii')
            original_copy = server.isolate_input
            def changed_copy(path, run):
                path.write_text('* concurrent edit\nV1 in 0 DC 1\n.unsupported\n.end\n', encoding='ascii')
                return original_copy(path, run)
            with patch.dict(os.environ, {'MULTISIM_MCP_OUTPUT_ROOT':str(root/'runs'), 'MULTISIM_MCP_SPICE_TEMP_ROOT':str(root/'temp'), 'MULTISIM_MCP_INPUT_ROOT':str(root)}), patch.object(server, 'isolate_input', side_effect=changed_copy), patch.object(server, 'run_worker', return_value={'ok':True}) as worker:
                with self.assertRaises(ValueError):
                    server.call_tool('multisim_run_spice_netlist', {'netlist_path':str(source), 'commands':['op']})
                worker.assert_not_called()

    def test_home_relative_temp_root_matches_printed_config(self):
        with tempfile.TemporaryDirectory(prefix='qa-', dir='.') as t:
            root=Path(t).resolve()
            home=root/'home'; home.mkdir()
            cwd=root/'cwd'; cwd.mkdir()
            original=Path.cwd()
            try:
                os.chdir(cwd)
                with patch.dict(os.environ, {'USERPROFILE':str(home),'HOME':str(home),'MULTISIM_MCP_SPICE_TEMP_ROOT':'~/spice-temp'}):
                    config=tomllib.loads(server.config_example())['mcp_servers']['multisim_bridge']['env']
                    expected=Path(config['MULTISIM_MCP_SPICE_TEMP_ROOT']).resolve()
                    self.assertEqual(server.spice_temp_root(), expected)
                    if server.spice_temp_compatible(expected):
                        run=server.spice_temp_dir()
                        self.assertEqual(run.parent, expected)
                    else:
                        with self.assertRaises(ValueError):
                            server.spice_temp_dir()
                    self.assertFalse((cwd/'~').exists())
            finally:
                os.chdir(original)

    def test_incompatible_temp_path_does_not_create_directory(self):
        with tempfile.TemporaryDirectory() as t:
            bad = Path(t) / "space in path"
            with patch.dict(os.environ, {"MULTISIM_MCP_SPICE_TEMP_ROOT": str(bad)}):
                with self.assertRaises(ValueError):
                    server.spice_temp_dir()
                self.assertFalse(bad.exists())

    def test_invalid_worker_output_does_not_echo_arbitrary_text(self):
        with self.assertRaises(RuntimeError) as context:
            server.extract_json("synthetic private transcript not JSON")
        self.assertNotIn("synthetic private transcript", str(context.exception))


if __name__ == '__main__':
    unittest.main(verbosity=2)
