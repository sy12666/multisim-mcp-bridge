# Verification record — 2026-12-27

Environment: Windows, Python 3.12.10, PowerShell 32-bit COM bridge; MCP SDK 1.26.0; installed and licensed Multisim 14.3.

## Local checks

```powershell
python -B -X utf8 -m unittest -v test_protocol test_safety
```

19/19 passed. Eight cover standard and historical stdio, negotiation, non-ASCII messages, malformed/truncated input, and mixed transport. Eleven cover mocked worker behavior, isolated inputs/outputs, blocked unexpected arguments, file/command restrictions, invalid frequencies and preservation of existing files. Mocked tests are not proof that COM is working.

## Official-client checks

Create a separate QA environment and install the pinned client SDK, not into system Python:

```powershell
python -m venv .venv-qa
.\.venv-qa\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv-qa\Scripts\python.exe -B -X utf8 verify_sdk.py
```

Verified: negotiated 2025-11-25, listed four tools, ping passed. No COM call in default verifier.

To run optional actual Multisim verification on an installed and licensed copy, save your unrelated work and close any existing Multisim session first. Do not use a private project as the fixture.

```powershell
.\.venv-qa\Scripts\python.exe -B -X utf8 verify_sdk.py --live --output-root D:/your-private-qa/runs --spice-temp-root D:/your-private-qa/spice-temp
```

The verifier uses a local, installed NI sample (not redistributed) and the original synthetic resistor divider. The QA results were:

| Check | Observation |
|---|---|
| Version | Connected: Multisim 14.3 |
| Export | 23,721-byte PNG and 1,504-byte netlist from isolated NI sample copy |
| AC 1 kHz | returned [1000, 0.10085455967155332, -0.17136251000255676] |
| SPICE | two equal 1 kΩ resistors with 5 V input; output 2.5 V |
| Preservation | Local sample and original divider SHA-256 unchanged |

The source sample and these vendor-derived output files are intentionally not included in the repository. The raw local QA artifacts remain on the maintainer's computer. This is an actual single-machine test, not a hardware measurement, not an independent user test, and not evidence for arbitrary circuit correctness. CI configuration is present but public GitHub execution remains to be verified.

## Concurrent-session preservation check

NI documents that OpenFile and NewFile close the previously opened design within their automation session; it also documents that Connect starts a distinct Multisim instance for each MultisimApp object:
https://www.ni.com/docs/en-US/bundle/multisim/page/topics/openfile.html
https://www.ni.com/docs/en-US/bundle/multisim/page/topics/newfile.html
https://www.ni.com/docs/en-US/bundle/multisim/page/topics/connect.html

Additional actual verification on December 27: a separate 32-bit PowerShell COM client held a **disposable copy** of the locally installed NI sample open as instance A. Using the documented indexed RLCValue property, the test changed R1 from 1,000 to 1,123 ohms without saving; its input SHA-256 was unchanged. While A was held open, a different official SDK client (B) performed the complete four-tool live workflow, opening its own isolated copy and running the 2.5 V SPICE fixture. All B checks passed. The test then queried A's original COM circuit object: R1 still equaled 1,123 ohms, circuit filename was unchanged, and the disk hash still matched. The test closed only its own disposable instance. This confirms separate automation-object isolation on this tested Multisim 14.3 installation; it does not establish universal GUI/session behavior across versions.

To repeat safely, make a disposable copy of a supported local sample, use two separate automation clients, hold the first MultisimApp/MultisimCircuit reference and an unsaved test resistor change, run the documented SDK verifier in the second client, then verify first reference, value, and file hash. Never use an actual unsaved work design as a test fixture. Users should save unrelated work before running the bridge.
