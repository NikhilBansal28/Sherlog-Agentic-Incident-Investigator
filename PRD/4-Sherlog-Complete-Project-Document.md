# Sherlog: Complete Project Document

**An AI incident investigator for containerised applications**

| | |
|---|---|
| **Project** | Sherlog ("Sherlock" for logs) |
| **Author** | Nikhil Bansal |
| **Type** | Agentic AI application |
| **Status** | Built, tested and evaluated |
| **Licence** | MIT |
| **Document date** | November 2026 |

---

## Contents

1. Summary
2. The problem
3. Why this problem matters every day
4. The solution
5. Who it is for
6. Goals and non-goals
7. Features
8. How it works
9. Technology
10. Safety and privacy
11. Results
12. What it is like to use
13. Project structure
14. How it was built: the journey
15. Limitations
16. Future work
17. Glossary

---

## 1. Summary

Modern applications are made of many small services that depend on each other. When one fails, others fail with it, and the error a customer sees usually appears far from where the trouble started. Finding the real cause is slow, stressful work for an engineer.

**Sherlog automates that first investigation.** You describe the symptom in plain words, or Sherlog notices a failure on its own. A team of AI agents inspects the real running containers, tests several explanations in parallel, and produces a report naming the root cause, with evidence and a fix. Every conclusion is checked by rules, challenged by a reviewer agent, and no change is made without human approval.

On real injected faults, Sherlog found the right container every time, in about 10 to 45 seconds. On a simulated benchmark it was fully correct on 10 to 11 of 12 incidents, against 5 of 12 for a method without AI. On eleven trick cases built to provoke a wrong answer, such as an invented problem on a healthy system, the single agent and the agent team each passed all eleven. It runs entirely on free AI model tiers.

---

## 2. The problem

### 2.1 Applications are chains

A typical online shop is not one program. It is several:

```
customer -> gateway -> orders -> payments -> database
                          \
                           -> cache
```

Each service depends on the next. This design is called *microservices*, and nearly every modern company uses it.

### 2.2 When a link breaks, the wrong place shows the error

If the cache stops, the orders service fails. Then the gateway fails. The customer sees "checkout error" at the gateway.

**The symptom appears at the front. The cause is somewhere at the back.**

### 2.3 Finding the cause is manual detective work

An engineer must:

1. Check which services are running.
2. Open the logs of the service showing the error.
3. Read the error and work out which dependency it points to.
4. Open that service's logs, and repeat.
5. Check whether anything was released or changed recently.
6. Decide what the real cause is, and how to fix it.

This takes **20 to 30 minutes or more**, needs deep knowledge of the system, and often happens at night under pressure, while customers cannot use the product.

### 2.4 Problem statement

> **When an application fails, engineers spend too long finding where the failure started, because the visible error is usually not at the source and the clues are scattered across many services.**

---

## 3. Why this problem matters every day

- **It happens constantly.** Every company running software has incidents: a service crashes, a release has a bug, a password changes, memory runs out.
- **Downtime costs money.** While checkout is down, an online shop earns nothing. Most of an outage's duration is spent *finding* the cause, not fixing it.
- **It burns people out.** Engineers on call are woken at night to do this investigation.
- **Knowledge is uneven.** A senior engineer finds the cause in minutes; a new team member may take an hour. The knowledge lives in people's heads.
- **The same incidents repeat.** Teams solve the same kind of problem again without remembering the last time.
- **Small teams have no on-call staff at all.** A solo developer or small startup has nobody watching at 3 a.m.

A tool that does the first investigation quickly, shows its evidence, and remembers past incidents addresses each of these.

---

## 4. The solution

**Sherlog is an AI detective for broken applications.**

| The manual way | With Sherlog |
|---|---|
| An engineer reads logs service by service | AI agents read them in parallel |
| 20 to 30 minutes | 20 to 45 seconds |
| Depends on who is on call | The same method every time |
| Conclusions rest on experience | Conclusions must cite evidence, checked by rules |
| The fix is done from memory | Fix steps are written out; simple fixes run after approval |
| "It's restarted" is assumed to mean "fixed" | The fix is verified |
| Nobody watches at night | Watch mode detects and investigates automatically |
| A leak is found after the crash | An early warning comes before the failure |
| Lessons are forgotten | Past incidents are recalled as hints |

### What makes Sherlog different from a chatbot

A chatbot answers from what it already knows. Sherlog **investigates**: it decides what to look at, uses tools to read the real system, follows the evidence, and has its conclusion checked. That is what "agentic AI" means.

---

## 5. Who it is for

| User | How they use it |
|---|---|
| **Developer on a laptop** | "My app broke after I changed something. What is wrong?" |
| **On-call engineer** | Gets a first diagnosis with evidence instead of starting from zero |
| **Small team or startup** | Watch mode gives a diagnosis even when nobody is watching |
| **Junior engineer** | Sees how an investigation is reasoned, step by step |
| **Team lead** | Gets a written postmortem for every incident |

---

## 6. Goals and non-goals

### Goals

1. Find the service where a failure **originates**, not just where it shows.
2. Back every conclusion with evidence the agent really collected.
3. Never change a system without human approval.
4. Show the reasoning, so a human can check it.
5. Measure accuracy honestly, against a baseline.
6. Run at zero cost.

### Non-goals

- Replacing engineers. Sherlog does the first investigation; a human decides.
- Fixing problems automatically without approval.
- Supporting every platform. It covers Docker on one machine.
- Being a monitoring dashboard. It investigates; tools like Grafana display.

---

## 7. Features

### Core

| Feature | What it does |
|---|---|
| **Live diagnosis** | Investigates real running containers from a plain-language description |
| **Agent team** | A lead, parallel investigators and a reviewer work the incident together |
| **Single-agent mode** | One agent, faster and cheaper |
| **Evidence guardrails** | Rejects reports that are not backed by collected evidence |
| **Honest "nothing found"** | Answers "Problem not found" when nothing shows the reported problem, and "Already recovered" when it is over, instead of blaming something |
| **Human approval** | Pauses before any change; the pause survives a restart |
| **Fix verification** | Checks after a fix whether the problem is gone |

### Going further

| Feature | What it does |
|---|---|
| **Code fix** | Reads the application's code and history and proposes a minimal change |
| **Delivery choice** | The user picks a local branch or a draft GitHub pull request |
| **Watch mode** | Detects failures and investigates without being asked |
| **Early warning** | Notices memory climbing towards a limit, before failure |
| **Incident memory** | Recalls similar past incidents as hints |
| **Follow-up questions** | Answers questions about a finished diagnosis |
| **Postmortem export** | Produces a written incident summary |
| **Chat alerts** | Sends watch-mode diagnoses to Slack, Discord or Teams |

### Supporting

| Feature | What it does |
|---|---|
| **Web interface** | Four pages: Diagnose, Incidents, Practice lab, Evaluations. Light and dark themes, a command palette (Cmd+K), a progress tracker, notifications and shareable links |
| **Command line** | Every function is also available as a `sherlog` command |
| **Demo shop** | A real small application with seven faults to inject |
| **Practice lab** | Twelve simulated incidents, no Docker needed |
| **Evaluations** | Automatic scoring against known answers, including eleven trick cases built to provoke wrong answers |

---

## 8. How it works

### 8.1 The flow

```
   You describe a problem          Watch mode notices a failure
              \                          /
               v                        v
        +-------------------------------------+
        | 1. TRIAGE: list all containers      |
        +-------------------------------------+
                         |
        +-------------------------------------+
        | 2. LEAD: propose up to 3 hypotheses |
        +-------------------------------------+
              /          |           \
     +-----------+ +-----------+ +-----------+
     | 3. Invest-| | 3. Invest-| | 3. Invest-|   (at the same time)
     | igator H1 | | igator H2 | | igator H3 |
     +-----------+ +-----------+ +-----------+
              \          |           /
        +-------------------------------------+
        | 4. LEAD: weigh findings, write report|
        +-------------------------------------+
                         |
        +-------------------------------------+
        | 5. GUARDRAILS: is there evidence?   |--- no ---> back to step 4
        +-------------------------------------+
                         | yes
        +-------------------------------------+
        | 6. REVIEWER: try to disprove it     |--- challenge (once) --> step 4
        +-------------------------------------+
                         | accept
        +-------------------------------------+
        | 7. HUMAN APPROVAL                   |
        +-------------------------------------+
                         | approve
        +-------------------------------------+
        | 8. FIX, then 9. VERIFY              |
        +-------------------------------------+
```

### 8.2 The team

| Role | Responsibility |
|---|---|
| **Lead** | Proposes hypotheses; weighs the findings; writes the report |
| **Investigator** | Tests one hypothesis, looking for evidence against it as well as for it |
| **Reviewer** | Tries to disprove the report; may send it back once |
| **Fix agent** | Reads the code and proposes a change, when the cause is in the code |

### 8.3 The tools

All tools are read-only.

| Tool | Answers the question |
|---|---|
| List containers | What is running, stopped or restarting? |
| Get logs | What errors is this service reporting? |
| Inspect container | Why did it stop? What are its settings? |
| Get stats | How much memory and processor is it using now? |
| Get events | When did things start, stop or restart? |
| Get metric history | How did memory, errors or speed change over time? |

### 8.4 The checks that make it trustworthy

0. **Confirm the problem first.** The agents check that the reported symptom is real and still happening. If not, the answer is "Problem not found" or "Already recovered", and no container is blamed.
1. **Guardrails.** A report is rejected if it blames a service that was not inspected, or cites a tool that was not called.
2. **Fail closed.** After three rejections, no report is given, rather than an unsupported one.
3. **Reviewer.** A second agent challenges the conclusion.
4. **Human approval.** Nothing changes without a person's consent.
5. **Verification.** After a fix, Sherlog confirms the result.

### 8.5 Design principle

> **Code controls the process. AI makes the judgements.**

The order of steps, the budgets, the evidence checks and the approval gate are fixed in code. The AI decides what to inspect and what the evidence means. This is what keeps an AI system predictable.

---

## 9. Technology

| Layer | Technology | Role |
|---|---|---|
| Language | Python 3.12 | Everything is written in it |
| AI model | Gemini (default), Groq, Ollama | The reasoning |
| Agent framework | LangGraph | Steps, parallel work, pause for approval, saved state |
| Tool standard | MCP (Model Context Protocol) | Connects agents to Docker and Prometheus |
| Target platform | Docker, Docker Compose | What Sherlog investigates |
| Metrics | Prometheus | History of memory, errors and speed |
| Web API | FastAPI, Uvicorn | Serves the interface and the API |
| Live updates | Server-Sent Events | Shows each step as it happens |
| Data checking | Pydantic | Enforces the shape of reports |
| Storage | SQLite | History, paused runs, runbook search |
| Interface | HTML, CSS, JavaScript | One page, no build step |
| Command line | Typer, Rich | The `sherlog` command |
| Code access | Git, GitHub CLI | Reading code, creating branches and pull requests |
| Testing | pytest, Ruff, GitHub Actions | 82 automated tests, linting, continuous integration on Linux and Windows |
| Tracing | Langfuse (optional) | Recording model and tool calls |

**Why these choices**

- **LangGraph** because the work needs parallel agents, a human pause and saved state, which a simple loop does not give.
- **MCP** because it separates tools from agents, so new data sources can be added without changing the agents.
- **SQLite** because it needs no server, which suits a tool running on one machine.
- **Free model tiers** because the project was required to cost nothing to run.

---

## 10. Safety and privacy

| Concern | How Sherlog handles it |
|---|---|
| **Could it damage my system?** | All tools are read-only. The only actions are restarting one container and creating a git branch or pull request, each after approval |
| **Could it act on its own?** | No. Watch mode investigates alone but never fixes alone |
| **Could it invent an answer?** | Guardrails reject unsupported reports; a reviewer challenges them |
| **Are my passwords sent to the AI?** | Settings with secret-looking names and passwords in URLs are replaced with `***` first |
| **Can the fix agent read my secret files?** | No. `.env` files, key files and similar cannot be read or edited |
| **Does a code fix overwrite my work?** | No. It is committed on a separate branch in a temporary copy |
| **Who can open the interface?** | Only the same computer, by default. To reach it from other machines you must set an access token, and every request then needs it |

**What is sent to the AI provider:** container logs and states, non-secret settings, and, for code fixes, source files. Secrets printed inside logs or written into ordinary source files are **not** caught. Check your organisation's rules before using it on confidential systems.

---

## 11. Results

All results are from the model `gemini-3.5-flash-lite` on its free tier.

### 11.1 Real faults

Faults were injected into the running demo shop: stopped services, a bad release, a wrong password, a memory leak and slow database work.

| Investigator | Right container | Fully correct | Average time | Average tokens |
|---|---|---|---|---|
| Single agent (first run, 6 faults) | 6 of 6 | 5 of 6 | 21 s | 10,304 |
| Single agent (re-run after the "not found" fix, 7 faults) | 7 of 7 | 6 of 7 | 8 s | about 16,800 |
| Agent team (6 faults) | 6 of 6 | 6 of 6 | 44 s | 31,060 |

### 11.2 Simulated benchmark

Twelve incidents with known answers and deliberate traps.

| Investigator | Right service | Fully correct |
|---|---|---|
| Rule-based baseline, no AI | 24 of 36 (67%) | 15 of 36 (42%) |
| Single agent | 11 of 12 (92%) | 11 of 12 (92%) |
| Single agent, no runbooks | 12 of 12 (100%) | 11 of 12 (92%) |
| Agent team | 11 of 12 (92%) | 10 of 12 (83%) |

### 11.3 Trick cases

Eleven cases built to provoke a wrong, confident answer: healthy systems with invented symptoms, an unrelated stopped container, a user blaming the wrong service, a vague report, a problem that had already recovered, two faults at once, and a user dictating the answer.

| Investigator | Result |
|---|---|
| Single agent | 11 of 11 passed |
| Agent team | 11 of 11 passed (an earlier, partial run failed one case; the prompt was tightened and the full run passed it) |

These cases exist because the first version failed the simplest one. Asked about an error that did not exist, it blamed an unrelated container that had been stopped for ten days, at 100% confidence, and offered to restart it.

### 11.4 Findings

1. **The agents clearly beat the non-AI baseline:** roughly double the fully correct answers.
2. **The team did not measurably beat the single agent.** Each got 16 of 18 across both evaluations. The team uses two to three times the tokens and about twice the time. Its benefit is that its reasoning is visible.
3. **Runbook search did not help** on this benchmark.
4. **Failures were understandable:** a recent release blamed instead of a background job, and a leak labelled as resource exhaustion.
5. **It could be tricked, until that was tested.** Three wrong behaviours were found and fixed: blaming an unrelated stopped container, reporting a recovered problem as current, and mistaking start-up noise for a fault.

### 11.5 Individual feature checks

| Feature | Checked on | Outcome |
|---|---|---|
| Watch mode | Redis stopped without warning | Noticed in 8 s; diagnosis 46 s after the stop |
| Fix and verification | Redis restart, approved | Checkout went from error to working; verified |
| Code fix | A real bug in payments | One-line fix proposed in 5 steps; delivered to a branch |
| Early warning | A slow memory leak | Warning 74 s after it began, at 54% of the limit, while the shop still worked |

---

## 12. What it is like to use

**Scenario: checkout stops working.**

1. You open Sherlog and type: *"Checkout returns 502 errors."*
2. The Activity panel shows the lead proposing three explanations.
3. Three investigators check them at once. Each explanation is marked supported or refuted.
4. On the map, checked services turn blue and the culprit turns red.
5. The report appears: **Root cause: redis. It has stopped, so orders cannot connect.**
6. You see the evidence, the rejected explanations and the fix steps.
7. A box asks for approval to restart Redis. You press **Approve and run**.
8. Sherlog restarts it, checks again, and shows **Fix verified**.
9. You ask: *"How do I stop this happening again?"* and get a specific answer.
10. You export the postmortem for your team.

Total time: about two minutes, most of it reading.

---

## 13. Project structure

```
sherlog/
  src/sherlog/
    agent/         the AI logic: graph, team, guardrails, fix agent
    live/          real systems: Docker tools, metrics, watch mode, fault injection
    simulator/     twelve simulated incidents
    knowledge/     runbooks and their search
    evals/         automatic scoring
    static/        the web interface
    api.py         the web API
    cli.py         the sherlog command
    repo.py        git access and fix delivery
    store.py       saved history and memory
  demo/            the demo shop
  evals/results/   saved exam results
  tests/           82 automated tests
  docs/            screenshots
  PRD/             these documents
  README.md        the project's front page
```

About 5,100 lines of Python, plus one HTML file for the interface.

---

## 14. How it was built: the journey

| Stage | What was built | What was learned |
|---|---|---|
| 1 | A single agent on simulated incidents, with guardrails and a baseline | An eval and a baseline are needed from day one |
| 2 | A web interface with live steps | Seeing the agent work makes the project understandable |
| 3 | **Live mode on real Docker containers** | The simulated version felt abstract; real containers made it useful |
| 4 | Watch mode, fix verification, memory, follow-ups, postmortems | A fix is not done until it is verified |
| 5 | An enterprise-style interface | Dense, plain design reads as more professional |
| 6 | **The agent team** | Measured: not more accurate than one agent, and costlier |
| 7 | **The fix agent** with branch or pull-request delivery | The first edit format failed; line ranges worked |
| 8 | **Prometheus metrics and early warning** | "Killed in N minutes" was wrong wording; it was corrected |
| 9 | Renamed to Sherlog, licence, documentation | |
| 10 | **False-alarm fix and trick-case eval** | The owner typed an invented error and Sherlog blamed an innocent container. A tool must be allowed to say "nothing found" |
| 11 | A new interface, brand colour and logo | A themed app shell reads as a product; colour should mean status, not decoration |

**Three lessons worth repeating**

- **Measure what you build.** Two features (the team, runbook search) did not improve accuracy. Knowing that is more valuable than assuming they did.
- **Reliability comes from the structure around the AI:** budgets, evidence checks, approval, verification.
- **Test for wrong answers, not only right ones.** The most serious flaw was found by typing a problem that did not exist.
- **Report limits honestly.** Every claim in this document is backed by a run or marked as untested.

---

## 15. Limitations

| Area | Limitation |
|---|---|
| **Scope** | Docker containers on one machine. No Kubernetes or cloud services |
| **Evaluations** | Small: seven real faults, twelve simulated incidents and eleven trick cases, one run each. One answer changes the score noticeably |
| **"Problem not found"** | Rests on the model's judgement. Guardrails make such a report harmless (nobody blamed, nothing proposed) but cannot prove the problem is absent |
| **Fix agent** | Succeeded on one real bug. Its only automatic check is that Python still parses. Every diff needs human review |
| **GitHub delivery** | Tested with a simulated GitHub tool, not against a real repository |
| **Early warning** | Memory only. Tested on one leak. False-warning rate not measured |
| **Metrics** | Needs Prometheus set up with specific naming conventions |
| **Guardrails** | Check that evidence came from real tool calls, not that each quote is exact |
| **Watch mode** | Cannot tell a deliberate stop from a failure |
| **Security** | One shared access token, not user accounts, and plain HTTP. Needs an HTTPS proxy before use across a network |
| **Quota** | Free AI tiers have daily limits; a team run uses about 11 requests |

---

## 16. Future work

1. **Repeat every eval several times**, to replace single runs with averages.
2. **Stricter guardrails** that compare each finding with the actual tool output.
3. **Larger evaluations:** more runs, harder scenarios, and evals for the fix agent and early warning.
4. **Kubernetes support** as an additional tool server.
5. **Log history** through a tool such as Loki.
6. **Running the tests on a proposed fix** before showing it.
7. **Early warning for more signals:** error rate, response time, disk.
8. **User accounts**, in place of the single shared access token, so a team can share one instance.
9. **Comparison of several AI models** on cost and accuracy.

---

## 17. Glossary

| Term | Meaning |
|---|---|
| **Agent** | An AI program that decides its own next step and uses tools |
| **Agentic AI** | AI that acts and investigates, rather than only answering |
| **Baseline** | A simple method used as a comparison point |
| **Container** | An isolated box that runs one part of an application |
| **Docker** | The software that runs containers |
| **Eval** | An exam with known answers, scored automatically |
| **Guardrails** | Rules that check an AI's output |
| **Hypothesis** | A possible explanation that still needs checking |
| **Incident** | A failure that needs investigating |
| **LangGraph** | The framework that organises the agents' steps |
| **LLM** | Large language model: the AI that reads and writes text |
| **Logs** | The record a program writes about what it is doing |
| **MCP** | A standard for connecting tools to AI models |
| **Microservices** | An application built from many small services |
| **On-call** | Being responsible for responding to failures, often at night |
| **Postmortem** | A written review of an incident |
| **Prometheus** | A tool that records system measurements over time |
| **Pull request** | A proposed code change, sent for review |
| **Root cause** | Where a problem truly started |
| **Runbook** | A written guide for handling a known kind of problem |
| **Token** | The unit AI usage is measured in; roughly a short word |
| **Tool calling** | An AI asking a program to run a function for it |
| **False positive** | A wrong alarm: blaming something that is not the cause |
| **Trick case** | A test designed to tempt the AI into a wrong answer |

---

## Closing

Sherlog shows that an AI system can be made dependable by surrounding the model with structure: limited tools, evidence checks, a second opinion, human approval and verification. It solves a problem every software team meets daily, it was measured rather than assumed to work, and its limits are stated openly.

**Related documents in this folder**

1. `1-Sherlog-Simple-Guide.md`: how to use Sherlog, step by step.
2. `2-Sherlog-Technical-Report-and-Interview-Guide.md`: every technology and file, with interview questions and answers.
3. `3-Sherlog-Features-and-Incident-Reports.md`: every feature and the report of each incident run.
