#!/usr/bin/env python3
"""Minimal stdio MCP server for NI Multisim 14.3."""

from __future__ import annotations

import base64
import json
import math
import os
import re
import subprocess
import sys
import shutil
import tempfile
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
        "description": "Run a single-frequency AC analysis and return output data for one probe.",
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
                    "description": "Restricted commands: op and print of named node voltages/currents. No file or shell commands.",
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


def read_message() -> dict[str, Any] | None:
    global _transport
    first = sys.stdin.buffer.readline()
    while first in (b"\r\n", b"\n"):
        first = sys.stdin.buffer.readline()
    if not first:
        return None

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
    if not 0 < length <= 8_388_608:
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
            raise RuntimeError(f"PowerShell worker produced non-JSON stdout: {text}")
        return json.loads(matches[-1])


def run_worker(action: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = json.dumps(
        {"action": action, "args": args or {}},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    encoded = base64.b64encode(payload).decode("ascii")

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

    result = extract_json(completed.stdout)
    if completed.returncode != 0 or not result.get("ok", False):
        stderr = completed.stderr.strip()
        detail = result.get("error") or stderr or "PowerShell worker failed"
        raise RuntimeError(detail)
    return result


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
            or (typ == "number" and type(value) in (int, float) and math.isfinite(value))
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


def safe_spice_commands(commands: list[str]) -> list[str]:
    if not 1 <= len(commands) <= 16:
        raise ValueError("Specify between one and sixteen SPICE commands")
    result = []
    for item in commands:
        if "\r" in item or "\n" in item or len(item) > 512:
            raise ValueError("Each SPICE command must be one short line")
        command = item.strip()
        if command.lower() != "op" and not _PRINT_COMMAND.fullmatch(command):
            raise ValueError("Only op and print of named voltages/currents are supported")
        result.append(command)
    return result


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


def spice_temp_dir() -> Path:
    root = Path(os.environ.get("MULTISIM_MCP_SPICE_TEMP_ROOT", tempfile.gettempdir())).resolve()
    root.mkdir(parents=True, exist_ok=True)
    # Legacy Multisim command-file paths are unquoted ASCII paths.
    if not str(root).isascii() or any(c.isspace() for c in str(root)):
        raise ValueError("Set MULTISIM_MCP_SPICE_TEMP_ROOT to a private ASCII path without spaces")
    return Path(tempfile.mkdtemp(prefix="multisim-spice-", dir=root))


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
        args["netlist_path"] = str(isolate_input(path, run))
        args["output_dir"] = str(run)
        args["temp_dir"] = str(spice_temp_dir())
        args["commands"] = commands
        args["wait_ms"] = wait_ms
        result = run_worker("run_spice_netlist", args)
        result["runDirectory"] = str(run)

    return {
        "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}],
        "structuredContent": result,
    }


def handle_request(message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params") or {}

    if request_id is None:
        return None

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
                        "version": "0.1.1-dev",
                    },
                },
            )
        if method == "ping":
            return response(request_id, {})
        if method == "tools/list":
            return response(request_id, {"tools": TOOLS})
        if method == "tools/call":
            return response(
                request_id,
                call_tool(
                    str(params.get("name", "")),
                    params.get("arguments") or {},
                ),
            )
        return error_response(request_id, -32601, f"Method not found: {method}")
    except Exception as exc:
        return error_response(request_id, -32000, str(exc))


def main() -> int:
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
