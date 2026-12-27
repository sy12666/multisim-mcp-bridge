#!/usr/bin/env python3
"""Minimal stdio MCP server for NI Multisim 14.3."""

from __future__ import annotations

import argparse
import base64
import json
import math
import os
import re
import subprocess
import sys
import shutil
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
WORKER = ROOT / "multisim_worker.ps1"
DEFAULT_SAMPLE = (
    r"C:\Users\Public\Documents\National Instruments\Circuit Design Suite 14.3"
    r"\samples\Analyses\Pole Zero - Lowpass Filter.ms14"
)
DEFAULT_OUTPUT_DIR = ROOT / "runs"
POWERSHELL32 = (
    Path(os.environ.get("WINDIR", r"C:\Windows"))
    / "SysWOW64"
    / "WindowsPowerShell"
    / "v1.0"
    / "powershell.exe"
)


TOOLS: list[dict[str, Any]] = [
    {
        "name": "multisim_connect",
        "description": "Connect to Multisim 14.3 through the registered 32-bit COM interface and return version metadata.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "multisim_export_circuit",
        "description": "Open a Multisim circuit and export a PNG image, netlist, components, inputs, and outputs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sample_path": {
                    "type": "string",
                    "description": "Absolute path to a .ms14 circuit file.",
                    "default": DEFAULT_SAMPLE,
                },
                "output_dir": {
                    "type": "string",
                    "description": "Optional folder under MULTISIM_MCP_OUTPUT_ROOT; a fresh run folder is created.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "multisim_run_ac_single_frequency",
        "description": "Run a single-frequency AC analysis on an isolated copy; return raw complex probe value, frequency, magnitude, and phase (not gain). ",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sample_path": {
                    "type": "string",
                    "description": "Absolute path to a .ms14 circuit file.",
                    "default": DEFAULT_SAMPLE,
                },
                "output_name": {
                    "type": "string",
                    "description": "Output probe name returned by multisim_export_circuit.",
                    "default": "V(Probe_Vo)",
                },
                "frequency_hz": {
                    "type": "number",
                    "description": "AC analysis frequency in Hz.",
                    "default": 1000,
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "multisim_run_spice_netlist",
        "description": "Run a SPICE netlist through Multisim DoCommandLine and return the generated command/log files plus error lines.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "netlist_path": {
                    "type": "string",
                    "description": "Absolute path to a SPICE .cir netlist file.",
                },
                "commands": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Restricted commands: op and print, or one bounded dc source sweep followed by one print. DC sweep returns a complete structured table. No file or shell commands.",
                    "default": ["op"],
                },
                "output_dir": {
                    "type": "string",
                    "description": "Optional folder under MULTISIM_MCP_OUTPUT_ROOT; a fresh run folder is created.",
                },
                "wait_ms": {
                    "type": "integer",
                    "description": "Milliseconds to wait for Multisim to write the log.",
                    "default": 1500,
                },
            },
            "required": ["netlist_path"],
            "additionalProperties": False,
        },
    },
]


# Standard MCP uses UTF-8 newline-delimited JSON-RPC. Keep the legacy
# Content-Length framing available for the historical integration test.
_transport: str | None = None
SUPPORTED_PROTOCOLS = ("2025-11-25", "2025-06-18", "2024-11-05")
MAX_MESSAGE_BYTES = 8_388_608


def read_message() -> dict[str, Any] | None:
    global _transport
    first = sys.stdin.buffer.readline(MAX_MESSAGE_BYTES + 1)
    while first in (b"\r\n", b"\n"):
        first = sys.stdin.buffer.readline(MAX_MESSAGE_BYTES + 1)
    if not first:
        return None
    if len(first) > MAX_MESSAGE_BYTES:
        raise ValueError("MCP message exceeds 8 MiB")

    mode = "legacy" if first.lower().startswith(b"content-length:") else "newline"
    if _transport is not None and _transport != mode:
        raise ValueError("Cannot mix stdio framing modes in one session")
    _transport = mode
    if mode == "newline":
        return json.loads(first.decode("utf-8"))

    headers: dict[str, str] = {}
    line = first
    while line not in (b"\r\n", b"\n"):
        key, _, value = line.decode("ascii").partition(":")
        headers[key.strip().lower()] = value.strip()
        line = sys.stdin.buffer.readline()
        if not line:
            raise EOFError("Incomplete Content-Length header")
    length = int(headers["content-length"])
    if not 0 < length <= MAX_MESSAGE_BYTES:
        raise ValueError("Invalid Content-Length")
    body = sys.stdin.buffer.read(length)
    if len(body) != length:
        raise EOFError("Incomplete JSON-RPC request")
    return json.loads(body.decode("utf-8"))


def write_message(message: dict[str, Any]) -> None:
    body = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if _transport == "legacy":
        sys.stdout.buffer.write(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii"))
        sys.stdout.buffer.write(body)
    else:
        sys.stdout.buffer.write(body + b"\n")
    sys.stdout.buffer.flush()


def response(request_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def error_response(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def extract_json(stdout: str) -> dict[str, Any]:
    text = stdout.strip()
    if not text:
        raise RuntimeError("PowerShell worker produced no stdout")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        matches = re.findall(r"(\{.*\})", text, flags=re.DOTALL)
        if not matches:
            raise RuntimeError("PowerShell worker returned invalid JSON; raw output was not included")
        return json.loads(matches[-1])


def run_worker(action: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = json.dumps(
        {"action": action, "args": args or {}},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    encoded = base64.b64encode(payload).decode("ascii")

    try:
        completed = subprocess.run(
            [
                str(POWERSHELL32),
                "-NoProfile",
                "-File",
                str(WORKER),
                "-ActionJsonBase64",
                encoded,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        # TimeoutExpired.__str__ includes the entire command line, including
        # the reversible Base64 request. Never expose that to an MCP client.
        raise RuntimeError(f"Multisim worker timed out during {action} after 120 seconds; inspect the local application.") from None
    except UnicodeDecodeError:
        raise RuntimeError("PowerShell worker returned invalid UTF-8") from None

    result = extract_json(completed.stdout)
    if completed.returncode != 0 or not result.get("ok", False):
        detail = str(result.get("error") or "PowerShell worker failed")
        # Do not include arbitrary stderr, command arguments or encoded payloads.
        raise RuntimeError(detail[:500])
    return result


def finite_number(value: Any) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except (ValueError, OverflowError, TypeError):
        return False


def validate_arguments(name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
    schemas = {tool["name"]: tool["inputSchema"] for tool in TOOLS}
    if name not in schemas:
        raise ValueError(f"Unknown tool: {name}")
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be an object")
    props = schemas[name]["properties"]
    if set(arguments) - set(props):
        raise ValueError("Unexpected tool arguments")
    if set(schemas[name].get("required", ())) - set(arguments):
        raise ValueError("Missing required arguments")
    for key, value in arguments.items():
        typ = props[key]["type"]
        valid = (
            (typ == "string" and isinstance(value, str) and 0 < len(value) <= 4096)
            or (typ == "number" and finite_number(value))
            or (typ == "integer" and type(value) is int)
            or (typ == "array" and isinstance(value, list) and all(isinstance(v, str) for v in value))
        )
        if not valid:
            raise ValueError(f"Invalid value for {key}")
    return dict(arguments)


def approved_root() -> Path:
    return Path(os.environ.get("MULTISIM_MCP_OUTPUT_ROOT", str(DEFAULT_OUTPUT_DIR))).expanduser().resolve()


def new_run_dir(requested: str | None = None) -> Path:
    root = approved_root()
    parent = Path(requested).expanduser().resolve() if requested else root
    if not parent.is_relative_to(root):
        raise ValueError("output_dir must be inside MULTISIM_MCP_OUTPUT_ROOT")
    parent.mkdir(parents=True, exist_ok=True)
    if not parent.resolve().is_relative_to(root.resolve()):
        raise ValueError("Output folder resolves outside the approved root")
    return Path(tempfile.mkdtemp(prefix="run-", dir=parent))


def input_file(value: str, extension: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute() or path.suffix.lower() != extension:
        raise ValueError(f"An absolute {extension} file path is required")
    path = path.resolve()
    # A filename alias or symlink must not turn an approved extension into an
    # unrelated file. The optional owner-configured input root further scopes reads.
    if path.suffix.lower() != extension:
        raise ValueError("Resolved input must retain the requested circuit extension")
    configured = os.environ.get("MULTISIM_MCP_INPUT_ROOT")
    if configured:
        input_root = Path(configured).expanduser().resolve()
        if not input_root.is_dir() or not path.is_relative_to(input_root):
            raise ValueError("Input file must be within MULTISIM_MCP_INPUT_ROOT")
    if not path.is_file():
        raise ValueError(f"Input file does not exist: {path.name}")
    if path.stat().st_size > 50 * 1024 * 1024:
        raise ValueError("Input file exceeds 50 MiB")
    return path


def isolate_input(path: Path, run: Path) -> Path:
    target = run / ("input" + path.suffix.lower())
    shutil.copy2(path, target)
    return target


_PRINT_TOKEN = r"(?:\$[A-Za-z0-9_][A-Za-z0-9_.:#-]{0,63}|[viVI]\([A-Za-z0-9_][A-Za-z0-9_.:#-]{0,63}\))"
_PRINT_COMMAND = re.compile(r"print(?: +" + _PRINT_TOKEN + r"){1,16}", re.IGNORECASE)
_NUM = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?"
_DC_COMMAND = re.compile(r"dc +([viVI][A-Za-z0-9_]{0,63}) +(" + _NUM + r") +(" + _NUM + r") +(" + _NUM + r")", re.IGNORECASE)


def validated_dc_command(command: str) -> bool:
    match = _DC_COMMAND.fullmatch(command)
    if match is None:
        return False
    try:
        start, stop, step = map(Decimal, match.groups()[1:])
        if any(not x.is_finite() or abs(x) > Decimal("1000000") for x in (start, stop, step)):
            raise ValueError("DC sweep values must be finite and bounded")
        if step == 0 or (stop - start) / step < 0:
            raise ValueError("DC sweep step must be nonzero and point toward the stop value")
        ratio = (stop - start) / step
        if ratio > 1000:
            raise ValueError("DC sweep must have at most 1001 points")
        # The simulator and its API represent axes as doubles. Reject a nonzero
        # number that becomes zero, or adjacent requested points that map to the
        # same double; otherwise we could label a collapsed sweep as complete.
        if any(value != 0 and float(value) == 0 for value in (start, stop, step)):
            raise ValueError("DC arguments must be representable as nonzero double values")
        axis = [float(start + step * i) for i in range(int(ratio) + 1)]
        direction = 1 if step > 0 else -1
        if any(direction * (b - a) <= 0 for a, b in zip(axis, axis[1:])):
            raise ValueError("Adjacent DC sweep points must be distinguishable as doubles")
    except (InvalidOperation, ArithmeticError) as exc:
        raise ValueError("Invalid DC sweep") from exc
    return True


def safe_spice_commands(commands: list[str]) -> list[str]:
    if not 1 <= len(commands) <= 16:
        raise ValueError("Specify between one and sixteen SPICE commands")
    result = []
    for item in commands:
        if "\r" in item or "\n" in item or len(item) > 512:
            raise ValueError("Each SPICE command must be one short line")
        command = item.strip()
        if command.lower() != "op" and not _PRINT_COMMAND.fullmatch(command) and not validated_dc_command(command):
            raise ValueError("Only op, bounded dc sweeps, and print of named voltages/currents are supported")
        result.append(command)
    sweeps = [i for i, item in enumerate(result) if _DC_COMMAND.fullmatch(item)]
    if sweeps:
        if sweeps != [0] or len(result) != 2 or not _PRINT_COMMAND.fullmatch(result[1]):
            raise ValueError("A DC sweep must be followed by exactly one print command")
    return result


def parse_dc_sweep(log_text: str, commands: list[str]) -> dict[str, Any] | None:
    """Extract complete numeric table from local SPICE log, including duplicate echo rows."""
    if len(commands) != 2:
        return None
    match = _DC_COMMAND.fullmatch(commands[0])
    if match is None or not _PRINT_COMMAND.fullmatch(commands[1]):
        return None
    source, start, stop, step = match.groups()
    begin, end, delta = map(Decimal, (start, stop, step))
    expected = int((end - begin) / delta) + 1
    columns = [source] + commands[1].split()[1:]
    rows: dict[int, list[float]] = {}
    conflict = False
    for line in log_text.splitlines():
        fields = line.split()
        if len(fields) != len(columns) + 1 or not fields[0].isdigit():
            continue
        try:
            index = int(fields[0])
            values = [float(item) for item in fields[1:]]
        except ValueError:
            continue
        if index < 0 or index >= expected or not all(math.isfinite(v) for v in values):
            conflict = True
            continue
        if index in rows and rows[index] != values:
            conflict = True
        rows[index] = values
    complete = not conflict and sorted(rows) == list(range(expected))
    # Distinguish numerical table presence from expected physical results.
    # Require the first numeric column to agree with the requested sweep axis.
    if complete:
        # Keep the acceptance window below a quarter of the requested step.
        # Relative tolerance alone could accept repeated near-by axis values.
        for i in range(expected):
            target = float(begin + delta * i)
            tolerance = min(max(1e-8, abs(target) * 1e-6), abs(float(delta)) / 4)
            if not math.isclose(rows[i][0], target, rel_tol=0, abs_tol=tolerance):
                complete = False
                break
    return {"columns": columns, "expectedPoints": expected, "parsedPoints": len(rows),
            "complete": complete, "rows": [rows[i] for i in sorted(rows)]}


def read_dc_sweep_log(run: Path, commands: list[str]) -> dict[str, Any] | None:
    if not commands or not _DC_COMMAND.fullmatch(commands[0]):
        return None
    log = run / "spice.log"
    if not log.is_file() or log.resolve().parent != run.resolve():
        raise RuntimeError("DC sweep log missing or outside isolated run")
    if log.stat().st_size > 2 * 1024 * 1024:
        raise RuntimeError("DC sweep log exceeds 2 MiB")
    parsed = parse_dc_sweep(log.read_bytes().decode("ascii", errors="replace"), commands)
    if parsed is None or not parsed["complete"]:
        raise RuntimeError("DC sweep log did not contain a complete, consistent requested table")
    return parsed


# This is a restricted educational netlist subset, not a sandbox for arbitrary SPICE.
_ALLOWED_DIRECTIVES = {".end", ".op", ".model", ".param", ".options", ".temp", ".ic", ".nodeset"}
_ALLOWED_ELEMENTS = set("RLCVIEDFGHMQJBX")


def validate_spice_netlist(path: Path) -> None:
    raw = path.read_bytes()
    if len(raw) > 256 * 1024:
        raise ValueError("SPICE netlist exceeds 256 KiB")
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ValueError("SPICE netlist must be ASCII") from exc
    lines = text.splitlines()
    if not lines:
        raise ValueError("Empty SPICE netlist")
    # SPICE treats its first line as a title. Require a visible comment so
    # the real first device/directive is never silently skipped.
    if not lines[0].lstrip().startswith("*"):
        raise ValueError("SPICE netlist must begin with a title comment")
    ended = False
    active = 0
    for line in lines[1:]:
        value = line.strip()
        if not value or value.startswith("*"):
            continue
        if ended or len(value) > 1024 or any(ch in value for ch in (";", "!", "`", '"', "'", "\\", "|", "<", ">")):
            raise ValueError("Unsupported or potentially unsafe SPICE line")
        token = value.split()[0].lower()
        if token.startswith("."):
            if token not in _ALLOWED_DIRECTIVES:
                raise ValueError(f"Unsupported SPICE directive: {token}")
            if token == ".end":
                if value.lower() != ".end":
                    raise ValueError("The .end directive must stand alone")
                ended = True
        elif token[0].upper() not in _ALLOWED_ELEMENTS or len(token) < 2:
            raise ValueError("Unsupported SPICE element or continuation")
        else:
            active += 1
    if not ended or not active:
        raise ValueError("Netlist must contain elements followed by .end")


def spice_temp_root() -> Path:
    return Path(os.environ.get("MULTISIM_MCP_SPICE_TEMP_ROOT", tempfile.gettempdir())).expanduser().resolve()


def spice_temp_compatible(root: Path) -> bool:
    return str(root).isascii() and not any(c.isspace() for c in str(root))


def spice_temp_dir() -> Path:
    root = spice_temp_root()
    # Check before creating any directory. Doctor/config/runtime share the
    # same home expansion and path resolution.
    if not spice_temp_compatible(root):
        raise ValueError("Set MULTISIM_MCP_SPICE_TEMP_ROOT to a private ASCII path without spaces")
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="multisim-spice-", dir=root))


def describe_ac_result(result: dict[str, Any], requested_hz: float, probe: str) -> dict[str, Any]:
    """NI GetOutputData rows 0,1,2 are frequency, real, imaginary."""
    raw = result.get("data")
    if not result.get("ready") or not isinstance(raw, list) or len(raw) != 3:
        raise RuntimeError("AC output did not contain one complete complex sample")
    if any(not finite_number(value) for value in raw):
        raise RuntimeError("AC sample contains invalid numeric values")
    frequency, real, imaginary = map(float, raw)
    if frequency <= 0 or requested_hz <= 0 or not math.isclose(frequency, requested_hz, rel_tol=1e-9, abs_tol=0):
        raise RuntimeError("AC output frequency does not match the requested frequency")
    magnitude = math.hypot(real, imaginary)
    if not math.isfinite(magnitude):
        raise RuntimeError("AC magnitude exceeds a finite numeric value")
    return {
        "probe": probe,
        "frequencyHz": frequency,
        "real": real,
        "imaginary": imaginary,
        "magnitude": magnitude,
        "phaseDegrees": math.degrees(math.atan2(imaginary, real)) if magnitude else None,
        "decibelsRelativeToOne": 20 * math.log10(magnitude) if magnitude else None,
        "isGain": False,
        "note": "Magnitude uses the probe's units; dB is relative to a unit-magnitude reference, not circuit gain.",
    }


def call_tool(name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
    args = validate_arguments(name, arguments)

    if name == "multisim_connect":
        result = run_worker("connect", {})
    elif name in ("multisim_export_circuit", "multisim_run_ac_single_frequency"):
        path = input_file(args.get("sample_path", DEFAULT_SAMPLE), ".ms14")
        if name == "multisim_run_ac_single_frequency":
            frequency = args.get("frequency_hz", 1000)
            if not 0 < frequency <= 1e12:
                raise ValueError("frequency_hz must be positive and no greater than 1 THz")
            args.setdefault("output_name", "V(Probe_Vo)")
            args["frequency_hz"] = frequency
        run = new_run_dir(args.get("output_dir"))
        args["sample_path"] = str(isolate_input(path, run))
        if name == "multisim_export_circuit":
            args["output_dir"] = str(run)
            result = run_worker("export_circuit", args)
        else:
            result = run_worker("run_ac_single_frequency", args)
            result["acResult"] = describe_ac_result(result, args["frequency_hz"], args["output_name"])
        result["runDirectory"] = str(run)
    else:
        path = input_file(args["netlist_path"], ".cir")
        validate_spice_netlist(path)
        commands = safe_spice_commands(args.get("commands", ["op"]))
        wait_ms = args.get("wait_ms", 1500)
        if not 0 <= wait_ms <= 10_000:
            raise ValueError("wait_ms must be between 0 and 10000")
        run = new_run_dir(args.get("output_dir"))
        # Retain a complete, isolated copy; the worker uses its own transient
        # ASCII-path copy for compatibility with legacy Multisim.
        copied = isolate_input(path, run)
        # The source might change between the preflight and copy. Validate
        # the exact isolated artifact that will be sent to the worker, too.
        validate_spice_netlist(copied)
        args["netlist_path"] = str(copied)
        args["output_dir"] = str(run)
        args["temp_dir"] = str(spice_temp_dir())
        args["commands"] = commands
        args["wait_ms"] = wait_ms
        result = run_worker("run_spice_netlist", args)
        result["runDirectory"] = str(run)
        sweep = read_dc_sweep_log(run, commands)
        if sweep is not None:
            result["dcSweep"] = sweep

    return {
        "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}],
        "structuredContent": result,
    }


def handle_request(message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params")
    if params is None:
        params = {}

    if request_id is None:
        return None
    if not isinstance(params, dict):
        return error_response(request_id, -32602, "Request parameters must be an object")

    try:
        if method == "initialize":
            requested = params.get("protocolVersion")
            negotiated = requested if requested in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0]
            if _transport == "legacy":
                negotiated = "2024-11-05"
            return response(
                request_id,
                {
                    "protocolVersion": negotiated,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {
                        "name": "multisim-mcp-server",
                        "version": "0.1.4-dev",
                    },
                },
            )
        if method == "ping":
            return response(request_id, {})
        if method == "tools/list":
            return response(request_id, {"tools": TOOLS})
        if method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str) or name not in {tool["name"] for tool in TOOLS}:
                return error_response(request_id, -32602, "Unknown or missing tool name")
            try:
                result = call_tool(name, params.get("arguments"))
            except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                # MCP clients can display tool execution failures without treating
                # the entire JSON-RPC connection as failed.
                message_text = str(exc)
                result = {
                    "isError": True,
                    "content": [{"type": "text", "text": message_text}],
                    "structuredContent": {"ok": False, "error": message_text},
                }
            return response(request_id, result)
        return error_response(request_id, -32601, f"Method not found: {method}")
    except Exception as exc:
        return error_response(request_id, -32000, str(exc))


def check_com_registration() -> bool | None:
    """Inspect only the known 32-bit COM registration; never start Multisim."""
    if os.name != "nt":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"MultisimInterface.MultisimApp\CLSID",
                            0, winreg.KEY_READ | winreg.KEY_WOW64_32KEY) as key:
            value, _ = winreg.QueryValueEx(key, "")
            return bool(value)
    except FileNotFoundError:
        return False
    except OSError:
        return None


def doctor_report() -> dict[str, Any]:
    windows = os.name == "nt"
    com_registered = check_com_registration()
    spice_root = spice_temp_root()
    compatible_temp = spice_temp_compatible(spice_root)
    evidence = {
        "windows": windows,
        "pythonVersion": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "pythonSupported": sys.version_info >= (3, 12),
        "workerPresent": WORKER.is_file(),
        "powershell32Present": windows and POWERSHELL32.is_file(),
        "comRegistered32Bit": com_registered,
        "defaultSamplePresent": windows and Path(DEFAULT_SAMPLE).is_file(),
        "spiceTempPathCompatible": compatible_temp,
        "inputRootRestricted": bool(os.environ.get("MULTISIM_MCP_INPUT_ROOT")),
        "inputRootExists": (Path(os.environ["MULTISIM_MCP_INPUT_ROOT"]).expanduser().is_dir()
                            if os.environ.get("MULTISIM_MCP_INPUT_ROOT") else None),
    }
    evidence["prerequisitesDetected"] = all((windows, evidence["pythonSupported"], evidence["workerPresent"],
                                               evidence["powershell32Present"], com_registered is True))
    evidence["liveConnectionOrLicenseVerified"] = False
    evidence["note"] = "Read-only prerequisite check; no Multisim connection or license check was performed."
    return evidence


def config_example() -> str:
    # JSON-escaped strings are valid TOML basic strings for these paths.
    quote = lambda value: json.dumps(str(value), ensure_ascii=False)
    spice_root = spice_temp_root()
    return "\n".join((
        "# Review and optionally copy this into your own Codex config.toml.",
        "# This command does not modify any configuration.",
        "# Use a private, ASCII SPICE temp path without spaces.",
        "[mcp_servers.multisim_bridge]",
        "command = " + quote(Path(sys.executable).resolve().as_posix()),
        "args = [" + quote((ROOT / "multisim_mcp_server.py").as_posix()) + "]",
        "startup_timeout_sec = 20",
        "tool_timeout_sec = 150",
        "[mcp_servers.multisim_bridge.env]",
        "MULTISIM_MCP_OUTPUT_ROOT = " + quote(approved_root().as_posix()),
        "MULTISIM_MCP_SPICE_TEMP_ROOT = " + quote(spice_root.as_posix()),
        ("MULTISIM_MCP_INPUT_ROOT = " + quote(Path(os.environ["MULTISIM_MCP_INPUT_ROOT"]).expanduser().resolve().as_posix())
         if os.environ.get("MULTISIM_MCP_INPUT_ROOT") else '# Optional: MULTISIM_MCP_INPUT_ROOT = "D:/approved-circuits"'),
        "",
    ))


def main() -> int:
    if len(sys.argv) > 1:
        parser = argparse.ArgumentParser(description="Local Multisim MCP bridge")
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument("--doctor", action="store_true", help="Read-only prerequisite diagnostics")
        mode.add_argument("--print-config", action="store_true", help="Print optional local Codex TOML configuration")
        args = parser.parse_args()
        if args.doctor:
            print(json.dumps(doctor_report(), ensure_ascii=False, indent=2))
        else:
            print(config_example(), end="")
        return 0
    while True:
        try:
            message = read_message()
        except (ValueError, EOFError, KeyError, UnicodeError) as exc:
            print(f"Invalid MCP message: {exc}", file=sys.stderr)
            return 1
        if message is None:
            return 0
        if not isinstance(message, dict):
            print("Invalid MCP message: expected a JSON object", file=sys.stderr)
            return 1
        reply = handle_request(message)
        if reply is not None:
            write_message(reply)


if __name__ == "__main__":
    raise SystemExit(main())
