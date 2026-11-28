# Sherlog: The Simple Guide

*What Sherlog is, how it works, and how to use it, explained without technical language.*

---

## 1. What is Sherlog?

**Sherlog is a detective for broken software.**

The name is "Sherlock" plus "logs". Logs are the diary a piece of software keeps about what it is doing. When something goes wrong, the clues are in that diary. Sherlog reads the clues and tells you who the culprit is.

### An everyday comparison

Think of an online shop as a restaurant:

| In the restaurant | In the software |
|---|---|
| The waiter who takes your order | The **gateway** (the front door of the shop) |
| The kitchen that prepares the order | The **orders** service |
| The cashier who takes payment | The **payments** service |
| The storeroom and the account book | The **databases** (Postgres and Redis) |

Now suppose customers start complaining: "My order never arrives!"

The customer only sees the waiter. But the waiter is usually not the problem. Maybe the kitchen stopped. Maybe the storeroom is locked. Maybe the cashier's machine is broken. Someone has to walk through the whole restaurant, ask everyone what happened, and find where the trouble really started.

**In a software company, that "someone" is an engineer, and it can take 20 to 30 minutes of stressful searching, often in the middle of the night. Sherlog does that walk-through in under a minute.**

---

## 2. What does Sherlog actually do?

You tell Sherlog the problem in your own words, for example:

> "Checkout returns 502 errors"

Sherlog then:

1. **Looks at every part of your application** to see what is running and what has stopped.
2. **Makes a few guesses** about what could be wrong (it calls these *hypotheses*).
3. **Checks each guess** by reading the diaries (logs) and the health records of each part.
4. **Tells you the real cause**, with proof.
5. **Tells you how to fix it**, step by step.
6. **Fixes it for you if it is simple** (for example, restarting a stopped part), but only after you press **Approve**.
7. **Checks that the fix worked.**

Sherlog is also honest when there is nothing to find. If nothing it checks shows the problem you described, it answers **"Problem not found"** and blames nobody. If the problem already went away by itself, it says **"Already recovered"** and does not offer a restart.

It can also do this **without being asked**. If you turn on *Watch mode*, Sherlog keeps an eye on your application and starts investigating the moment something breaks, or even a little before.

---

## 3. Who is on Sherlog's team?

Sherlog does not work as one detective. It works as a small team, like a police station.

| Team member | Job | Real-life comparison |
|---|---|---|
| **Lead** | Reads the complaint and lists up to three possible explanations | The senior detective who says "it could be A, B or C" |
| **Investigators** (up to three) | Each one checks a single explanation, all at the same time | Junior officers each sent to check one suspect |
| **Reviewer** | Reads the final report and tries to find holes in it | The senior officer who says "are you sure? prove it" |
| **Fix agent** | If the problem is in the program's code, proposes the exact change | The repair person who shows you what they will change before touching anything |

There is also a strict **rule checker** (called *guardrails*). It throws out any report that blames something nobody actually looked at. Sherlog is not allowed to guess and present the guess as a fact.

---

## 4. What you need before you start

You need four free things on your computer:

1. **Docker Desktop**: the program that runs applications in small boxes called *containers*.
2. **Python 3.12** and **uv**: the tools that run Sherlog itself.
3. **A free AI key** from Google (Gemini). This is like a password that lets Sherlog use Google's AI model. It costs nothing.
4. **The Sherlog project folder** on your computer.

The key goes into a small settings file called `.env`, on the line `SHERLOG_API_KEY=`.

---

## 5. Starting Sherlog (three commands)

Open the **Terminal** in the Sherlog folder and type these one at a time.

**Step 1. Start the practice shop.**

```
uv run sherlog demo reset
```

This starts a small pretend online shop on your computer. It is a real running application, made only for practising.

**Step 2. Start Sherlog.**

```
uv run sherlog serve
```

**Step 3. Open the page.**

Open your web browser and go to: **http://127.0.0.1:8000**

You will now see the Sherlog screen.

---

## 6. A tour of the screen

**Left side (the sidebar)**

- **The Sherlog logo** at the top. The mark is a letter S drawn as a trail: it starts at a small ring (the symptom) and ends at a solid dot (the root cause).
- **Environment**: which application Sherlog is looking at. Choose `sherlog-demo` for the practice shop.
- **The menu**, described below.

**Top bar**

- **Search or jump to…**: press `⌘K` (or `Ctrl K`) to jump to any page, action or past incident.
- **Model**: which AI is being used.
- **Docker**: how many containers Sherlog can see.
- **Metrics**: whether Sherlog can see memory history.
- **Watch**: whether Sherlog is watching on its own.
- **Theme button**: switches between light, dark and your system's setting.

**The menu**

| Page | What it is for |
|---|---|
| **Diagnose** | Ask Sherlog to find a problem. This is the main page. |
| **Incidents** | A list of every investigation Sherlog has done. |
| **Practice lab** | Twelve pretend problems to try, no Docker needed. |
| **Evaluations** | Sherlog's exam results: how often it gets the right answer. |

**On the Diagnose page**

- **New investigation**: the box where you type the problem.
- **Watch mode**: the switch that makes Sherlog watch by itself.
- **Containers**: the list of all the parts, each with a green, yellow or red dot, and its memory use.
- **Activity**: a live view of what the team is doing right now. A progress line at its top shows the stage: Triage, Hypotheses, Investigate, Report, Review, Result. A clock shows the time taken, and a **Stop** button cancels the run.
- **Service topology**: a map showing which part depends on which.
- **Root cause analysis**: the final report.

---

## 7. Full demo: break the shop and let Sherlog fix it

This is the best demo to show anyone. It takes about three minutes.

### Step 1. Check that the shop works

Open **http://localhost:8080/checkout** in your browser. You should see `{"status":"ok"}`. The shop is healthy.

### Step 2. Break the shop on purpose

Open a **second Terminal window** and type:

```
uv run sherlog demo redis-down
```

This switches off one part of the shop, called Redis (the shop's quick-memory storage).

### Step 3. See that it is broken

Refresh **http://localhost:8080/checkout**. Now it shows an error. The shop is down, exactly as a customer would see it.

### Step 4. Ask Sherlog

In Sherlog, type this in the **New investigation** box:

> Checkout returns 502 errors

Press **Run diagnosis**.

### Step 5. Watch the team work

In the **Activity** panel you will see:

- The Lead writes three possible explanations: **H1**, **H2**, **H3**.
- Three investigators start checking them at the same time.
- Each explanation gets a verdict: **supported** (this is it) or **refuted** (not this).
- The map lights up: blue boxes are parts that were checked, the red box is the culprit.

### Step 6. Read the report

After about a minute, the **Root cause analysis** panel shows:

- **Root cause: redis**
- **Category:** dependency down (a part that others need has stopped)
- **Evidence:** the exact lines from the logs that prove it
- **Hypotheses tested:** which guesses were right and wrong
- **Remediation steps:** the commands to fix it

### Step 7. Approve the fix

A yellow box says **Approval required**. Sherlog wants to restart Redis but is waiting for you.

Press **Approve and run**.

### Step 8. See the proof

Sherlog restarts Redis, waits a few seconds, checks again, and shows a green box: **Fix verified**.

Refresh **http://localhost:8080/checkout**. The shop works again.

### Step 9. Ask a question

In the **Questions** box at the bottom of the report, type:

> How do I stop this happening again?

Sherlog answers from what it found during the investigation.

### Step 10. Save the report

Click **Export postmortem**. You get a document describing the whole incident, ready to share with a team.

---

## 8. More things to try

After each one, repair the shop with `uv run sherlog demo reset`.

### A. A bug in the program's code

```
uv run sherlog demo payments-bad-release
```

Ask: *"Checkout is failing since the last release"*.

Sherlog finds a mistake inside the payments program. A restart cannot fix a mistake in code, so Sherlog does not offer one. Instead, scroll to **Code fix** in the report and press **Propose a fix**. Sherlog shows the exact line it would change (red is the old line, green is the new line). Then it asks **where the fix should go**:

- **Local branch**: saved safely on your computer as a separate copy.
- **Draft pull request on GitHub**: sent to GitHub for your team to review.

Nothing is changed until you choose.

### B. A wrong password

```
uv run sherlog demo payments-wrong-db-password
```

Ask: *"Checkout is failing"*.

Sherlog finds that the payments part is using the wrong password for the database, and tells you that the setting must be corrected. It knows a restart would not help.

### C. A slow leak, caught early

Turn on **Watch mode** first. Then:

```
uv run sherlog demo orders-slow-leak
```

Do not type anything. Within about a minute, Sherlog notices that one part's memory is filling up steadily, like a bucket under a dripping tap, and starts investigating **while the shop still works**. This is the "early warning".

### D. Watch mode on a crash

Turn on **Watch mode**, then run `uv run sherlog demo redis-down`. Sherlog notices within seconds and investigates on its own. The result appears in **Incidents** marked "Watch mode".

---

## 9. Using Sherlog on your own application

1. Start your own application with Docker, the way you normally do.
2. Start Sherlog with `uv run sherlog serve`.
3. In the **Environment** box at the top left, choose your application's name.
4. Type what is wrong and press **Run diagnosis**.

Good ways to describe a problem:

- "The login page shows an error"
- "The website is very slow since this morning"
- "One service keeps restarting"
- "It cannot connect to the database"

You do not need technical words. Describe what you see.

---

## 10. Words you will see, in plain language

| Word | Plain meaning |
|---|---|
| **Container** | A small box that runs one part of an application |
| **Service** | One part of an application with one job (payments, orders) |
| **Logs** | The diary a program writes about what it is doing |
| **Root cause** | The place where the problem really started |
| **Hypothesis** | A guess that still needs checking |
| **Supported / refuted** | The guess was right / the guess was wrong |
| **Evidence** | The proof behind the answer |
| **Guardrails** | Rules that reject answers without proof |
| **Approve** | Your permission. Sherlog changes nothing without it |
| **Verified** | Sherlog checked again and the problem is gone |
| **Problem not found** | Nothing Sherlog checked shows the problem you described |
| **Already recovered** | There was a problem, but it stopped before Sherlog looked |
| **Watch mode** | Sherlog keeps watch by itself |
| **Early warning** | Sherlog warns before something breaks |
| **Incident** | One problem that was investigated |
| **Postmortem** | A written summary of what went wrong and how it was fixed |
| **Agent** | An AI worker that decides its own next step |
| **Environment** | The application Sherlog is looking at |

---

## 11. Is it safe?

- **Sherlog only looks.** Its tools can read, not change.
- **One exception, with permission:** it can restart a stopped part, and only after you press Approve.
- **Code changes are proposals.** A code fix is shown to you first and saved separately. Your files are not touched.
- **Passwords are hidden.** Before anything is sent to the AI, passwords and secret keys are replaced with `***`.
- **It stays on your computer.** The Sherlog page can only be opened from your own machine.

One thing to know: the logs of your application are sent to the AI company (Google, for Gemini) so the AI can read them. Passwords are hidden first, but do not use it on confidential systems without checking your company's rules.

---

## 12. Tips and small problems

| What you see | What to do |
|---|---|
| The page does not open | Sherlog is not running. Type `uv run sherlog serve` |
| "No containers" | Docker Desktop is not running, or the shop is not started. Type `uv run sherlog demo reset` |
| An error mentioning "429" or "quota" | The free AI allowance for today is used up. Wait until tomorrow, or switch to **Single agent** at the top right, which uses about a third as much |
| The shop is still broken after a demo | Type `uv run sherlog demo reset` |
| You want to stop everything | Press `Ctrl + C` in the Terminal, then `uv run sherlog demo down` |

**Good to know**

- The free AI allowance is limited each day. A team investigation uses about 11 requests.
- Sherlog is not always right. In its exams it found the right part in every real problem it was given, and got 10 or 11 out of 12 pretend problems fully right. Always read the evidence.
- If you ask about a problem that does not exist, Sherlog should answer "Problem not found". An early version did not: it once blamed an unrelated part for an error that was not happening. That was fixed and then tested with 11 trick questions. The single agent passed all 11, and so did the agent team. Each was run once, so still check an answer before acting on it.

---

## 13. Sherlog in one paragraph

Sherlog is an AI detective for broken software. You describe the problem in plain words, or it notices the problem itself. A small team of AI agents checks several explanations at the same time, finds where the trouble really started, shows the proof, and proposes the fix. It never changes anything without your permission, and after a fix it checks that the problem is really gone.
