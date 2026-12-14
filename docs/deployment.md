# Running and hosting

## Streamlit Community Cloud

Use a GitHub repository you are authorized to publish. From Community Cloud, create an app, select the repository and branch, set the entry point to `app.py`, and select Python 3.12 in advanced settings. The root requirements file pins the tested dependencies. Open the app and try both sample requests. Confirm that the ambiguous request pauses and that each download contains the displayed source label. The free service can sleep or restart and is subject to resource limits. [Deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) · [Secrets management](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)

For a public deployment, leave `ENABLE_LIVE_UI=false` and leave provider secrets empty. Visitors can run Demo immediately or choose Live and enter their own Gemini and Adzuna credentials in masked fields. Public live runs use the visitor's quota and have a five-request Adzuna cap with retries disabled. Credentials are held in memory for the active run, including any clarification pause, and excluded from checkpoints, reports, and exports. Close the tab or cancel a pending search when finished.

For an access-controlled private instance, use root-level app secrets (strings) named `GOOGLE_API_KEY`, `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, and `ENABLE_LIVE_UI="true"`. This mode uses the owner's quota for every visitor, so restrict access before enabling it. Restart after changing settings. Use a Gemini project with billing disabled.

To carry the local live limits into a private deployment, set `MAX_TOOL_CALLS="5"`, `MAX_HTTP_RETRIES="0"`, and `LLM_REQUESTS_PER_MINUTE="4"` in the same settings. The jobs limit applies per run. Check the account's daily allowance separately.

## Local container

With a compatible local Docker engine or Podman, from the repository root:

```shell
docker build -t talentscout-ai .
docker run --rm -p 127.0.0.1:8501:8501 talentscout-ai
```

Visit http://localhost:8501. For private live use, add `--env-file .env` before the image name. The image runs as a non-root user and excludes local credentials, environments and live exports from its build context. A container restart clears in-memory work. The container recipe was prepared locally. The Docker daemon was unavailable for a build check.

## Verification before sharing

1. Run the offline tests and lint commands in the README.
2. Open a clean browser session. Exercise clarification, plan approval, and the evidence explorer.
3. Review the two fixture samples separately from any authorized live runs.
4. Inspect staged files and verify the confidential assessment and credentials are ignored.
5. Publish the repository and optionally deploy only when the owner authorizes publication. Record the public URL after it opens successfully.
