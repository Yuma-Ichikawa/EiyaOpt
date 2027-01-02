# Running EiyaOpt as a service

## Two ways to run it

| | On your own computer | On a shared server |
| --- | --- | --- |
| Start | The desktop app, or `eiyaopt serve` | With `EIYAOPT_TOKEN` set |
| Who can connect | This computer only | Anyone who has the token |
| One calculation | Up to 24 hours | 60 seconds |
| Input | Up to 64 MiB | 1 MiB, 5,000 variables, 5,000 constraints, 50,000 coefficients |
| When busy | Requests wait their turn | Returns 429 |
| Queued jobs | Available | Not available |

A shared server is meant for one organization. It has no accounts, permissions or billing.

```bash
pip install "eiyaopt[studio]"
eiyaopt serve --open
```

Without a token, the service answers only requests from this computer that are addressed to `localhost` or `127.0.0.1`. With a token, the Studio asks for it once and keeps it until you close the tab.

**What leaves your computer.** Nothing by itself. Documents go to the AI you choose, and only if it runs elsewhere. “Check for updates” asks GitHub for the number of the latest version, when you press it or if you switch it on. A shared server does not offer it.

**Where your work is kept.** The Studio keeps models, plans and settings in the browser. The apps keep them in a file: `~/Library/Application Support/EiyaOpt/studio/state.json` on a Mac, `%LOCALAPPDATA%\EiyaOpt\studio\state.json` on Windows. “Clear saved data” in the settings empties both.

## Docker Compose

You need Linux, Docker Engine and Compose v2. The token must be at least 32 printable ASCII characters without spaces. In production, inject it from your secret store.

```bash
export EIYAOPT_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose up --build --wait
curl -fsS http://127.0.0.1:8000/healthz
curl -fsS -H "Authorization: Bearer $EIYAOPT_TOKEN" \
  -H 'Content-Type: application/json' \
  -d "$(python -c 'import json; print(json.dumps(dict(model=json.load(open("examples/cargo.json")))))')" \
  http://127.0.0.1:8000/api/solve
docker compose down
```

Expect `status=optimal`, `objective=22` and `details.verified=true`. Compose publishes the port on the loopback interface only. Share the service through a gateway that adds TLS, authentication, rate limits and size limits. Never put an anonymous reverse proxy in front of a server without a token.

## Endpoints

| Path | Contract |
| --- | --- |
| `GET /healthz` | The process is alive. Returns the version and whether a token is needed. Solve the small model above to test the whole path. |
| `GET /api/schema`, `/llms.txt` | JSON Schema of the input, and a guide for language models |
| `GET /openapi.json` | API definition |
| `POST /api/solve` | Solve a JSON model. Send the token as `Authorization: Bearer …` |
| `POST /api/solve/stream` | The same input. Progress and result arrive as server-sent events |
| `POST /api/stop/{id}` | Stop a running calculation and return the best plan so far |
| `POST /api/convert`, `/api/export` | Convert between formats |
| `POST /api/relax`, `/api/sweep` | Smallest changes that make a model feasible, and the effect of moving one number |
| `/mcp` | MCP over Streamable HTTP, with the same authentication |
| `GET /` | The Studio. It loads nothing from other servers |

The API never accepts file paths. Calculations run in separate processes, so a crash in a solver leaves the service running. Up to two solver processes run at once, and one that exceeds its time limit by 30 seconds is terminated. Compose limits the container to 2 CPUs, 2 GiB of memory and 128 processes.

| Symptom | Check |
| --- | --- |
| 401, 403 | The token and where the request comes from. Recreate the process after changing the token. |
| 408, 413, 415 | Upload time, model size, Content-Type. Use the command line for large inputs. |
| 422 | `detail` names the place in the input, the time limit or the condition of an engine. |
| 429 | All solver slots are busy. Respect `Retry-After` and limit the number of retries. |
| 500, 504 | A solver process crashed or ran too long. Check the memory and CPU limits. |
| 200 with status `error` | Solving or checking failed. Do not use the values. Reduce the model to a small case that reproduces it. |

The service does not store requests. Your proxy, log collector and browsers may, so configure them separately. Useful measures are the p50, p95 and p99 of response times, the number of 429s, 504s and failed checks, the share of requests that got a plan, and kills caused by the memory limit. Keep model and variable names out of metric labels.

## Queue long runs

Long calculations can be queued with the commands of Slurm. This is a small scheduler inside one computer. Slurm itself is not needed.

```bash
eiyaopt sbatch -J plan -t 2:00:00 -c 8 model.mps
eiyaopt sbatch --array=0-9%2 sweep.sh      # understands #SBATCH lines and SLURM_ARRAY_TASK_ID
eiyaopt sbatch -d afterok:12 --wrap "python report.py"
eiyaopt squeue
eiyaopt scancel 13
eiyaopt sacct
```

Jobs start in order of arrival as cores become free, and use the model and script as they were when you submitted them. Records live in `~/Library/Application Support/EiyaOpt` on a Mac, `%LOCALAPPDATA%\EiyaOpt` on Windows and `~/.local/state/eiyaopt` on Linux. `EIYAOPT_HOME` moves them. The scheduler runs only while there are jobs.

## Releasing

Change the version in `src/eiyaopt/_version.py`, `CITATION.cff`, `compose.yaml`, `plugins/eiyaopt/.claude-plugin/plugin.json` and `plugins/vscode/package.json`, and in the README where it is cited. A test compares them. Then push a tag such as `v0.3.0`.

**Release.** The tag runs [release.yml](../.github/workflows/release.yml). It builds the apps for macOS (Apple silicon and Intel) and Windows, one Python wheel per platform with the native kernels, the VS Code extension and the extension for Claude Desktop, tests them, and attaches everything to a GitHub release with checksums. The Homebrew cask in `Casks/` always points to the latest release.

**PyPI.** Somebody starts [publish.yml](../.github/workflows/publish.yml) by hand, with the target `pypi` and the commit of the release. It uses [trusted publishing](https://docs.pypi.org/trusted-publishers/), so no password is stored: PyPI accepts the repository `Yuma-Ichikawa/EiyaOpt` with the workflow `publish.yml` and the environment `pypi`. A version on PyPI can never be replaced, so run CI first. Install it from there in a new environment before you announce it.

**Registry of MCP servers.** [server.json](../server.json) names the version on PyPI. Once it is there, start [publish-mcp.yml](../.github/workflows/publish-mcp.yml) by hand, and the [registry](https://registry.modelcontextprotocol.io) lists it for AI apps. It recognizes the owner by a hidden line at the end of the README.

**Website.** [site.yml](../.github/workflows/site.yml) builds and publishes it after a change on `main`. Each example is solved anew, and the build fails if one is not proven optimal.

**Desktop apps.** The files have no version in their names, so the download buttons in the README always lead to the latest release. To build one locally:

```bash
python -m pip install ".[desktop,package]"
python packaging/build.py
```

The script opens the finished app and solves a small model in its window before it reports success. The apps are not signed. Before you distribute them widely, get an Apple Developer ID and a Windows code-signing certificate, otherwise people see a warning when they first open the app.

## Updates and rollback

- The container installs the exact versions in `deploy/requirements.lock`, with hashes. Refresh them with `uv pip compile pyproject.toml --extra studio --python-version 3.12 --generate-hashes --output-file deploy/requirements.lock` and review the difference. Pin the base image by digest for deployments outside your organization.
- CI tests Linux with Python 3.11 to 3.13, macOS and Windows, operates the Studio in a browser with accessibility rules, and exercises the container with authentication.
- To run the browser test yourself, install `playwright`, run `python -m playwright install chromium`, start a Studio without a token, and call `python scripts/studio_smoke.py`. Set `AXE_PATH` to `axe.min.js` from axe-core to include the accessibility rules.
- Keep the previous image and its configuration. If wrong answers, errors or memory pressure increase, stop new traffic, let running calculations finish, return to the old digest, and check `/healthz` and the small model.
