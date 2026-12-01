# Remote Core

- Work on a single, testable change at a time. Use the task's acceptance criteria and inspect the diff before declaring it complete.
- Use the actual shell tool to run `python -m unittest -v`. If a test fails, inspect its output, fix the cause, and rerun. Keep test fixtures independent of the live desktop.
- Preserve explicit host consent, certificate fingerprint verification, single-use pairing, and view-only defaults. Add an integration test for any change to pairing, permission checks, or the session protocol.
- Keep inference local. Do not place pairing codes, keys, captured frames, or private logs in this repository.
- Compare releases on the same two PCs with the same display settings and workload. Record measured latency, bandwidth, CPU/GPU load, text legibility and reconnect time. Label synthetic estimates and single-PC checks accordingly.
