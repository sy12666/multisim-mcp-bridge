# Security and privacy

This is a local stdio tool. It deliberately does not listen on the network, does not ship account credentials, and does not transmit files automatically. The host application may send tool results to its model; review its permissions and data policy.

Computation is not a sandbox. Use only trusted, explicitly permitted input files and a locally owned output root. Copy-before-open and unique output folders protect the original file and prior run artifacts in the tested workflow. Existing Multisim sessions and installed circuit models may have other effects; the tool is not designed for untrusted inputs. The limited SPICE subset rejects unsupported commands, external-file directives and control sections; it is not a complete SPICE parser or security boundary. Do not use the worker directly with untrusted payloads.

The bridge retains input copies and output data in local run folders and transient SPICE directories. Inspect and remove any unneeded test files yourself; never publish private inputs or generated logs. The tool does not automatically delete user files or change execution policy.

If you find a potential vulnerability or data exposure, do not post sensitive reproductions publicly. Use GitHub private vulnerability reporting if enabled; otherwise ask for a safe contact channel without disclosing the details.

NI OpenFile/NewFile can close an existing design within the same automation session. This worker creates a fresh MultisimApp object for each operation; NI documents that Connect creates one instance per object. An additional disposable two-client test preserved an unsaved resistor change and disk hash through all four independent B operations. See docs/verification.md. Save existing real work before invoking any automation tool, especially in versions or modes not tested here.

The optional DC sweep command is limited to a single named voltage/current source, finite bounded numeric arguments, a step toward the requested end, and no more than 1001 points. Tool failures are returned explicitly rather than masquerading as successful results. The doctor/config helpers do not launch Multisim or modify configuration.

A DC sweep must be followed by exactly one named-variable print; the table is read only from a log within the isolated run folder, is bounded to 2 MiB, and must contain every requested row without conflict. Permission-denied errors are no longer suppressed.

For more restrictive input access, configure MULTISIM_MCP_INPUT_ROOT to a directory containing only approved files. Resolved aliases must stay within that directory and keep the requested circuit extension. This is not a security sandbox against untrusted local processes or third-party circuit models. SDK testing confirmed that an outside-scope input was rejected without creating a run folder.

Worker timeout messages no longer include command-line arguments or the reversible Base64 request, and invalid worker stdout is not echoed. Incompatible SPICE temporary roots are rejected before directory creation, and home-relative roots resolve consistently in config, doctor, and execution. SPICE validation is repeated on the actual copied file; this protects against ordinary concurrent editing, not malicious local races or arbitrary simulator internals. Numerical validation requires distinguishable DC axis points and a matching positive AC frequency.
