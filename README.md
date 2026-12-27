# Multisim MCP Bridge

[中文说明](README.zh-CN.md) · [5-minute quickstart](docs/quickstart.md) · [Verification](docs/verification.md) · [Contributing](CONTRIBUTING.md) · [Source releases](https://github.com/sy12666/multisim-mcp-bridge/releases)

A lightweight, local Model Context Protocol bridge for NI Multisim 14.3 on Windows. Connect an MCP-capable coding assistant to your licensed Multisim installation for reproducible, evidence-based electronics education and ordinary circuit-design review.

The bridge uses a standard Python process and a 32-bit PowerShell COM worker, so a separate 32-bit Python installation is not required. It contains no proprietary NI binaries or sample circuits and is not an official NI or OpenAI product.

## Quick start

Requirements: Windows, Python 3.12+ (3.11 may work but is not yet verified), NI Multisim 14.3 with a registered COM Automation Interface and a valid license. No Python runtime dependencies for the bridge itself.

1. Download or clone the repository. Keep it in a local folder, for example `D:/multisim-mcp-bridge`.
2. Review the source, security notes and [verification boundaries](docs/verification.md).
3. Run prerequisite diagnostics and offline tests from the repository root. Doctor checks the specific 32-bit COM registration but does not launch Multisim or verify its license:

   ```powershell
   python -B -X utf8 multisim_mcp_server.py --doctor
   python -B -X utf8 -m unittest -v test_protocol test_safety test_independent_regressions
   ```

4. To configure Codex, run `python -B -X utf8 multisim_mcp_server.py --print-config` for a machine-specific TOML snippet (it never modifies settings). Or use this example (`config.toml`):

   ```toml
   [mcp_servers.multisim_bridge]
   command = "python"
   args = ["D:/multisim-mcp-bridge/multisim_mcp_server.py"]
   startup_timeout_sec = 20
   tool_timeout_sec = 150

   [mcp_servers.multisim_bridge.env]
   MULTISIM_MCP_OUTPUT_ROOT = "D:/multisim-mcp-bridge/runs"
   MULTISIM_MCP_SPICE_TEMP_ROOT = "D:/multisim-mcp-bridge/spice-temp"
   ```

   Use paths you own; the SPICE temporary root must be a private ASCII path without spaces. Optionally set `MULTISIM_MCP_INPUT_ROOT` to an existing directory of only approved circuit files, for example `D:/approved-circuits`; then all resolved input paths must stay within it (copy a fixture there yourself). Do not change another user's directory permissions. The current Codex configuration reference is available [here](https://developers.openai.com/codex/config-reference). Start a fresh Codex session after configuring.

5. First request that the client list the tools, then connect to Multisim. If you accept the local action, ask it to run the repository's `fixtures/voltage-divider.cir` with the commands `["op", "print $out"]`. The analytical result is 2.5 V. You can also run `["dc V1 0 5 1", "print $out"]` using the same fixture: the sweep outputs 0, 0.5, 1, 1.5, 2 and 2.5 V. The result includes a complete numeric `dcSweep` table; a 101-point sweep was also validated beyond the log excerpt.

## Reproducible example

A real Multisim simulation of the included two-resistor divider produced 101 points. The [recorded numeric table](docs/evidence/divider-dc-sweep.json) contains only synthetic-circuit values, not private project logs.

![Observed DC divider sweep and ideal line](docs/evidence/divider-dc-sweep.svg)

## Tools

| Tool | Behavior |
|---|---|
| `multisim_connect` | Connect to the locally registered COM interface and report version. May start Multisim. |
| `multisim_export_circuit` | Open an isolated copy of a user-supplied .ms14; export a PNG, netlist and available component/probe metadata. |
| `multisim_run_ac_single_frequency` | Analyze an isolated .ms14 copy at an explicitly supplied, positive frequency and output probe; return raw real/imaginary values plus frequency, magnitude, phase and dB relative to one. This is a probe value, not automatically a gain. |
| `multisim_run_spice_netlist` | Run a restricted self-contained ASCII .cir file using operating-point, bounded DC source sweeps, and named-variable print commands. |

The export, AC and SPICE paths create unique run folders within a configured output root. They copy input files before opening them; they do not save changes to the original design. Unsupported arguments, writes outside that root, and unsupported SPICE commands/directives are rejected before invoking Multisim.

This is a local design aid, not a sandbox or a guarantee of circuit validity. Only use files you have permission to process; do not send private circuits or logs to remote clients. See [SECURITY.md](SECURITY.md).

## Current validation

On December 27, 2026, Windows / Python 3.12.10 and official MCP Python SDK 1.26.0:

- 46 offline unit/regression tests passed, including doctor, parseable config, bounded sweep validation, and MCP tool errors.
- Official SDK negotiated protocol 2025-11-25, listed all four tools and completed ping.
- A licensed, installed Multisim 14.3 connected successfully.
- A local NI sample copied into an isolated run produced a PNG and netlist.
- Its 1 kHz AC result matched the earlier reference data; the explicit probe magnitude was 0.1988385, phase -59.52127 degrees (dB relative to one, not gain).
- The original synthetic two-resistor voltage divider returned 2.5 V; six-point and 101-point DC sweeps returned the complete expected output for every input, including values beyond the log excerpt.
- Original input files had the same SHA-256 before and after the live run.
- A separate disposable automation instance with an unsaved resistor change retained its original circuit and in-memory value while the complete four-tool workflow ran in another client. The reproducible `verify_isolation.ps1` is provided and requires an explicit disposable-test flag.
- An actual SDK tool call outside the configured input root was rejected before any run folder was created; a permitted synthetic copy ran successfully.

See [verification notes](docs/verification.md) for reproduction instructions and limitations. The first cross-platform GitHub Actions run exposed a Windows test path alias mismatch; the normalized-path fix passed the subsequent [Windows + Ubuntu run](https://github.com/sy12666/multisim-mcp-bridge/actions/runs/52045364766). No claims of broad adoption or external contributions are made.

## Reliability maintenance

Independent synthetic review found small but important edge cases: nearly identical sweep-axis samples could look complete; timeout text could include encoded arguments; a home-relative temp path was inconsistent; and a netlist could change during copy. The new independent regressions verify those are rejected or handled consistently.

## Limits and next steps

This prototype does not generate native schematic layouts or draw wires, perform arbitrary SPICE command execution, modify original project files, or bypass NI licensing. Other Multisim versions, complex vendor project dependencies, and general-purpose simulation command coverage have not been validated. We welcome reports based on small, publishable circuits.

Original bridge prototype: June 2026. Historical reference and third-party provenance are documented in [NOTICE.md](NOTICE.md).
