# Provenance and acknowledgments

The bridge was first developed as a local Multisim/Codex prototype on June 3, 2026 and independently uses a Python JSON-RPC process connected to a PowerShell COM worker. The current revision adds standard MCP newline framing, conservative argument and SPICE restrictions, separate run directories and new regression tests.

References include NI's publicly described COM automation interface, the official Model Context Protocol transport specification (https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) and the earlier related project https://github.com/Last-emo-boy/Multisim-MCP. Historical project notes acknowledge using the NewFile / DoCommandLine approach rather than attempting to open a raw .cir file as a native schematic. The earlier public reference's May 26 revision was ISC-licensed; its December 26 revision uses a different restrictive license. No current upstream implementation is bundled or presented as our own. A comparison of the historical local source to the May 26 reference did not find exact contiguous blocks of six or more normalized noncomment lines; this is evidence of differing implementation structure, not an exhaustive legal opinion.

No third-party repository copies, NI program files, DLLs, sample schematics, proprietary data, personal vault logs, credentials, or third-party images are included. The synthetic two-resistor fixture is included. The optional MCP SDK is installed separately and retains its own license.

Multisim and National Instruments/NI are the respective owners' trademarks. This is not an official NI or OpenAI product.
