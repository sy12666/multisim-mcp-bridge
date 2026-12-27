"""Optional verification via official MCP Python SDK (mcp==1.26.0).
Default mode only negotiates and lists tools; --live requires licensed Multisim.
"""
import argparse
import asyncio
import hashlib
import json
import math
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent
NAMES = {"multisim_connect", "multisim_export_circuit",
         "multisim_run_ac_single_frequency", "multisim_run_spice_netlist"}
DEFAULT_SAMPLE = Path(r"C:\Users\Public\Documents\National Instruments\Circuit Design Suite 14.3\samples\Analyses\Pole Zero - Lowpass Filter.ms14")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


async def run(live: bool, output_root: Path | None, spice_temp_root: Path | None):
    env = {}
    if output_root:
        env["MULTISIM_MCP_OUTPUT_ROOT"] = str(output_root.resolve())
    if spice_temp_root:
        env["MULTISIM_MCP_SPICE_TEMP_ROOT"] = str(spice_temp_root.resolve())
    params = StdioServerParameters(command=sys.executable, args=["-B", str(ROOT / "multisim_mcp_server.py")], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as client:
            init = await client.initialize()
            tools = await client.list_tools()
            assert {t.name for t in tools.tools} == NAMES
            await client.send_ping()
            print(json.dumps({"mode": "official SDK handshake", "protocol": init.protocolVersion,
                              "tools": sorted(t.name for t in tools.tools)}, ensure_ascii=False))
            if not live:
                return
            assert output_root is not None and spice_temp_root is not None, "Explicit QA output directories required"
            assert DEFAULT_SAMPLE.is_file(), "Local NI sample is unavailable"
            fixture = ROOT / "fixtures" / "voltage-divider.cir"
            original_hash = sha256(DEFAULT_SAMPLE)
            fixture_hash = sha256(fixture)
            async def call(name, arguments):
                response = await client.call_tool(name, arguments)
                assert not response.isError, response
                result = response.structuredContent
                assert result and result.get("ok"), result
                return result
            connect = await call("multisim_connect", {})
            assert connect["isConnected"] and "14.3" in connect["versionInfo"]
            print("PASS connect: Multisim 14.3")
            export = await call("multisim_export_circuit", {"sample_path": str(DEFAULT_SAMPLE)})
            assert export["imageExists"] and export["imageLength"] > 0
            assert export["netlistExists"] and export["netlistLength"] > 0
            assert set(export["components"]) == {"C1", "L1", "R1", "R2", "V1"}
            assert Path(export["imagePath"]).is_relative_to(output_root.resolve())
            assert Path(export["netlistPath"]).is_relative_to(output_root.resolve())
            print("PASS export: local NI sample copy; PNG and netlist generated")
            ac = await call("multisim_run_ac_single_frequency", {"sample_path": str(DEFAULT_SAMPLE),
                                                                "output_name": "V(Probe_Vo)", "frequency_hz": 1000})
            assert ac["ready"] and len(ac["data"]) == 3
            expected = (1000, 0.100854559671553, -0.171362510002557)
            assert all(math.isclose(float(a), b, rel_tol=1e-6, abs_tol=1e-8) for a, b in zip(ac["data"], expected))
            polar = ac["acResult"]
            assert polar["frequencyHz"] == 1000 and not polar["isGain"]
            assert math.isclose(polar["magnitude"], math.hypot(expected[1], expected[2]), rel_tol=1e-6)
            assert math.isclose(polar["phaseDegrees"], math.degrees(math.atan2(expected[2], expected[1])), rel_tol=1e-6)
            assert math.isclose(polar["decibelsRelativeToOne"], 20 * math.log10(math.hypot(expected[1], expected[2])), rel_tol=1e-6)
            print("PASS AC 1 kHz: " + json.dumps({"raw": ac["data"], "derived": polar}))
            spice = await call("multisim_run_spice_netlist", {"netlist_path": str(fixture),
                                                              "commands": ["op", "print $out"], "wait_ms": 1500})
            assert spice["logExists"] and spice["outputLogExists"] and not spice["errorLines"]
            assert "2.500000e+00" in spice["logExcerpt"] + spice["logTail"]
            print("PASS SPICE voltage divider: 2.5 V")
            sweep = await call("multisim_run_spice_netlist", {"netlist_path": str(fixture),
                                                              "commands": ["dc V1 0 5 1", "print $out"], "wait_ms": 1500})
            assert sweep["logExists"] and sweep["outputLogExists"] and not sweep["errorLines"]
            table = sweep["dcSweep"]
            assert table["complete"] and table["expectedPoints"] == table["parsedPoints"] == 6
            expected_rows = [[float(i), i / 2] for i in range(6)]
            assert table["rows"] == expected_rows
            print("PASS SPICE bounded DC sweep: " + json.dumps(table["rows"]))
            dense = await call("multisim_run_spice_netlist", {"netlist_path": str(fixture),
                                                              "commands": ["dc V1 0 5 0.05", "print $out"], "wait_ms": 1500})
            full = dense["dcSweep"]
            assert full["complete"] and full["expectedPoints"] == full["parsedPoints"] == 101
            assert all(math.isclose(row[0], i*.05, abs_tol=1e-6) and math.isclose(row[1], i*.025, abs_tol=1e-6)
                       for i, row in enumerate(full["rows"]))
            print("PASS 101-point DC sweep: complete structured data, including points beyond log excerpt")
            # Requested decimal endpoints, descending sweeps, and non-divisible
            # stops must follow the same explicit axis contract as the parser.
            boundary_cases = [
                ("dc V1 0.1 0.3 0.1", 3, 0.1, 0.3),
                ("dc V1 0.3 0.1 -0.1", 3, 0.3, 0.1),
                ("dc V1 0 0.3 0.01", 31, 0.0, 0.3),
                ("dc V1 0 0.3 0.08", 4, 0.0, 0.24),
            ]
            for command, count, first, last in boundary_cases:
                result = await call("multisim_run_spice_netlist", {
                    "netlist_path": str(fixture), "commands": [command, "print $out"], "wait_ms": 1500})
                table = result["dcSweep"]
                assert table["complete"] and table["expectedPoints"] == table["parsedPoints"] == count
                assert math.isclose(table["rows"][0][0], first, abs_tol=1e-9)
                assert math.isclose(table["rows"][-1][0], last, abs_tol=1e-9)
                assert all(math.isclose(y, x / 2, abs_tol=1e-9) for x, y in table["rows"])
                print(f"PASS DC boundary: {command}; {count} points, {first:g} to {last:g}")
            assert sha256(DEFAULT_SAMPLE) == original_hash and sha256(fixture) == fixture_hash
            print("PASS original sample and fixture SHA-256 unchanged")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--output-root", type=Path)
    parser.add_argument("--spice-temp-root", type=Path)
    args = parser.parse_args()
    asyncio.run(run(args.live, args.output_root, args.spice_temp_root))
