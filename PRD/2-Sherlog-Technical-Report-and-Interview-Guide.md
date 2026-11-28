# Sherlog: How It Was Built, and Interview Guide

*Every technology in the project, how the pieces fit together, what each file does, and interview questions with simple answers.*

---

## Part A. The project in 60 seconds

**What to say when asked "tell me about your project":**

> "Sherlog is an AI incident investigator. When an application running in Docker breaks, you describe the symptom in plain words, and a team of AI agents investigates the real running containers. A lead agent proposes competing hypotheses, investigators test them in parallel, and a reviewer tries to disprove the conclusion. The report must pass evidence guardrails, and any action, like restarting a container or creating a code fix, waits for human approval. I measured it on real injected faults and a simulated benchmark against a non-AI baseline."

**Key numbers to remember**

| Fact | Number |
|---|---|
| Real faults, right container found | every one (7 of 7 single agent, 6 of 6 team) |
| Real faults, fully correct (single agent / team) | 6 of 7 / 6 of 6 |
| Trick cases passed, single agent | 11 of 11 |
| Trick cases passed, agent team | 11 of 11 |
| Simulated incidents, fully correct (single / team) | 11 of 12 / 10 of 12 |
| Non-AI baseline, fully correct | 15 of 36 (42%) |
| Time per diagnosis (single / team) | about 21 s / 44 s |
| Tokens per diagnosis (single / team) | about 10,000 / 31,000 |
| Automated tests | 82 |
| Lines of Python | about 5,100 |
| Cost to run | zero (free model tiers) |

---

## Part B. The technologies, one by one

For each: what it is, and why Sherlog uses it.

### 1. Python 3.12
The programming language. Almost all AI tooling is written for Python, so it is the natural choice.

### 2. uv
A fast tool that installs Python packages and runs the project. `uv sync` installs everything; `uv run sherlog ...` runs a command. It replaces the older `pip` and `virtualenv` tools.

### 3. Large language model (Gemini, Groq or Ollama)
The "brain". Sherlog sends it text (logs, container states) and it decides what to check next and writes the report.
- **Gemini** (Google) is the default, on its free tier. Model used: `gemini-3.5-flash-lite`.
- **Groq** is an alternative free provider.
- **Ollama** runs a model on your own computer, with no internet.

Sherlog is not tied to one model. Any model that supports **tool calling** works.

### 4. Tool calling
A model on its own can only write text. With tool calling, the model can say "please run `get_logs` for the payments service", the program runs it, and gives the result back. This is what turns a chatbot into an **agent**: it can look things up and act.

### 5. LangGraph
The framework that controls the agents' steps. You describe the work as a **graph**: boxes (called *nodes*) are steps, and arrows (called *edges*) say which step comes next.

Sherlog uses these LangGraph features:
- **State**: a shared notebook that every step reads and writes (messages, findings, the report).
- **Conditional edges**: "if the report was rejected, go back to the agent; if accepted, go to the reviewer".
- **Send**: starts several investigators at the same time (parallel work).
- **Interrupt**: pauses the graph and waits for a human to approve.
- **Checkpointer**: saves the paused state to a file, so an investigation waiting for approval survives a restart.
- **Streaming**: sends each step to the screen as it happens.

### 6. LangChain Core
A library of common building blocks: message types, a standard interface for chat models, a rate limiter, and retry logic. LangGraph is built on it. Sherlog uses only the core package, not the full LangChain.

### 7. MCP (Model Context Protocol)
A standard way to offer tools to AI models, like a USB port for AI tools. Sherlog's Docker tools live in a small separate program (an **MCP server**). The agent connects to it and asks "what tools do you have?".

Why this matters: the same tools can be used by any MCP-compatible AI application, and new data sources (for example Kubernetes) can be added as new servers without changing the agent.

- **FastMCP**: the library used to write the server.
- **langchain-mcp-adapters**: connects the MCP tools to LangGraph.
- **stdio transport**: the agent and the server talk through standard input and output, as two programs on the same machine.

### 8. Docker and Docker Compose
**Docker** runs each part of an application in an isolated box called a container. **Compose** starts several containers together from one file. Sherlog investigates Docker containers, and its demo shop is a Compose project. Sherlog reads Docker through the `docker` command-line tool.

### 9. Prometheus
A monitoring tool that records numbers over time: memory, request counts, error rate, response time. Docker only shows "now"; Prometheus gives **history**. Sherlog uses it for two things: letting agents see *when* something changed, and warning before a container runs out of memory.

The demo shop's services publish their numbers with the **prometheus-client** library.

### 10. FastAPI and Uvicorn
**FastAPI** is the web framework for Sherlog's HTTP API. **Uvicorn** is the server that runs it. FastAPI also generates API documentation automatically at `/docs`.

### 11. Server-Sent Events (SSE)
A simple way for a server to push updates to a browser over one connection. This is how the Activity panel shows each tool call live, instead of making you wait for the end.

### 12. Pydantic and pydantic-settings
**Pydantic** defines the exact shape of data and checks it. The agent's report is a Pydantic model: it *must* contain a root cause, a category, evidence and so on. If the model writes something malformed, it is rejected. **pydantic-settings** reads configuration from the `.env` file.

### 13. SQLite
A database stored in a single file, with no server to install. Sherlog uses it three ways:
- **History**: every investigation is saved.
- **Checkpoints**: paused investigations.
- **FTS5**: SQLite's built-in text search, used to search the runbooks with BM25 ranking (the classic keyword-ranking formula used by search engines).

### 14. HTML, CSS and JavaScript (no framework)
The web page is one file, `index.html`, with plain JavaScript. There is no React and no build step. It is simple to run and easy to explain.

### 15. Typer and Rich
**Typer** builds the `sherlog` command-line program. **Rich** prints coloured tables and panels in the terminal.

### 16. httpx
A library for making HTTP requests. Used to query Prometheus and to send webhook alerts.

### 17. Git and the GitHub CLI (`gh`)
The fix agent reads a project's code and history through `git`. An approved fix is committed on a new branch using a **git worktree** (a second, temporary working folder), so the user's own files are never touched. `gh` opens a draft pull request when the user chooses that.

### 18. pytest and pytest-asyncio
The testing tools. 82 tests run in about 20 seconds with no internet, no API key and no Docker, because the model and Docker are replaced with fakes.

### 19. Ruff
A linter: it checks the code for mistakes and style problems.

### 20. GitHub Actions
Runs the linter, the tests and the baseline eval automatically on every push, on Linux and Windows, and checks that the Docker image builds and starts (continuous integration).

### 21. Langfuse (optional)
A tracing tool. When switched on, it records every model call and tool call so you can inspect what happened.

---

## Part C. How the pieces come together

Follow one request from start to finish.

**1. You type a problem** in the browser and press Run diagnosis.

**2. The browser opens a streaming connection** to the FastAPI server (`/live/stream`).

**3. The server starts an investigation.** It looks in SQLite for similar past incidents (incident memory), then starts the MCP server as a small separate program.

**4. The LangGraph graph runs:**

```
triage -> plan -> investigate (x3, parallel) -> brief -> agent <-> tools -> critic -> approval -> remediate -> verify
```

| Step | What happens | Who does it |
|---|---|---|
| **triage** | Lists all containers. No AI call | Code |
| **plan** | Proposes up to three hypotheses | Lead (AI) |
| **investigate** | Each hypothesis is tested with its own tool calls | Investigators (AI), in parallel |
| **brief** | Findings are handed to the lead | Code |
| **agent / tools** | The lead runs extra checks if needed, then submits a report | Lead (AI) and MCP tools |
| guardrails (inside *tools*) | The report is checked against the calls really made | Code |
| **critic** | Tries to disprove the report; may send it back once | Reviewer (AI) |
| **approval** | The graph pauses for the human | LangGraph interrupt |
| **remediate** | Restarts the container | MCP tool |
| **verify** | Collects fresh data and judges whether it worked | AI |

**5. Every tool call goes through MCP** to the Docker command line or to Prometheus, and the result comes back as compact JSON.

**6. Every step is streamed** to the browser, which draws the hypothesis lanes, the map and the report.

**7. The result is saved** to SQLite. If it is waiting for approval, the graph's state is saved in the checkpoint file.

**8. When you approve**, the server resumes the graph from the checkpoint.

**The key design idea:** code controls the *process* (the order of steps, the budgets, the checks, the approval), and the AI makes the *judgement calls* inside each step. That is what makes the result reliable.

---

## Part D. What each file does

### Top level

| File | Purpose |
|---|---|
| `pyproject.toml` | Project name, version, dependencies, and the `sherlog` command |
| `uv.lock` | Exact versions of every package, so installs are repeatable |
| `.env` | Your private settings and API key. Never shared |
| `.env.example` | A template listing every setting |
| `README.md` | The project's front page |
| `LICENSE` | MIT licence |
| `Dockerfile` | Packages Sherlog itself as a container (simulated mode only) |
| `.github/workflows/ci.yml` | Automatic lint, tests and baseline eval on every push |

### `src/sherlog/` (main package)

| File | Purpose |
|---|---|
| `config.py` | All settings in one class, read from `.env` with the `SHERLOG_` prefix |
| `llm.py` | Creates the chat model for the chosen provider, with rate limiting and optional tracing |
| `api.py` | The HTTP API: start investigations, stream steps, approve fixes, follow-ups, postmortems, watch mode, code fixes |
| `cli.py` | The `sherlog` command and all its sub-commands |
| `store.py` | Saves and loads investigations in SQLite; finds similar past incidents |
| `repo.py` | Reads a git repository safely; commits a fix on a new branch; opens a draft pull request |
| `postmortem.py` | Turns an investigation record into a Markdown document. No AI involved |
| `notify.py` | Sends a message to a Slack-style webhook |
| `telemetry.py` | Reads the simulated incidents' data (metrics, logs, changes) |
| `mcp_server.py` | MCP server for the **simulated** incidents |
| `static/index.html` | The whole web interface |

### `src/sherlog/agent/` (the AI logic)

| File | Purpose |
|---|---|
| `graph.py` | The LangGraph state machine: all nodes and the routing between them |
| `team.py` | The team: hypothesis, finding and review data shapes, the team's prompts, and the investigator's loop |
| `report.py` | The report's data shape and the **guardrails** that check it |
| `prompts.py` | The instructions given to the AI in each role |
| `environments.py` | Describes the two "worlds" (simulated and live): which tools, which prompt, which report shape. This lets one graph serve both |
| `runner.py` | Starts the MCP server, runs the graph, streams events, collects statistics, resumes paused runs |
| `fixer.py` | The fix agent: reads code, proposes line edits, checks them |
| `followup.py` | Answers follow-up questions from the saved investigation transcript |

### `src/sherlog/live/` (real systems)

| File | Purpose |
|---|---|
| `docker_tools.py` | Read-only views of real containers: list, inspect, logs, stats, events. Hides secrets. Also the one action: restart |
| `metrics.py` | Queries Prometheus and summarises a series into a few numbers; calculates memory warnings |
| `server.py` | MCP server for the **live** tools |
| `watcher.py` | Watch mode: compares container states between checks, applies a cooldown and an hourly cap |
| `chaos.py` | Runs the demo shop and injects the seven faults; creates the demo source repository |

### `src/sherlog/simulator/` and `knowledge/`

| File | Purpose |
|---|---|
| `topology.py` | The ten services of the simulated system and their normal metric values |
| `scenarios.py` | The twelve simulated incidents, each with a known correct answer |
| `generator.py` | Builds a small database of fake telemetry for a scenario |
| `knowledge/` | Thirteen runbooks (how-to guides) and the BM25 search over them |

### `src/sherlog/evals/`

| File | Purpose |
|---|---|
| `baseline.py` | A rule-based investigator with no AI, for comparison |
| `runner.py` | Runs every simulated incident and scores the answers |
| `live.py` | Injects each real fault into the demo shop and scores the diagnosis |
| `robustness.py` | Eleven trick cases: healthy systems, misleading reports, recovered problems |

### `demo/` and `tests/`

| File | Purpose |
|---|---|
| `demo/app/main.py` | The demo shop: one program that plays gateway, orders, payments or load generator |
| `demo/docker-compose.yml` | Starts the shop's seven containers |
| `demo/prometheus.yml` | Tells Prometheus which services to read |
| `tests/conftest.py` | Shared test helpers, including the scripted fake model |
| `tests/test_agent.py` | The single agent, guardrails, approval, budget |
| `tests/test_team.py` | The team: planning, parallel work, review, failure handling |
| `tests/test_fix.py` | The fix agent and branch / pull-request delivery, on real temporary git repositories |
| `tests/test_live.py` | Docker tools, secret hiding, input validation |
| `tests/test_metrics.py` | Metric summaries and early warning |
| `tests/test_advanced.py` | Watch mode, verification, memory, follow-ups, postmortems |
| `tests/test_evals_and_api.py` | The eval runners and the HTTP API |
| `tests/test_simulator.py` | The simulated incidents |

---

## Part E. Important ideas explained simply

### What makes it "agentic"?
A normal program follows fixed steps. An agent **decides its own next step**. Sherlog's agents choose which container to inspect, which tool to use and when they have enough evidence. A fixed script cannot do this, because every outage is different.

### Guardrails
After the AI writes a report, plain code checks it. The report is **rejected** if:
- it blames a service that does not exist,
- it blames a service that nobody inspected,
- it cites evidence from a tool that was never called,
- its only evidence is runbooks (general advice, not facts about this incident).

After three rejections the run **fails closed**: it returns no report rather than an unsupported one.

### "Problem not found" and "already recovered"
Two honest outcomes that the first versions lacked.
- **Problem not found.** The report may name no container at all (`none`, category `not_reproduced`, action `none`). The agents are told to first confirm the reported symptom is real, and that a stopped container is a cause only when evidence links it to the symptom.
- **Already recovered.** The report carries a `still_happening` flag. Logs and metrics keep history, so they also show problems that are over. The log tool reports how long ago the last error was and how long ago the newest normal line was, so the model can tell the difference.

Guardrails enforce both in code: a "not found" report must blame nobody and propose nothing, and a recovered problem can never be offered a restart.

### Human in the loop
The AI can propose, but a human decides. The graph pauses before any change using LangGraph's `interrupt`. The paused state is stored in SQLite, so it survives a server restart.

### Tool budget
Each investigation has a limited number of tool calls. This controls cost and stops endless loops. When the budget is used up, the agent must write its report.

### Failing gracefully
If the plan fails, the lead investigates alone. If one investigator crashes, the others continue. If the review fails, the report that already passed the guardrails still stands. One broken piece never ruins the whole run.

### Secret redaction
Before anything reaches the AI, environment variables with names like KEY, SECRET, TOKEN or PASSWORD are replaced with `***`, and so are passwords inside URLs.

### Evals
An eval is an exam with known answers. Sherlog has two: twelve simulated incidents, and real faults injected into the demo shop. The answers are scored automatically for the right service and the right cause category.

### Baseline
A simple non-AI method solving the same problems. Without it, "92% accurate" means nothing. Sherlog's baseline gets 42%, which shows the AI adds real value.

### Ablation
Switching one feature off to measure whether it helps. Sherlog switched off runbook search and found accuracy did not drop. So the feature did not earn its place on that benchmark.

---

## Part F. Interview questions and answers

### About the project

**Q1. What problem does Sherlog solve?**
When an application breaks, the service showing the error is often not the one that caused it. An engineer must read logs across many services to find the real cause, which is slow and stressful. Sherlog does that investigation in under a minute and gives a report with evidence.

**Q2. Who would use it?**
Developers and on-call engineers who run applications in Docker. A developer can use it on their laptop; a small team can use watch mode to get a first diagnosis automatically.

**Q3. Why did you choose this project?**
I wanted a project that shows real agent engineering, not just a chatbot: tool use, multi-agent coordination, safety checks, human approval and measurement. Incident investigation needs all of these, and it is a real daily problem in every software company.

**Q4. What is the most interesting part?**
The honest evaluation. I built a multi-agent team and measured it against the single agent. It was not more accurate, and it cost about three times the tokens. I kept that result in the README instead of hiding it.

### About agents

**Q5. What is an AI agent?**
A program where an AI model decides the next step itself and can use tools to look things up or act. A chatbot only answers; an agent investigates.

**Q6. What is tool calling?**
The model outputs a structured request like "call `get_logs` with service = payments". My code runs it and returns the result. The model then decides what to do next.

**Q7. Why LangGraph and not a simple loop?**
A simple loop works for one agent. I needed more: parallel investigators, a reviewer loop, a pause for human approval, and saving state so a paused run survives a restart. LangGraph provides all of these as built-in features.

**Q8. Explain your graph.**
Triage lists the containers. The lead plans hypotheses. Investigators test them in parallel. Their findings are briefed back to the lead, which writes a report. The report passes guardrails, then a reviewer. If there is an executable fix, the graph pauses for approval, executes it, and verifies the result.

**Q9. How do the investigators run in parallel?**
With LangGraph's `Send`. After the plan, I return one `Send` per hypothesis. LangGraph runs them in the same step and collects their results into a list in the shared state, using a reducer that appends.

**Q10. What does the reviewer do, and why only once?**
It reads the briefing, the findings and the report and tries to find a concrete gap: contradicting evidence, a better explanation, a wrong category. It can send the report back one time. I limited it to once to keep cost bounded and avoid endless arguments between agents.

**Q11. What happens if the reviewer rejects a report that was actually correct?**
The lead re-checks and resubmits. If the revision goes nowhere, the original report still stands, because it had already passed the guardrails.

**Q12. Did multi-agent beat single-agent?**
Not measurably. Both got 16 of 18 fully right across my two evals. The team was one better on real faults and one worse on simulated ones, which is noise at one run each. The team costs two to three times the tokens. I keep it as the default because its reasoning is easier to audit: you can see which hypotheses were refuted.

### About reliability and safety

**Q13. How do you stop the AI from making things up?**
Three layers. First, guardrails in code reject a report that blames something not inspected or cites a tool not called. Second, the reviewer agent challenges the report. Third, a human approves any action.

**Q14. What are the limits of your guardrails?**
They check that the evidence came from tools that were really called. They do not check that each quoted finding matches the tool output word for word. That would be the next improvement.

**Q15. What can Sherlog change on my system?**
Only two things, each after approval: restart one container, and create a git branch or draft pull request. All other tools are read-only.

**Q16. How do you protect secrets?**
Environment variables whose names look secret are replaced with `***` before the model sees them, and so are passwords inside URLs. The fix agent cannot read `.env` or key files. Container names are validated against the real list before reaching a command, to prevent command injection.

**Q17. What if the model provider is down or rate limited?**
Every model call has retries with exponential backoff, and there is a rate limiter to stay inside the free tier. In team mode a failed investigator returns "inconclusive" instead of crashing the run.

### About MCP

**Q18. What is MCP and why use it?**
Model Context Protocol is a standard for exposing tools to AI models. My Docker tools are an MCP server, so they are separate from the agent. Any MCP client can use them, and I can add new servers, for example Kubernetes, without changing the agent.

**Q19. How does the agent talk to the MCP server?**
Over stdio. The runner starts the server as a child process and communicates through standard input and output. `langchain-mcp-adapters` turns the server's tools into LangChain tools.

### About evaluation

**Q20. How did you evaluate it?**
Two ways. A simulated benchmark of twelve incidents with known answers and distractors, and a live eval that injects real faults into running containers. Both score the root cause service and the cause category against ground truth.

**Q21. Why a simulated benchmark at all?**
It is repeatable and free of Docker, so it can run anywhere, and it includes traps, for example a harmless recent release next to the real cause.

**Q22. What is your baseline?**
A rule-based method with no AI: it walks the dependency graph and blames the deepest service with an abnormal metric. It gets 67% on the service and 42% on service plus category. It finds *where* fairly well but cannot tell *why*.

**Q23. What did the agent get wrong?**
Two scenarios. In one, it blamed a recent payments release instead of a batch job holding the database's connections; that is exactly the trap. In the other, it found the right service but called a memory leak "resource exhaustion".

**Q24. What is the weakness of your evaluation?**
It is small: seven real faults, twelve simulated incidents and eleven trick cases, one run each. A difference of one incident is noise. More runs and harder scenarios are needed for firm conclusions.

**Q25. Did anything you built turn out not to help?**
Yes. Runbook retrieval. Without it the agent scored the same and used fewer tokens. I report that in the README.

### About specific features

**Q26. How does watch mode work?**
It polls the container list every ten seconds and compares it with the previous poll. A container that stopped, was OOM-killed, restarted or turned unhealthy triggers an investigation. A per-container cooldown and an hourly cap prevent it from burning the model quota.

**Q27. How does the early warning work?**
It reads each service's memory from Prometheus, fits a straight line to the last three minutes, and calculates when memory would reach the limit. If that is within fifteen minutes and memory is already above half the limit, it starts an investigation.

**Q28. How does the fix agent work?**
It gets the diagnosis and read-only access to the repository at the latest commit. It can list files, read them, search, and look at git history. It proposes edits as line ranges. The edits are checked: the file must have been read, the lines must exist, and a Python file must still parse. A human then sees the diff and chooses a local branch or a draft pull request.

**Q29. How do you make sure the fix agent does not damage the user's files?**
It reads from the committed version, not the working folder. The fix is committed in a temporary git worktree on a new branch. The user's checked-out files and current branch are never touched.

**Q30. A bug you hit while building it?**
The fix agent first used find-and-replace edits. The model could not reproduce file text exactly, so its changes were rejected three times. I switched to line-range edits, which match the numbered view the agent reads, and it worked.

**Q31. How does fix verification work?**
After an approved restart, the graph waits a few seconds, collects fresh container state and the last minute of logs, and asks the model for a structured verdict: resolved or not, and why.

**Q32. How does incident memory work?**
Past diagnoses of the same project with a similar problem statement are found by word overlap and added to the briefing as hints. The prompt says clearly they are hints and not evidence.

### About design and trade-offs

**Q33. Why one graph for simulated and live systems?**
An `Environment` object describes the tools, prompt and report shape for each world. The graph is written once. This keeps the logic consistent, so what I measure on the benchmark is the same code that runs on real containers.

**Q34. Why SQLite?**
It is a single file with no server to run, which is right for a tool that runs on one machine. It covers history, checkpoints and text search.

**Q35. Why no frontend framework?**
The interface is one page. Plain JavaScript keeps it simple to run with no build step. For a larger product I would use a framework.

**Q36. How do you test code that depends on an AI model?**
I replace the model with a scripted fake that returns prepared replies. That makes tests fast, free and repeatable. Docker is faked too, and the fix agent is tested on real temporary git repositories.

**Q37. How would you scale it?**
Move from polling to event-driven triggers, put investigations on a job queue with workers, replace SQLite with Postgres, replace the single access token with user accounts, and add MCP servers for Kubernetes and cloud log services.

**Q38. What would you improve next?**
Three things: a stricter guardrail that checks each finding against the actual tool output, more eval runs on harder scenarios, and an eval for the fix agent and the early warning.

**Q39. What are its current limitations?**
It covers Docker on one machine only. The evals are small, one run per case. The fix agent succeeded on one real bug. The early warning covers memory only. And "problem not found" rests on the model's judgement: guardrails make such a report harmless, but cannot prove the problem is absent.

**Q41. Did you find any false positives, and what did you do?**
Yes, and it is my best example of testing honestly. I typed a made-up problem, "I am getting error 401", on a healthy system. Sherlog blamed an unrelated container that had been stopped for ten days, at 100% confidence, and offered to restart it. Its own hypotheses about a 401 had both been refuted, but the report form forced it to name something. I added a "problem not found" outcome, told every agent to confirm the symptom first and to link any blamed container to it, made the reviewer check that link, and blocked restarts for such reports.

**Q42. How do you know the fix worked?**
I wrote eleven trick cases as a permanent eval: healthy systems with invented symptoms, an unrelated stopped container, a user blaming the wrong service, a vague report, a problem that had already recovered, two faults at once, and a user dictating the answer. The single agent passed all eleven, and so did the agent team. I also re-ran the real faults to make sure it had not started missing real problems: seven of seven located.

**Q43. Did that testing find anything else?**
Two more things. Thirty seconds after a fault was repaired, Sherlog reported it in the present tense, because logs and metrics still held the old errors. I added the `still_happening` flag and log-recency fields. And brief connection errors at container start-up were mistaken for a fault, which I addressed in the prompts.

**Q44. Is the agent team as robust as the single agent?**
On this eval, yes: it passed all eleven trick cases. Its first run was cut short by the free model quota: three cases ran, two passed and one failed, where it named the gateway on a healthy system. I tightened the prompt for that and re-ran all eleven, and the team passed every one. It is still one run per case, so I call it encouraging, not proven. Before the re-run I said so in the README rather than report a number I do not have.

**Q45. How is the web interface built?**
One HTML file with plain JavaScript and no build step. It has a sidebar and a slim top bar, light and dark themes, a command palette on Cmd+K, a progress tracker for each investigation, notifications, real URLs so the back button works, and sortable tables.

**Q40. How much does it cost to run?**
Nothing. It runs on the free tiers of Gemini or Groq, or locally with Ollama. A single-agent diagnosis uses about 10,000 tokens and a team diagnosis about 31,000.

---

## Part G. Quick revision sheet

- **One line:** an AI incident investigator for Docker applications.
- **Core loop:** plan hypotheses, test in parallel, report, guardrails, review, approve, fix, verify.
- **Stack:** Python, LangGraph, MCP, Gemini, FastAPI, SQLite, Docker, Prometheus.
- **Safety:** read-only tools, guardrails, human approval, secret redaction.
- **Proof:** every real fault located; 42% baseline versus 83 to 92% for the agents; 11 of 11 trick cases for the single agent and for the team.
- **Honest findings:** the team did not beat the single agent; runbooks did not help; the first version blamed an unrelated container for a problem that did not exist.
- **Best story:** "I found a false positive in my own tool, fixed it, and built a permanent test for it."
