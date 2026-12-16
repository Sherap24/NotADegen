# Sharing the dashboard (public read-only deployment)

Status: **prepared, not deployed.** Nothing has been published. Publishing is the owner's decision.

## What a public copy shows

Set `NOTADEGEN_PUBLIC=1` and the dashboard runs as a public read-only view:

- On first start (empty `data/` folder) it builds the data itself with the project's own CLI:
  `ingest` and `cl-ingest` (openfootball, CC0, pinned commits, same content hashes as CI), then
  the PL v1, PL v2.1 and CL v1 **validation** backtests. Measured in the cloud dev session: about
  3 minutes and under 400 MB of memory. Visitors see a progress box meanwhile.
- It never calls football-data.org and needs no API key, so the public copy contains only
  CC0-derived data. football-data.org's storage and redistribution terms are still unverified
  (docs/licensing.md), so **do not add the key to a public deployment** until those terms are read.
- The sidebar hides the local data path, the Windows task state, the last scheduled run and
  live-retrieval rows. The header says "public read-only view".
- No ledger, research notes or football-data.co.uk statistics exist on the host, so those pages
  show their normal "nothing here yet" notices. Upcoming PL fixtures abstain because openfootball
  lags the real season; that is the intended behaviour, not a fault.
- Test splits are never run by the bootstrap.

Try it locally first:

```powershell
$env:NOTADEGEN_PUBLIC = "1"; $env:NOTADEGEN_DATA_DIR = "$env:TEMP\notadegen-public"
uv run streamlit run app/streamlit_app.py
```

## Option A (recommended): Streamlit Community Cloud, free

Hosts a Streamlit app straight from this GitHub repository and gives it a public
`*.streamlit.app` address. It reads `uv.lock` for dependencies
([app dependencies](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/app-dependencies)).

1. Sign in at https://share.streamlit.io with the GitHub account that owns the repository.
2. Create app → repository `Sherap24/NotADegen`, branch `main`, main file `app/streamlit_app.py`.
3. Advanced settings: Python **3.12** (the project needs >=3.12,<3.14). Secrets:
   ```toml
   NOTADEGEN_PUBLIC = "1"
   ```
   Root-level secrets are exposed to the app as environment variables. Add nothing else.
4. Deploy. The first visit triggers the ~3-minute data build.

Known trade-offs: apps sleep after a period without visitors and the host's disk is not
permanent, so a cold start can rebuild the data (another ~3 minutes). The repository must stay
reachable by Streamlit's GitHub app. Free-tier resource limits apply.

## Option B: Hugging Face Spaces (free CPU), Docker

Works but needs a Dockerfile and a second remote to push to. Only worth it if Community Cloud's
sleep behaviour is a problem.

## Not suitable

GitHub Pages and other static hosts cannot run Streamlit: the forecasts and charts are computed
by Python on each request. A static export would be a different project (pre-rendered reports).

## Before going public (owner checklist)

- [ ] Decide to publish (it makes the app and its numbers visible to anyone with the link).
- [ ] Keep `NOTADEGEN_PUBLIC=1` and no API keys in the host's secrets.
- [ ] Optionally choose a code licence (docs/licensing.md); the repository is already public.
