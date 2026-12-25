# Proofs for the public forecast record

Each `proofs/<lines>-<sha256>.ots` file is an [OpenTimestamps](https://opentimestamps.org)
proof for the first `<lines>` lines of `forecasts.jsonl` on the `ledger` branch. The hash is
the SHA-256 of those lines. A new file starts as a calendar server's promise. It becomes a Bitcoin
proof some hours later. `docs/public_ledger.md` on the main branch says how to check them.
