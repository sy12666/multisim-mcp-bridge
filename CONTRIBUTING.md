# Contributing

Open an issue describing the version, operating system, Python, Multisim version, the smallest publishable input, the expected behavior and actual result. Please use a synthetic example. Do not include confidential circuits, screenshots with private information, licenses, logs containing personal paths or credentials.

For a change, add an offline regression test, run:
```powershell
python -B -X utf8 -m unittest -v test_protocol test_safety test_independent_regressions
```
and state exactly which checks were performed (mocked, official SDK, actual licensed Multisim). Contribute original or compatibly licensed changes and retain relevant provenance. Keep unrelated changes separate. No promise about release or review timing is made.
