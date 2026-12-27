# Changelog

## 0.1.4 development release candidate — 2026-12-27
- Tighten DC axis validation, require distinguishable double-precision steps and a matching positive AC frequency.
- Suppress raw encoded argv on worker timeout and arbitrary invalid worker stdout.
- Resolve home-relative SPICE temporary paths uniformly and reject incompatible paths before creating directories.
- Revalidate the actual isolated SPICE copy if original contents change between preflight and copy.
- Ten independent synthetic regression tests (46 total); sanitized 101-point observed example and quickstart.

## 0.1.3 development release candidate — 2026-12-27
- Explicit frequency-domain complex probe values, magnitude, phase and dB relative to one; no conflation with gain.
- Optional resolved input scope and extension-alias checks, with actual rejection and permitted synthetic input verification.
- Added repeatable opt-in two-instance isolation test script.
- More defensive argument handling, finite numeric validation and explicit unsuccessful COM connection failure.
- Seven additional offline regression cases (36 total).

## 0.1.2 development release candidate — 2026-12-27
- Fixed Windows CI test path alias mismatches and disabled CI matrix fail-fast.
- Read-only `--doctor` and parseable `--print-config` for straightforward installation.
- Bounded DC source sweeps with complete numeric table; verified six-point and 101-point divider sweeps with real Multisim.
- Protocol tool failures return explicit MCP tool-error results and keep the session alive.
- Ten additional offline regressions (29 total).

## 0.1.1 development release candidate — 2026-12-27
- Standard UTF-8 newline-delimited MCP, legacy frame support, initialization version negotiation and ping.
- Validate arguments, isolate input copies and use unique output directories.
- Restrict SPICE commands and reject unsupported external-file directives and control blocks; stop on existing export files instead of overwriting.
- Verified 19 offline cases, official SDK handshake, actual Multisim 14.3 connection/export/1 kHz AC/DC divider.
- Bilingual onboarding, documented verification limits, CI configuration and contribution guidance.

## 0.1.0 — June 2026 private prototype
- Minimal local Python stdio server, 32-bit PowerShell COM bridge and four Multisim tools.
- Historical tests against the locally installed Multisim 14.3.
