# Woodpecker CI

GitHub Actions for this repository fails at the account level with `startup_failure`. `.woodpecker.yml` is the self-hosted replacement for the unit job in `.github/workflows/ci.yml`. This repository does not provision a server, an agent, a database, or a paid CI service.

The workflow runs on `push` and `pull_request` whose target branch is `main`. Each matrix leg uses a digest-pinned Python image and the same unit commands as the GitHub Actions unit job, including cantera and a clean-wheel import:

```sh
python -m pip install -r requirements-test.txt
python -m pip install --target "$HOME/.odsp-pin" "pyproj==3.7.2"
python -m pip install "cantera==3.2.0"
ODSP_PYPROJ_PREFIX="$HOME/.odsp-pin" PYTHONPATH=src python -W error::ResourceWarning -m unittest discover -s tests -t .
rm -rf /tmp/odsp-dist /tmp/odsp-wheel && python -m pip wheel . -w /tmp/odsp-dist --no-deps && python -m venv /tmp/odsp-wheel && /tmp/odsp-wheel/bin/pip install --no-deps /tmp/odsp-dist/*.whl && env -u PYTHONPATH /tmp/odsp-wheel/bin/python scripts/wheel_smoke.py
```

`pyproj==3.7.2` is the pin that ships PROJ 9.5.1. The images are `python:3.12.12-bookworm` and `python:3.13.9-bookworm`, each locked to the registry index digest in `.woodpecker.yml`.

`ODSP_POSTGRES_DSN` is not set. `tests.test_coordinator` skips with `BLOCKED ODSP_POSTGRES_DSN is not set`. The GitHub Actions coordinator job is separate: it starts `postgres:16` and sets that DSN in the workflow file. This pipeline does not start Postgres.

## Server and agent

Run the Woodpecker server and one agent on a host the owner controls. Use the official installation for the server version you choose, with the server and the agent on the same version. Put the server behind TLS. The agent needs a Docker socket so it can run the pinned Python images. Leave the agent backend as Docker. Do not enable the local backend: it has no container isolation.

The server needs a GitHub OAuth app before anyone can sign in. Create an OAuth2 app, not a GitHub App. Woodpecker does not refresh GitHub App user tokens.

- Name: any name you choose
- Homepage URL: the URL of this Woodpecker server
- Callback URL: `https://<your-woodpecker-instance>/authorize`

After GitHub shows the client id and client secret, set them only in the server environment:

```ini
WOODPECKER_GITHUB=true
WOODPECKER_GITHUB_CLIENT=<client id>
WOODPECKER_GITHUB_SECRET=<client secret>
```

Keep the client secret on the server. Do not commit it.

## Activate the repository

1. Sign in to Woodpecker with the GitHub account that can administer `orphicsystems/Orphic-Decentralized-System-Protocol-V1.0`.
2. Add that repository and enable it. Woodpecker registers the webhook.
3. Leave the pipeline path empty. Woodpecker then reads `.woodpecker.yml`.
4. Enable **Allow pull requests** so a pull request into `main` runs this workflow.

## Trusted and protected settings

Trusted is three switches, and only a server admin can change them: Network, Volumes, and Security. Leave all three off. This workflow does not change DNS, mount a host volume, or run privileged. Turning Security on would also inject Git credentials into every step.

Protected pipelines are the approval gate. Keep **Approval requirements** at **Pull request from forked repository**. A pipeline that is waiting shows **This pipeline is awaiting approval from a maintainer**. Do not set approval to **None**. Fork pull requests must wait for a maintainer before they run.

## Postgres

Do not add a Woodpecker secret for the default pipeline. A `from_secret` reference fails the step with `secret "ODSP_POSTGRES_DSN" not found` when the secret does not exist.

When the owner already has a Postgres database and wants the coordinator job, add a repository secret named `ODSP_POSTGRES_DSN` and do not enable it for `pull_request`. Then, in a follow-up change, pass it only to a step that runs:

```sh
PYTHONPATH=src python -W error::ResourceWarning -m unittest tests.test_coordinator -q
```

That is the coordinator command from `.github/workflows/ci.yml`. Until that step exists, the unit suite skips the Postgres test.

## Verify a green run

On a checkout of the branch that contains `.woodpecker.yml`:

```sh
woodpecker-cli lint .woodpecker.yml
```

`woodpecker-cli` v3.20.1 is the CLI that matches the syntax used here. Lint is local. It does not contact a server.

After the owner activates the repository, open a pull request into `main` or push a commit on `main`. Woodpecker starts two workflows, one for each pinned Python image. A green run has both `unit` steps at exit 0, the log shows the unittest `OK` line, and the Postgres test is reported skipped because `ODSP_POSTGRES_DSN` is unset. The Woodpecker status on the commit is success.

`tests/test_woodpecker.py` fails if those unit commands or the `pyproj==3.7.2` pin diverge from `.github/workflows/ci.yml`.
