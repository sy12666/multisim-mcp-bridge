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

The source sample and these vendor-derived output files are intentionally not included in the repository. The raw local QA artifacts remain on the maintainer's computer. This is an actual single-machine test, not a hardware measurement, not an independent user test, and not evidence for arbitrary circuit correctness. At this initial verification check CI had not run; see the subsequent cross-platform maintenance result below.

## Concurrent-session preservation check

NI documents that OpenFile and NewFile close the previously opened design within their automation session; it also documents that Connect starts a distinct Multisim instance for each MultisimApp object:
https://www.ni.com/docs/en-US/bundle/multisim/page/topics/openfile.html
https://www.ni.com/docs/en-US/bundle/multisim/page/topics/newfile.html
https://www.ni.com/docs/en-US/bundle/multisim/page/topics/connect.html

Additional actual verification on December 27: a separate 32-bit PowerShell COM client held a **disposable copy** of the locally installed NI sample open as instance A. Using the documented indexed RLCValue property, the test changed R1 from 1,000 to 1,123 ohms without saving; its input SHA-256 was unchanged. While A was held open, a different official SDK client (B) performed the complete four-tool live workflow, opening its own isolated copy and running the 2.5 V SPICE fixture. All B checks passed. The test then queried A's original COM circuit object: R1 still equaled 1,123 ohms, circuit filename was unchanged, and the disk hash still matched. The test closed only its own disposable instance. This confirms separate automation-object isolation on this tested Multisim 14.3 installation; it does not establish universal GUI/session behavior across versions.

To repeat safely, make a disposable copy of a supported local sample, use two separate automation clients, hold the first MultisimApp/MultisimCircuit reference and an unsaved test resistor change, run the documented SDK verifier in the second client, then verify first reference, value, and file hash. Never use an actual unsaved work design as a test fixture. Users should save unrelated work before running the bridge.

## 0.1.2 development maintenance

The first public Windows CI run failed three tests because Windows runner temporary directories had lexical aliases; the implementation resolves output roots before checking containment, but the tests compared unresolved paths. Canonicalizing the test root fixed the assertions. The subsequent Windows and Ubuntu CI run passed: https://github.com/sy12666/multisim-mcp-bridge/actions/runs/52045364766.

Additional ten offline tests cover valid and invalid bounded DC sweeps, structured MCP tool errors without connection loss, unknown tools, read-only doctor, and parseable machine-specific TOML config. The actual installed Multisim 14.3 returned all six DC sweep data pairs for the synthetic equal-resistor divider: (0,0), (1,0.5), (2,1), (3,1.5), (4,2), (5,2.5) V. The input copies and output directory isolation continue to apply.

The complete final SDK regression also passed connect, export, one-frequency AC, operating-point divider and both DC sweeps. The 101-point interval 0 to 5 V in 0.05 V increments returned all expected pairs (input x, output x/2), including points not present in the original truncated log excerpts. Duplicate echo rows were deduplicated; incomplete or conflicting tables and impossible sweep axes are rejected. Input sample and fixture hashes remained unchanged.

The final 0.1.2 development build also passed the disposable concurrent-instance preservation check while the second client ran both DC sweeps, preserving the first unsaved resistor value 1123 ohms and its disk hash.

## 0.1.3 development maintenance

NI's GetOutputData documentation describes the frequency/real/imaginary tuple: https://www.ni.com/docs/en-US/bundle/multisim/page/topics/getoutputdata.html. The live 1 kHz sample produced real 0.1008545597, imaginary -0.1713625100, magnitude 0.1988385074, phase -59.52127089 degrees, and -14.02999011 dB relative to one unit of the probe value. This is not a gain measurement; no input/output normalization was inferred. Partial, nonfinite, or frequency-mismatched results are rejected.

36 offline regression cases passed. A real SDK input-scope test rejected the local fixture outside the configured approved root before creating any run folder, then successfully ran the selected synthetic file in the approved root; both source hashes remained equal. The complete live regression including the 101-point sweep passed again.

### Reproduce the concurrent-session test safely

Review the test and save and close unrelated Multisim work first. Use only the installed vendor sample or another disposable sample with R1. The script refuses to start without an explicit disposable-test flag, copies the sample, changes R1 only in its own ephemeral automation instance, performs the separate SDK live checks, then checks the first object's R1, circuit identity and SHA-256. Its cleanup disconnects only the instance it created. Run 32-bit Windows PowerShell with the Python SDK venv described earlier:

```powershell
& "$env:WINDIR\SysWOW64\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -File .\verify_isolation.ps1 -PythonExe "D:/your-qa/.venv/Scripts/python.exe" -OutputRoot "D:/your-qa/results" -SpiceTempRoot "D:/your-qa/spice-temp" -ConfirmDisposable
```

Replace both paths with your own private writable directories (and review script execution policy; this project does not bypass it). The default vendor sample is used locally and not distributed. Do not run against unsaved work or untrusted files.

## 0.1.4 independent offline review

A separate reviewer reproduced four categories of bug on commit 48afeabf: precision false positives with near-identical DC points and near-zero AC frequencies; the Python timeout exception revealing its encoded request; inconsistent home-relative SPICE temp directory; and a changed source being copied after its original validation. Ten targeted regression cases now cover these issues and associated malformed worker/temporary path behavior. All 46 offline tests passed in the tagged release. The public example table records only the synthetic divider's 101 measured simulator points; it excludes source logs and private paths.

## Decimal DC sweep boundary checks

A separate real Multisim 14.3 check through the official MCP SDK on December 27, 2026 tested four additional synthetic divider sweeps. All requested values matched the ideal divider (maximum absolute output deviation 0 in the extracted data):

| Request | Observed rows | First and last input |
|---|---:|---|
| `dc V1 0.1 0.3 0.1` | 3 | 0.1, 0.3 |
| `dc V1 0.3 0.1 -0.1` | 3 | 0.3, 0.1 |
| `dc V1 0 0.3 0.01` | 31 | 0, 0.3 |
| `dc V1 0 0.3 0.08` | 4 | 0, 0.24 |

The final case deliberately does not request a point at 0.3: the next 0.08 increment would be 0.32. The source fixture SHA-256 was unchanged. The offline contract rejects missing or extra rows; the additional regression brings the main-branch suite to 47 tests, and the optional SDK live verifier now covers these cases. These are simulation results, not physical measurements.
