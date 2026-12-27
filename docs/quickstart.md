# From zero to a reproducible circuit check

This tutorial uses only the two-resistor synthetic divider included in this project. It does not install a vendor application, change Codex settings automatically, or ask you to publish a private circuit.

1. Download the source from the [release page](https://github.com/sy12666/multisim-mcp-bridge/releases) or clone this repository. Run:

   ```powershell
   python -B -X utf8 multisim_mcp_server.py --doctor
   python -B -X utf8 -m unittest -v test_protocol test_safety test_independent_regressions
   ```

   Doctor checks prerequisites without launching Multisim. If 32-bit COM is unavailable, the offline tests can still run, but actual simulation needs your licensed Multisim. Do not treat a prerequisite check as proof of license activation.

2. Generate optional local MCP configuration with `python -B -X utf8 multisim_mcp_server.py --print-config`. Review the paths before adding it to your own client. Choose a dedicated private output folder. For the strongest input restriction, set `MULTISIM_MCP_INPUT_ROOT` to an existing folder of approved inputs, and copy the synthetic fixture into that folder yourself. Use a private ASCII SPICE temp path without spaces. Save and close unrelated Multisim work before any live test.

3. Start a fresh MCP client session. First ask it to list tools without opening Multisim. Then request this exact example (replace with the absolute path to your approved copy):

   ```json
   {
     "name": "multisim_run_spice_netlist",
     "arguments": {
       "netlist_path": "D:/approved-circuits/voltage-divider.cir",
       "commands": ["dc V1 0 5 0.05", "print $out"]
     }
   }
   ```

   If the client requests approval for a local application action, review the file and output scope before approving.

4. Inspect the structured result. At minimum, the 101 requested points should all appear, and the first and last rows should be `[0.0, 0.0]` and `[5.0, 2.5]`. The bridge checks the sweep axis and duplicate/missing results; a malformed or incomplete table is an error, not a successful result.

   ![Actual simulated equal-resistor divider](evidence/divider-dc-sweep.svg)

   [Recorded result from actual Multisim 14.3 simulation](evidence/divider-dc-sweep.json). It is a software-simulation result, not a measurement from a physical board.

5. If a tool fails, use the repository's bug-report template. Include the bridge version, OS, sanitized diagnostics, a publishable synthetic fixture, expected vs actual behavior, and whether you ran an offline or real Multisim test. Never include credentials, personal paths or an unpublished schematic.

For the full official-SDK and optional actual session-isolation verifier, see [verification.md](verification.md). The bridge does not automatically draw native schematic components or certify a design for manufacturing.
