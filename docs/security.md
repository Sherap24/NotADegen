# Public-repository safeguards

The repository is intentionally public. Rules:

1. **Never commit data.** `.gitignore` excludes `data/`, CSV, Parquet, DuckDB and SQLite files;
   only invented fixtures under `tests/fixtures/synthetic/` are allowed.
2. **Never commit secrets.** `.env` is ignored; `.env.example` has placeholders only. The only
   credential is your football-data.org key: it lives in `.env`, is sent only in a request
   header, never in URLs, snapshots or logs, and is redacted from error messages.
3. **Before every commit:** `uv run python scripts/check_staged.py` (blocks data files, files over
   1 MB, env files and common secret formats) and `uv run pytest` (includes repo-hygiene tests).
4. **Branches:** work on a milestone branch (`m0-foundations`); no force-push, no history
   rewrites, no deletion of existing files.
5. **CI** runs with read-only `contents` permission and no secrets.
6. **Network:** official endpoints only, within the environment's allowlist; no bypassing of
   blocks or site restrictions.
