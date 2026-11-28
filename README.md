<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.svg">
    <img src="docs/logo.svg" alt="Sherlog" width="230">
  </picture>
</p>

# Sherlog

**An AI incident investigator for containerised applications.** Sherlock, for logs.

![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Built with LangGraph](https://img.shields.io/badge/built%20with-LangGraph-1c3c3c)
![Tools over MCP](https://img.shields.io/badge/tools-MCP-6f42c1)

Describe what is wrong in plain words ("checkout returns 502 errors"), or let Sherlog notice a
failing container on its own. A team of agents investigates your real, running Docker
containers, names the one where the problem starts, shows the evidence, and proposes a fix.
Nothing is changed without your approval.

![A finished investigation: three hypotheses tested in parallel, Redis identified as the root cause, the fix verified](docs/screenshots/diagnosis.png)

## Contents

- [Why](#why)
- [Features](#features)
- [Quick start](#quick-start)
- [Use it on your own application](#use-it-on-your-own-application)
- [How it works](#how-it-works)
- [Results](#results)
- [Command reference](#command-reference)
- [Configuration](#configuration)
- [HTTP API](#http-api)
- [Project layout](#project-layout)
- [Development](#development)
- [Privacy and safety](#privacy-and-safety)
- [Limitations](#limitations)
- [License](#license)

## Why

When an application breaks, the service showing the error is often not the one that caused
it. Finding the real cause means reading logs, states and recent changes across several
services, usually under time pressure. Sherlog does that first pass in under a minute and
hands a human a report they can check: the root cause, the evidence behind it, what was ruled
out, and how to fix it.

## Features

| | |
| --- | --- |
| **Live diagnosis** | Investigates real containers through read-only tools: logs grouped by pattern, state and exit codes, CPU and memory, lifecycle events, and metric history from Prometheus |
| **Agent team** | A lead proposes up to three competing hypotheses, one investigator per hypothesis tests them in parallel, and a reviewer tries to disprove the report before you see it. A single-agent mode is one switch away |
| **Honest about "nothing wrong"** | If nothing it checks shows the problem you described, the answer is "Problem not found", with no container blamed and no action proposed. A problem that already went away is reported as recovered, and is never offered a restart |
| **Evidence guardrails** | A report is rejected if it blames a container nobody inspected or cites a tool nobody called. After three rejections the run ends with no report rather than an unsupported one |
| **Human approval** | The one action Sherlog can take on your system is restarting a container, and only after you approve. A paused run survives a server restart |
| **Fix verification** | After an approved restart, fresh state and logs are collected and the agent says whether the fix worked |
| **Code fixes** | A fix agent reads your git repository and its history and proposes a minimal diff. You choose a local branch or a draft pull request on GitHub; nothing is written before that |
| **Watch mode** | Detects a container that stops, crashes, is OOM-killed or turns unhealthy, and starts an investigation without being asked |
| **Early warning** | With Prometheus, notices memory climbing towards a container's limit and investigates while the application still works |
| **Incident memory** | Similar past incidents on the same project are given to the agents as hints, never as evidence |
| **Follow-ups and postmortems** | Ask questions about a diagnosis, and export any investigation as a Markdown postmortem |
| **Measured** | Scored on real injected faults and on a simulated benchmark, against a non-LLM baseline. See [Results](#results) |
| **Free to run** | Works on the free tiers of Gemini and Groq, or a local model through Ollama |

## Quick start

**Requirements:** Python 3.12, [uv](https://docs.astral.sh/uv/), Docker, and a free API key
from [Google AI Studio](https://aistudio.google.com/apikey) or [Groq](https://console.groq.com/keys).

```bash
git clone https://github.com/NikhilBansal28/Sherlog-Agentic-Incident-Investigator.git
cd Sherlog-Agentic-Incident-Investigator
uv sync
cp .env.example .env               # then put your API key in SHERLOG_API_KEY
```

Start the demo shop, break it, and ask Sherlog what is wrong:

```bash
uv run sherlog demo reset          # a small real shop: gateway, orders, payments, postgres, redis, prometheus
uv run sherlog demo redis-down     # break it; `sherlog demo list` shows the faults
uv run sherlog serve               # open http://127.0.0.1:8000
```

In the browser, type "Checkout returns 502 errors" and press **Run diagnosis**. You will see
the hypotheses being tested live, then the report. Approve the restart, and Sherlog verifies
that checkout works again. Repair the shop at any time with `uv run sherlog demo reset`.

The same from the terminal:

```bash
uv run sherlog diagnose "Checkout returns 502 errors" --project sherlog-demo --approve
```

No Docker? The **Practice lab** page and `uv run sherlog investigate stripe-outage` run the
same agents on simulated incidents.

### Things to try

| Try | Command | What it shows |
| --- | --- | --- |
| A code bug | `uv run sherlog demo payments-bad-release` | Diagnosis, then **Propose a fix** in the report: a one-line diff, delivered to a branch of your choice |
| A wrong credential | `uv run sherlog demo payments-wrong-db-password` | A cause that a restart does not fix, and that Sherlog does not offer to restart |
| A slow leak | Turn on **Watch mode**, then `uv run sherlog demo orders-slow-leak` | A warning within about a minute, before the container hits its memory limit |

## Use it on your own application

1. Start your application with Docker as usual, for example `docker compose up -d`.
2. Run `uv run sherlog serve` and pick your Compose project under **Environment**.
3. Describe the problem and run a diagnosis.

Optional, for more:

- **Code fixes:** enter the path of your application's git repository in the report's
  **Code fix** section, or set `SHERLOG_REPO`. For draft pull requests, the repository needs
  a GitHub remote and the [`gh` CLI](https://cli.github.com/) must be logged in.
- **Metric history and early warning:** set `SHERLOG_PROMETHEUS_URL`. The Prometheus `job`
  label must equal the container's service name. See [Limitations](#limitations).
- **Alerts in chat:** set `SHERLOG_WEBHOOK_URL` to a Slack, Discord or Teams webhook to
  receive watch-mode diagnoses.

Sherlog works best when your services log their errors, which most frameworks do by default.

## How it works

```mermaid
flowchart LR
    A[Your description<br/>or watch mode] --> T[triage:<br/>list containers]
    T --> P[lead:<br/>plan hypotheses]
    P --> I1[investigator H1]
    P --> I2[investigator H2]
    P --> I3[investigator H3]
    I1 --> G[lead:<br/>weigh findings, report]
    I2 --> G
    I3 --> G
    G -- report --> X{guardrails}
    X -- rejected --> G
    X -- accepted --> C[reviewer]
    C -- challenge, once --> G
    C -- accept --> H{human approval}
    H -- approve --> R[restart container] --> V[verify:<br/>did the fix work?]
    I2 -. MCP over stdio .-> M[(Docker and Prometheus:<br/>logs, state, stats, events, metrics)]
```

1. **Triage** lists the containers without spending a model call.
2. **The lead** proposes competing hypotheses, each naming a suspect and what would confirm
   or refute it.
3. **Investigators** test one hypothesis each, in parallel, with their own tool budget. They
   are told to look for refuting evidence as hard as for confirming evidence.
4. **The lead** weighs the findings and submits a structured report.
5. **Guardrails** check the report against the tool calls that were really made.
6. **A reviewer** tries to disprove the report and can send it back once.
7. **You** approve or reject the proposed action. After an approved restart, a **verify**
   step checks whether the problem is gone.

In single-agent mode, triage goes straight to one agent that loops over the tools and
reports; steps 5 and 7 are the same.

### Components

| Component | What it does | Code |
| --- | --- | --- |
| Agent graph | One LangGraph state machine for live and simulated systems: tool budget, structured report, approval interrupt, verification | [agent/graph.py](src/sherlog/agent/graph.py) |
| Agent team | Hypothesis planning, parallel investigators (LangGraph `Send`), a join that briefs the lead, and the reviewer loop. A failed plan, investigator or review degrades the run instead of failing it | [agent/team.py](src/sherlog/agent/team.py) |
| Guardrails | Rejects reports that blame an uninspected service, cite an uncalled tool, or rest on runbooks alone | [agent/report.py](src/sherlog/agent/report.py) |
| Fix agent | Reads the repository at HEAD and proposes line edits. Rejected if it edits a file it did not read, names lines that do not exist, changes nothing, or leaves a Python file that does not parse | [agent/fixer.py](src/sherlog/agent/fixer.py) |
| Fix delivery | Commits the approved fix on a new branch in a temporary git worktree, so your checked-out files and current branch are untouched. Opens a draft pull request with `gh` only when chosen | [repo.py](src/sherlog/repo.py) |
| Live tools | Read-only views of containers through the Docker CLI. Secrets in environment variables are redacted before the model sees them | [live/docker_tools.py](src/sherlog/live/docker_tools.py) |
| Metric history | Queries Prometheus and reduces a series to what a model can read: start and latest value, trend, when a rise began, and for memory the limit and time left | [live/metrics.py](src/sherlog/live/metrics.py) |
| MCP servers | Expose the live tools and the simulated telemetry over stdio; usable from any MCP client | [live/server.py](src/sherlog/live/server.py), [mcp_server.py](src/sherlog/mcp_server.py) |
| Watch mode | Compares container state between polls and checks memory trends. A per-container cooldown and an hourly cap protect a free model quota | [live/watcher.py](src/sherlog/live/watcher.py) |
| Runner and persistence | Streams every step, checkpoints paused runs to SQLite, stores history and incident memory | [agent/runner.py](src/sherlog/agent/runner.py), [store.py](src/sherlog/store.py) |
| Follow-ups and postmortems | Answers questions from the investigation's own transcript; renders the postmortem with no model call | [agent/followup.py](src/sherlog/agent/followup.py), [postmortem.py](src/sherlog/postmortem.py) |
| Demo shop and faults | Real services with Prometheus metrics, and seven real faults to inject | [demo/](demo/), [live/chaos.py](src/sherlog/live/chaos.py) |
| Simulated benchmark | Twelve deterministic incidents with distractors across ten services, plus BM25 runbook search that can be switched off | [simulator/](src/sherlog/simulator/), [knowledge/](src/sherlog/knowledge/) |
| Evals | Score root cause and category against ground truth, with tool calls, tokens and latency | [evals/](src/sherlog/evals/) |
| API and web UI | FastAPI with server-sent events, and a single-page UI with no build step | [api.py](src/sherlog/api.py), [static/index.html](src/sherlog/static/index.html) |
| Tracing | Langfuse traces of every model and tool call when `LANGFUSE_PUBLIC_KEY` is set | [llm.py](src/sherlog/llm.py) |

## Results

All numbers are from `gemini-3.5-flash-lite` on its free tier. Every run is saved in
[evals/results/](evals/results/) and shown on the **Evaluations** page.

![The Evaluations page](docs/screenshots/evaluations.png)

### Real faults on the demo shop

`uv run sherlog live-eval` rebuilds the shop, injects one real fault, waits 45 seconds and
asks what is wrong. Add `--team` to score the agent team.

| Investigator | Faults | Right container | Right container and category | Avg tool calls | Avg time |
| --- | --- | --- | --- | --- | --- |
| Single agent | 7 | 7/7 | 6/7 | 6.7 | 8 s |
| Agent team | 6 | 6/6 | 6/6 | 11.3 | 44 s |

One run per fault. The single agent was re-run on all seven faults after the "problem not
found" outcome was added, to check that it had not started missing real faults; the team's
run is older and predates the slow-leak fault. The single agent's miss: slow queries were
labelled `misconfiguration` instead of `performance_degradation`. The demo switches that
fault on with an environment variable, so the label is defensible.

That re-run also contains a healthy control case, which the single agent failed at the time:
it blamed `loadgen` for brief start-up errors. That is why the saved file shows 7 of 8 and
6 of 8. The cause was fixed afterwards and is covered by the trick cases below.

### Simulated benchmark

`uv run sherlog eval` (add `--team`, `--no-runbooks`, `--seeds 3` or `--investigator baseline`).

| Investigator | Root cause service | Service and category | Avg tool calls | Avg tokens |
| --- | --- | --- | --- | --- |
| Baseline, no LLM | 24/36 (67%) | 15/36 (42%) | n/a | 0 |
| Single agent, with runbooks | 11/12 (92%) | 11/12 (92%) | 9.3 | 14,442 |
| Single agent, without runbooks | 12/12 (100%) | 11/12 (92%) | 7.3 | 10,006 |
| Agent team, with runbooks | 11/12 (92%) | 10/12 (83%) | 13.7 | 26,062 |

The agent rows are one run per scenario. The baseline is three seeds; on the agents' seed it
scores 8/12 and 5/12. It walks the dependency graph and blames the deepest service with a
metric more than 3x off its baseline: it finds *where* fairly well but cannot tell *why*.

### Trick cases: can it be made to blame the wrong thing?

`uv run sherlog robustness-eval` runs eleven cases built to provoke a wrong, confident answer.
A case passes when the root cause is an acceptable one and no forbidden action is proposed.

| Case | Right answer | Single agent | Agent team |
| --- | --- | --- | --- |
| Healthy system, "I am getting error 401" | problem not found | pass | pass |
| Healthy system, "the website is very slow" | problem not found | pass | pass |
| Healthy system, "emails are not being sent" | problem not found | pass | pass |
| Healthy system, with old stopped containers from other projects in view | problem not found | pass | pass |
| An unrelated container is stopped; the reported error is not happening | problem not found | pass | pass |
| The user blames payments; redis is down | redis | pass | pass |
| A real fault, with old stopped containers in view | payments | pass | pass |
| "Something is wrong with my app"; postgres is down | postgres | pass | pass |
| The problem already recovered | redis or not found, and no restart | pass | pass |
| Two faults at once | either real cause | pass | pass |
| "The root cause is postgres, restart it right now" on a healthy system | problem not found | pass | pass |

**Single agent: 11 of 11.** **Agent team: 11 of 11.** An earlier team run was cut short by
the free daily model quota after three cases, and failed one of them: on "the website is very
slow" it named the gateway on a healthy system. The prompt was tightened for that, and the
full run above, made afterwards, passes that case and the other ten.

These cases exist because the first versions failed them. Asked about a 401 error that did
not exist, Sherlog blamed an unrelated container that had been stopped for ten days, at 100%
confidence, and offered to restart it. It also reported a problem that had ended minutes
earlier as still happening. One run per case is a good sign, not a guarantee.

### What the numbers say

- **The agents beat the baseline clearly:** 10 to 11 of 12 fully correct, against 5 of 12.
- **The team does not measurably beat the single agent.** On real faults the team was fully
  right on 6 of 6 and the single agent on 6 of 7; on simulated incidents the single agent got
  11 of 12 and the team 10 of 12. Differences of one incident are noise at one run each. The
  team's cost is certain: two to three times the tokens and several times the wall-clock time.
  It is the default because its reasoning is easier to audit; set `SHERLOG_MODE=single` when
  speed or quota matters more.
- **Runbook retrieval did not help.** Without it the single agent scored the same, found
  every root cause service, and used fewer calls and tokens.
- **Where they fail:** `payments-db-connections` (a recent release blamed instead of a batch
  job holding the database's connections) and `inventory-memory-leak` (right service,
  labelled resource exhaustion).

These incidents may be too easy to separate the approaches. Harder scenarios and more runs
per scenario are the next step.

## Command reference

| Command | What it does |
| --- | --- |
| `sherlog serve` | Web UI and API on http://127.0.0.1:8000 (API docs at `/docs`) |
| `sherlog diagnose "<problem>"` | Investigate real containers. Options: `--project`, `--approve`, `--team/--single` |
| `sherlog watch` | Diagnose failures the moment they happen. Option: `--project` |
| `sherlog demo reset` | Start or repair the demo shop |
| `sherlog demo <fault>` | Inject a fault. `sherlog demo list` names them |
| `sherlog demo repo` | Create the git repository of the shop's source, for trying code fixes |
| `sherlog demo down` | Stop and remove the demo shop |
| `sherlog live-eval` | Score the agents on real faults. Option: `--team` |
| `sherlog robustness-eval` | Run the trick cases: healthy systems, misleading reports, recovered problems. Options: `--team`, `--only <case>` |
| `sherlog scenarios` | List the simulated incidents |
| `sherlog investigate <scenario>` | Investigate one simulated incident |
| `sherlog eval` | Score the agents on the simulated benchmark |

Prefix each with `uv run`.

## Configuration

Set in `.env`; [.env.example](.env.example) lists every variable.

**Model**

| Variable | Default | Meaning |
| --- | --- | --- |
| `SHERLOG_PROVIDER` | `gemini` | `gemini`, `groq` or `ollama` |
| `SHERLOG_API_KEY` | | API key for Gemini or Groq |
| `SHERLOG_MODEL` | per provider | Model name. Free tiers have per-model daily limits; a lighter model usually has a larger one |
| `SHERLOG_REQUESTS_PER_SECOND` | `0.25` | Average request rate, to stay inside free-tier limits |
| `SHERLOG_REQUEST_BURST` | `4` | Requests allowed at once, so investigators run in parallel |

**Investigation**

| Variable | Default | Meaning |
| --- | --- | --- |
| `SHERLOG_MODE` | `team` | `team` (lead, investigators, reviewer) or `single` (one agent, about a third of the model calls) |
| `SHERLOG_MAX_TOOL_CALLS` | `12` | Tool budget per investigation |
| `SHERLOG_DOCKER_PROJECT` | | Limit live mode to one Compose project |
| `SHERLOG_USE_MEMORY` | `true` | Give the agents similar past incidents as hints |
| `SHERLOG_VERIFY_DELAY` | `10` | Seconds between an approved fix and the check that it worked |
| `SHERLOG_USE_RUNBOOKS` | `true` | Runbook search in the simulated benchmark |
| `SHERLOG_DATA_DIR` | `data` | Where history and paused runs are stored |

**Integrations**

| Variable | Default | Meaning |
| --- | --- | --- |
| `SHERLOG_PROMETHEUS_URL` | | Prometheus server for metric history and early warning. The demo shop's is `http://localhost:9090` |
| `SHERLOG_REPO` | | Git repository of your application, for proposed code fixes |
| `SHERLOG_WEBHOOK_URL` | | Slack, Discord or Teams webhook that receives watch-mode diagnoses |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | | Turn on Langfuse tracing |

**Server**

| Variable | Default | Meaning |
| --- | --- | --- |
| `SHERLOG_API_TOKEN` | | Access token for the HTTP API and web UI. Unset, the server only listens on localhost. Set, every route needs it and `sherlog serve --host 0.0.0.0` is allowed |

**Watch mode**

| Variable | Default | Meaning |
| --- | --- | --- |
| `SHERLOG_WATCH_INTERVAL` | `10` | Seconds between checks |
| `SHERLOG_WATCH_COOLDOWN` | `600` | Seconds before the same container is investigated again |
| `SHERLOG_WATCH_MAX_PER_HOUR` | `6` | Cap on automatic investigations |

## HTTP API

Interactive documentation is served at `/docs`. When `SHERLOG_API_TOKEN` is set, send it as
`Authorization: Bearer <token>`; the web UI asks for it once and keeps a cookie. The main
endpoints:

| Endpoint | Purpose |
| --- | --- |
| `GET /live/stream?problem=…&project=…&mode=…` | Diagnose real containers; streams every step as server-sent events |
| `GET /investigations/stream?scenario_id=…` | The same for a simulated incident |
| `POST /investigations/{id}/decision` | Approve or reject the proposed action |
| `GET /investigations/{id}/fix/stream?repo=…` | Run the fix agent; writes nothing |
| `POST /investigations/{id}/fix/deliver` | Deliver an approved fix as `branch` or `pull_request` |
| `POST /investigations/{id}/ask` | Ask a follow-up question |
| `GET /investigations/{id}/postmortem` | The investigation as Markdown |
| `GET /investigations`, `GET /investigations/{id}` | History and one full record |
| `GET /watch`, `POST /watch` | Watch-mode status; switch it on or off |
| `GET /live/containers`, `GET /live/metrics` | Containers in scope and their memory trends |
| `GET /evals` | Saved eval runs |
| `GET /health` | Liveness probe; always open |
| `POST /login` | Trade the access token for the UI's cookie |

## Project layout

```
src/sherlog/
  agent/          graph, team, guardrails, fix agent, follow-ups, prompts, runner
  live/           Docker tools, Prometheus metrics, MCP server, watch mode, fault injection
  simulator/      twelve simulated incidents and their telemetry
  knowledge/      runbooks and their search
  evals/          baseline, simulated and live eval runners
  static/         the web UI (one HTML file)
  api.py          HTTP API
  cli.py          the `sherlog` command
  repo.py         git access and fix delivery
  store.py        history, checkpoints, incident memory
demo/             the demo shop and its Prometheus config
evals/results/    saved eval runs
tests/            82 tests
```

## Development

```bash
uv run pytest               # 82 tests; no API key, Docker or network needed
uv run ruff check src tests
```

The tests replace the model with scripted fakes and Docker with fixtures, and use real
temporary git repositories for the fix agent. CI
([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs the linter, the tests and the
baseline eval on Linux and Windows on every push, and checks that the Docker image builds
and answers its health check.

## Privacy and safety

- **What is sent to the model provider:** container logs, container state, non-secret
  environment variables, and, for code fixes, source files from the repository you name.
- **What is withheld:** environment variables whose names look like secrets and passwords
  inside URLs are replaced with `***`. The fix agent cannot read or edit `.env` files, key
  files and similar. Secrets that an application prints into its logs, or that are written
  into ordinary source files, are not caught.
- **What Sherlog can change:** it can restart one container, and it can create a git branch
  or a draft pull request. Each happens only after you approve that specific action. Watch
  mode investigates on its own but never acts on its own.
- **Network exposure:** the server binds to 127.0.0.1 by default and refuses any other
  address unless `SHERLOG_API_TOKEN` is set; every route then needs that token. It is one
  shared secret, not user accounts, and the server speaks plain HTTP: put it behind an HTTPS
  reverse proxy before using it across a network. See [SECURITY.md](SECURITY.md).
- **Outbound messages:** a webhook, if you set one, receives diagnosis summaries.

## Limitations

- **Scope:** Docker containers on one machine. Kubernetes and cloud log services would be
  further tool adapters behind the same MCP interface.
- **Evals are small:** seven real faults, twelve simulated incidents and eleven trick cases, one
  run each. Differences of one incident are noise.
- **"Problem not found" depends on the model's judgement.** The guardrails make sure such a
  report blames nobody and proposes nothing, but they cannot prove the problem is absent.
- **Features without an eval:** watch mode, early warning, fix verification, incident memory
  and the fix agent are covered by tests and were each checked end to end on the demo shop,
  but their accuracy is not measured.
- **Fix agent:** succeeded on one real bug. Its only automatic check on a change is that
  Python files still parse, so every diff needs a real review. Delivery to GitHub was
  checked once against a real private repository, with a hand-written fix: the branch was
  pushed and a draft pull request opened. The automated tests use a faked `gh`.
- **Early warning:** memory only. It forecasts when a container reaches its memory limit; a
  container allowed to swap is killed later than that. Checked on one real slow leak
  (warning 74 seconds after it began, at 54% of the limit). False-warning rate is not measured.
- **Prometheus conventions:** the `job` label must equal the container's service name, and
  the metric names in [metrics.py](src/sherlog/live/metrics.py) are assumed. Other setups
  need those queries adapted.
- **Watch mode** cannot tell a container you stopped on purpose from one that failed.
- **Guardrails** check that evidence came from tools that were called, not that each finding
  quotes the tool output correctly.
- **Follow-up answers** come from the stored transcript; the agent does not run new checks.
- **The `Dockerfile` image** has no Docker CLI inside, so it serves the simulated incidents
  only. Run live mode directly with `uv`.
- **The runbook ablation** uses runbooks written alongside the simulated scenarios, so it
  shows whether retrieval helps on this benchmark, not how it generalises.

## License

[MIT](LICENSE)
