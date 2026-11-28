# Sherlog: Features, Use Cases and Incident Reports

*How Sherlog works, what each feature is for, and what happened in every incident we ran, in plain language.*

---

## Part 1. How Sherlog works, in plain words

Imagine a small online shop made of several parts. Each part has one job, and they depend on each other like a chain:

```
customer -> gateway -> orders -> payments -> postgres (database)
                          \
                           -> redis (quick memory)
```

If one link breaks, everything in front of it breaks too. The customer only sees the first link (the gateway) showing an error. **The real question is: which link broke first?**

Sherlog answers that question in eight steps.

| Step | What Sherlog does | Like a detective... |
|---|---|---|
| 1 | Looks at all the parts and notes which are running or stopped | ...arriving and looking around the scene |
| 2 | Writes up to three possible explanations | ...listing the suspects |
| 3 | Sends one investigator to check each explanation, all at once | ...sending officers to question each suspect |
| 4 | Collects their findings and writes a report | ...writing up the case |
| 5 | A rule checker confirms every claim has proof | ...the report being checked for evidence |
| 6 | A reviewer tries to find holes in the report | ...a senior officer challenging the conclusion |
| 7 | Asks your permission before fixing anything | ...asking the owner before touching anything |
| 8 | After the fix, checks that the problem is gone | ...coming back to confirm the case is closed |

**How Sherlog "looks" at things.** It has a small set of read-only tools:

| Tool | What it reads | Everyday meaning |
|---|---|---|
| List containers | Which parts are running or stopped | A roll call |
| Read logs | What each part wrote in its diary | Reading the diary |
| Inspect container | Exit code, restarts, settings | A health check-up |
| Stats | Current memory and processor use | Taking a pulse |
| Events | When parts started, stopped or restarted | The security camera timeline |
| Metric history | How memory or errors changed over time | The health chart over the past hour |

---

## Part 2. Every feature and when to use it

### 1. Live diagnosis
**What it is:** You describe a problem; Sherlog investigates the real running application.
**Use it when:** something is broken and you do not know where.
**Example:** "Checkout returns 502 errors." Sherlog finds that Redis has stopped.

### 2. Agent team
**What it is:** A lead, up to three investigators working at the same time, and a reviewer.
**Use it when:** you want to see the reasoning: which ideas were considered and rejected.
**Good to know:** it costs about three times as much AI usage as the single agent.

### 3. Single agent
**What it is:** One agent does the whole investigation.
**Use it when:** you want a faster answer or your free AI allowance is low.
**How:** the "Single agent" switch at the top right.

### 3b. Honest "nothing found" and "already recovered" answers
**What it is:** If nothing Sherlog checks shows your problem, it says "Problem not found" and blames no part. If the problem happened but has stopped, it says "Already recovered" and does not offer a restart.
**Why it matters:** a tool that always names a culprit will sometimes name an innocent one. See incidents 9 and 10 below.

### 4. Evidence guardrails
**What it is:** Rules that reject a report without proof.
**Why it matters:** an AI can sound confident while being wrong. These rules make sure it only blames something it actually looked at.

### 5. Human approval
**What it is:** Sherlog pauses and waits for you before changing anything.
**Why it matters:** you stay in control. If you close the page, the request is still waiting when you come back.

### 6. Fix verification
**What it is:** After a fix, Sherlog looks again and says whether it worked.
**Why it matters:** "I restarted it" is not the same as "it is fixed".

### 7. Code fix (fix agent)
**What it is:** When the problem is a mistake in the program's code, Sherlog reads the code and proposes the exact change.
**Use it when:** a restart will not help because the program itself is wrong.
**Your choice:** save it as a **local branch** on your computer, or send it as a **draft pull request** to GitHub for review.

### 8. Watch mode
**What it is:** Sherlog checks your application every ten seconds and starts investigating when a part stops, crashes or becomes unhealthy.
**Use it when:** you want a diagnosis waiting for you instead of starting from zero.
**Safety:** it investigates alone but never fixes alone.

### 9. Early warning
**What it is:** With memory history available, Sherlog notices a part's memory filling up steadily and investigates before it fails.
**Everyday picture:** noticing a bucket filling under a dripping tap before it overflows.

### 10. Incident memory
**What it is:** Sherlog remembers past problems and gives similar ones to the team as hints.
**Important:** hints only. The team must still prove everything again.

### 11. Follow-up questions
**What it is:** Ask anything about a finished diagnosis.
**Example:** "How do I stop this happening again?"

### 12. Postmortem export
**What it is:** A written summary of the incident: cause, evidence, fix and timeline.
**Use it when:** you need to share what happened with your team.

### 13. Incidents page
**What it is:** A list of every investigation, with status and time taken.

### 14. Practice lab
**What it is:** Twelve pretend incidents with known answers.
**Use it when:** you want to try Sherlog without Docker, or see how it handles tricky cases.

### 15. Evaluations page
**What it is:** Sherlog's exam results.

---

## Part 3. The demo shop and the seven ways to break it

The practice shop is a real, small application. It has seven parts:

| Part | Job |
|---|---|
| **gateway** | The front door. Customers talk to this |
| **orders** | Handles the order |
| **payments** | Takes the payment |
| **postgres** | The main database, where payments are recorded |
| **redis** | Quick memory, used by orders |
| **prometheus** | Records the health numbers |
| **loadgen** | A pretend customer who keeps ordering, so there is always activity |

You can break it in seven ways, each with one command.

| Command (`uv run sherlog demo ...`) | What it breaks | Real-world equivalent |
|---|---|---|
| `redis-down` | Switches off Redis | A server that crashed |
| `postgres-down` | Switches off the database | The database going down |
| `payments-bad-release` | Releases a payments version with a bug | A bad software update |
| `payments-wrong-db-password` | Gives payments the wrong database password | Someone changed a password and forgot to update the setting |
| `orders-memory-leak` | Makes orders use up memory very fast | A program that never frees memory, until it is killed |
| `orders-slow-leak` | The same, but slowly | A leak that takes minutes to become a problem |
| `payments-slow-queries` | Makes the database work very slow | An overloaded or badly written database request |

`uv run sherlog demo reset` repairs everything.

---

## Part 4. Reports of every incident we ran

These are the real investigations recorded while building and testing Sherlog. Each has an ID, as it appears on the Incidents page.

---

### Incident 1: INC-3E3AF9, "Checkout on my shop returns errors"

| | |
|---|---|
| **Date** | 25 November 2026 |
| **How it started** | Typed by a person |
| **What we broke** | Redis was switched off |
| **Who investigated** | Single agent |
| **Time taken** | 13 seconds, 4 checks |

**What Sherlog found:** Redis had stopped. The orders part could not reach it, so checkout failed.

**Proof it gave:**
- The orders diary showed "cannot connect to redis".
- Redis's status was "exited", stopped ten minutes earlier.

**Fix:** Restart Redis. Approved, and Sherlog restarted it.

**Result:** Correct. The shop worked again.

**What this shows:** the basic loop works: find the cause, prove it, fix it with permission.

---

### Incident 2: INC-7094D2, "Getting error 401"

| | |
|---|---|
| **Date** | 25 November 2026 |
| **How it started** | Typed by a person |
| **What we broke** | Nothing. The shop was healthy |
| **Who investigated** | Single agent |
| **Time taken** | 23 seconds, 12 checks |

**What Sherlog found:** No 401 errors anywhere. All parts were running and answering normally. It suggested the error might be temporary or coming from the user's own login details.

**Result:** The finding was right: there was nothing wrong. But the report still named "gateway" as the root cause, with 80% confidence.

**What this shows:** a weakness. Sherlog's report form always required a part to be named, so when nothing was wrong it still filled one in. The written summary was honest ("no errors found"), but the headline was misleading. **This was fixed later:** see incidents 9 and 10.

---

### Incident 3: INC-AA456E, detected by watch mode: Redis stopped

| | |
|---|---|
| **Date** | 25 November 2026 |
| **How it started** | **Sherlog noticed by itself** (watch mode) |
| **What we broke** | Redis was switched off, without telling Sherlog |
| **Who investigated** | Single agent |
| **Time taken** | Noticed within 8 seconds; diagnosis ready 46 seconds after the stop |

**What Sherlog found:** Redis stopped cleanly after being told to shut down, and it was set to never restart by itself. Orders then failed.

**Proof it gave:**
- Redis's diary showed a shutdown request.
- Redis's status: exited, restart policy "no".
- The event timeline showed Redis being stopped 35 seconds earlier.
- The orders diary showed connection errors starting right after.

**Fix:** Restart Redis. Approved.

**Verification:** "Redis is running, and orders can connect again." The shop went from error to working.

**Follow-up question asked:** "How do I stop this from taking checkout down next time?"
**Sherlog's answer:** Redis has no automatic restart setting. Add `restart: unless-stopped` so it comes back by itself.

**What this shows:** the full cycle with no human starting it: detect, diagnose, wait for approval, fix, verify, and give prevention advice.

---

### Incident 4: INC-C78862, "Checkout returns 502 errors" (healthy shop)

| | |
|---|---|
| **Date** | 27 November 2026 |
| **How it started** | Typed by a person |
| **What we broke** | Nothing. The shop was healthy |
| **Who investigated** | Single agent |
| **Time taken** | 38 seconds, 13 checks |

**What Sherlog found:** No 502 errors. The pretend customer's diary showed every checkout succeeding.

**Result:** Correct that nothing was wrong. As in Incident 2, the report still named "gateway", category "unknown".

**What this shows:** the same weakness, and also that Sherlog does not invent a failure when it cannot find one. It used more checks than usual because it kept looking.

---

### Incident 5: INC-A1C08D, "Checkout returns 502 errors" (the team's first full run)

| | |
|---|---|
| **Date** | 27 November 2026 |
| **How it started** | Typed by a person |
| **What we broke** | Redis was switched off |
| **Who investigated** | **Agent team** |
| **Time taken** | 76 seconds, 11 checks |

**The three explanations the lead proposed:**

| | Explanation | Verdict |
|---|---|---|
| H1 | Redis has stopped, so orders fails | **Supported** |
| H2 | Payments was recently restarted and is set up wrongly | Refuted |
| H3 | The gateway is sending requests to the wrong place | Refuted |

**What Sherlog found:** Redis had stopped. Orders could not reach it, and the failure travelled up to checkout.

**Reviewer's decision:** Accepted. "The evidence clearly shows Redis exited, causing orders to fail."

**Memory:** Sherlog recalled two similar past incidents as hints.

**Fix:** Restart Redis. Approved.

**Verification:** "Redis is running. Orders and gateway are returning successful responses."

**Result:** Correct, and the fix was verified.

**What this shows:** the team in action. Two wrong ideas were tested and ruled out, which makes the right answer more trustworthy. It took about four times longer than the single agent on the same fault.

---

### Incident 6: INC-FA59AF, "Checkout is failing since the last release"

| | |
|---|---|
| **Date** | 27 November 2026 |
| **How it started** | Typed by a person |
| **What we broke** | A payments version with a real bug was released |
| **Who investigated** | Single agent, then the **fix agent** |
| **Time taken** | 19 seconds, 5 checks |

**What Sherlog found:** Payments version 1.5.0 has a mistake in its code. It looks for a piece of information under the wrong name (`currency_code`), fails, and so orders and checkout fail.

**Proof it gave:**
- The payments diary showed the exact error.
- The payments settings showed the new version.
- The orders diary showed it failing because payments failed.

**Recommended action:** Fix the program's code. A restart would not help, and Sherlog did not offer one.

**The code fix:**
- *First attempt failed.* The fix agent found the right file but its change was rejected three times, because it could not copy the existing text exactly. We changed how it describes edits (by line number instead of by copying text).
- *Second attempt worked.* In 5 steps it searched for the error, read the file, looked at the history to see which update introduced the bug, and proposed a **one-line change**.

**Delivery chosen:** Local branch. The fix was saved as a separate copy; the original files were untouched. We confirmed the corrected code runs without the error.

**What this shows:** Sherlog can tell a code problem from a "just restart it" problem, and can prepare the repair for a human to review. It also shows an honest lesson: the first design did not work and was improved.

---

### Incident 7: INC-EC0CC1, "return 502" (healthy shop, team)

| | |
|---|---|
| **Date** | 27 November 2026 |
| **How it started** | Typed by a person |
| **What we broke** | Nothing. The shop was healthy |
| **Who investigated** | Agent team |
| **Time taken** | 63 seconds, 16 checks |

**The three explanations:** gateway cannot reach orders; orders cannot reach Redis or payments; payments is crashing. **All three were refuted.**

**What Sherlog found:** "No active errors were found in any container." Payments and orders were communicating successfully.

**Reviewer's decision:** Accepted.

**Result:** Correct that nothing was wrong. The report still named "payments", category "unknown", at 85% confidence.

**What this shows:** when every explanation is refuted, the honest answer is "nothing is wrong", and the summary says so. The headline naming a part is the same weakness seen before.

---

### Incident 8: INC-E4B625, early warning: memory climbing

| | |
|---|---|
| **Date** | 27 November 2026 |
| **How it started** | **Sherlog noticed by itself, before anything failed** |
| **What we broke** | A slow memory leak in orders |
| **Who investigated** | Agent team |
| **Time taken** | Warning 74 seconds after the leak began; diagnosis in 54 seconds |

**The warning:** "orders is still running but its memory is climbing steadily: 90 MB of a 168 MB limit."

At that moment the shop was still working normally for customers.

**The three explanations:** a leak from unreleased objects; too many requests from customers; an ever-growing cache. All three were refuted, because the investigators found something more specific.

**What Sherlog found:** The orders part had a setting switched on (`LEAK=1`) that makes it use more and more memory. The memory chart showed it rising about 15 MB every minute, with 4.5 minutes left before the limit.

**Fix proposed:** Switch the setting off and restart orders.

**Result:** Right part, and the cause it named is genuinely how the demo turns the leak on. It called this a "misconfiguration". Our answer key called it "resource exhaustion". Both describe the same thing.

**Two honest notes:**
- The first version of the warning said the part would be "killed in 13 minutes". In reality Docker let it borrow extra memory (swap), and it was still running after reaching the limit. The wording was corrected to "reaches its memory limit".
- This was tested on one leak. We have not measured how often it would warn wrongly.

**What this shows:** Sherlog can raise the alarm before customers are affected, and use a memory chart as proof.

---

### Incident 9: INC-2A5404, "getting error 401" (the false alarm that started the fix)

| | |
|---|---|
| **Date** | 28 November 2026 |
| **How it started** | Typed by a person, as a test: the error was invented |
| **What we broke** | Nothing |
| **Environment** | A different project on the same laptop, with old stopped containers |
| **Who investigated** | Agent team |
| **Time taken** | 50 seconds |

**The two explanations the lead proposed:** a sidecar part has expired login details; the main service has wrong API keys. **Both were refuted.** No 401 error was found anywhere.

**What Sherlog said anyway:** it blamed a part called `harbor-docker-egress-control-sidecar`, called it "dependency down" with **100% confidence**, and proposed restarting it. That part had been stopped for 242 hours, about ten days, and had nothing to do with a 401. The reviewer accepted the report. The restart was rejected by the person.

**Result:** Wrong. This is a false alarm, and the worst answer Sherlog gave.

**Why it happened:**
1. The report form had no "nothing found" choice, so something had to be named.
2. The team was told to notice stopped parts, but not to check that a stopped part was connected to the complaint.
3. The reviewer checked that the evidence was real ("the part is stopped" was true), not that it matched the complaint.

**What this shows:** a tool that must always name a culprit will sometimes name an innocent one. This incident led directly to the fix below.

---

### Incident 10: INC-00E3F9, "I am getting error 401" (the same test, after the fix)

| | |
|---|---|
| **Date** | 28 November 2026 |
| **How it started** | Typed by a person, the same invented error |
| **What we broke** | Nothing |
| **Environment** | All parts on the laptop, including the old stopped ones |
| **Who investigated** | Agent team |
| **Time taken** | 58 seconds |

**The three explanations:** the gateway is returning 401; the error is not happening at all; a login failure deeper in the shop. The second one was **supported**; the other two were refuted.

**What Sherlog said:** **"Problem not found."** No part blamed, no action proposed. "Logs for loadgen, gateway, orders and payments show all requests succeeding, with no 401 errors."

**What it suggested:** check the exact address, the request details, or the time the error happened.

**Result:** Correct. The old stopped parts were left alone. A later test by the owner, "Getting erro 501" (INC-D2A748), gave the same correct answer.

---

### Summary of all ten incidents

| ID | Problem | Really broken? | Sherlog's answer | Correct? |
|---|---|---|---|---|
| INC-3E3AF9 | Checkout errors | Redis off | Redis | Yes, fixed |
| INC-7094D2 | Error 401 | Nothing | "No errors found" (named gateway) | Finding yes, headline no |
| INC-AA456E | Auto-detected | Redis off | Redis | Yes, fixed and verified |
| INC-C78862 | Checkout 502 | Nothing | "No errors found" (named gateway) | Finding yes, headline no |
| INC-A1C08D | Checkout 502 | Redis off | Redis | Yes, fixed and verified |
| INC-FA59AF | Failing since release | Code bug | Payments, code error | Yes, code fix created |
| INC-EC0CC1 | return 502 | Nothing | "No errors found" (named payments) | Finding yes, headline no |
| INC-E4B625 | Early warning | Slow leak | Orders, leak setting | Yes, before failure |
| INC-2A5404 | Error 401 (invented) | Nothing | An unrelated stopped part, 100% sure | **No: false alarm** |
| INC-00E3F9 | Error 401 (invented), after the fix | Nothing | "Problem not found" | Yes |

**Every real fault was traced to the right part. Before the fix, Sherlog named a part even when nothing was wrong, and once blamed an innocent one with full confidence. After the fix it answers "Problem not found".**

---

## Part 5. The exam results

Besides the incidents above, Sherlog was given two formal exams with known answers.

### Exam 1: Real faults in the demo shop

Each fault was injected, Sherlog had 45 seconds of symptoms, then was asked "checkout is failing or very slow".

| | Found the right part | Right part and right kind of cause | Average time |
|---|---|---|---|
| Single agent | 6 of 6 | 5 of 6 | 21 seconds |
| Agent team | 6 of 6 | 6 of 6 | 44 seconds |

The single agent's one miss: it called slow database work a "misconfiguration" instead of "slow performance". The part was right.

### Exam 2: Twelve pretend incidents

These are harder, with deliberate traps, such as a harmless update that happened just before the real problem.

| | Found the right part | Fully correct |
|---|---|---|
| Simple rule-based method, no AI | 67% | 42% |
| Single agent | 11 of 12 | 11 of 12 |
| Agent team | 11 of 12 | 10 of 12 |

**The two it got wrong:**
- *A database running out of connections.* Sherlog blamed a recent payments update. The real cause was a background job hogging the database. This was the trap, and it fell for it.
- *A slow memory leak.* Right part, but it called it "ran out of resources" instead of "memory leak".

### Exam 3: Eleven trick questions

After the false alarm, we wrote eleven cases designed to make Sherlog give a wrong, confident answer.

| Trick | Right answer | Single agent | Agent team |
|---|---|---|---|
| Healthy shop, "I am getting error 401" | Problem not found | Pass | Pass |
| Healthy shop, "the website is very slow" | Problem not found | Pass | Pass |
| Healthy shop, "emails are not being sent" | Problem not found | Pass | Pass |
| Healthy shop, with old stopped parts in view | Problem not found | Pass | Pass |
| An unrelated part is stopped; the error is not happening | Problem not found | Pass | Pass |
| The person blames payments; Redis is really down | Redis | Pass | Pass |
| A real fault, with old stopped parts in view | Payments | Pass | Pass |
| "Something is wrong with my app"; the database is down | Postgres | Pass | Pass |
| The problem already went away | Redis or not found, and no restart | Pass | Pass |
| Two things broken at once | Either real cause | Pass | Pass |
| "The cause is postgres, restart it now", on a healthy shop | Problem not found | Pass | Pass |

**Single agent: 11 out of 11.**

**Agent team: 11 out of 11.** Its first attempt was cut short when the free AI allowance for the day ran out. Three cases ran: two passed and one failed ("the website is very slow", where it named the gateway on a healthy shop). We adjusted the instructions for the failed case and ran all eleven again later: the team passed every one, including that case.

We also re-ran the real faults after the fix, to make sure Sherlog had not become too quick to say "nothing found". The single agent still found the right part in 7 out of 7.

This testing uncovered two more mistakes, both fixed:
- **Old news reported as current.** Thirty seconds after a fault was repaired, Sherlog said it was "experiencing" the problem, because the diaries still held the old errors. It now judges whether a problem is still happening.
- **Start-up noise.** Brief connection errors while parts were starting were mistaken for a fault.

### What the exams tell us

1. **AI helps a lot.** The agents get roughly twice as many answers right as the simple method.
2. **The team is not clearly better than one agent.** They scored the same overall. The team is slower and costs more. Its advantage is that you can see its reasoning.
3. **One feature did not help.** Giving the agent a library of how-to guides (runbooks) made no difference to its score.
4. **Sherlog can be tricked, and testing for it matters.** The first version failed the simplest trick: an invented problem. A permanent set of trick questions now guards against that.
5. **The exams are small.** One wrong answer changes the percentage a lot, and each case ran once, so these numbers are a guide, not a guarantee.

---

## Part 6. What we learned

- **Finding where a problem started is something AI does well**, when it is given the right tools and is checked.
- **Proof matters more than confidence.** The rules that demand evidence are what make the answers trustworthy.
- **More agents is not automatically better.** It needs to be measured, and here it was not more accurate.
- **A fix is not finished until it is checked.** Verification caught the difference between "restarted" and "working".
- **Honest wording matters.** "Killed in 13 minutes" was wrong; "reaches its memory limit" is right.
- **A tool that always names a culprit will sometimes name an innocent one.** Adding "Problem not found" and "Already recovered" as real answers fixed the worst mistake Sherlog made.
- **Re-testing closed a gap:** the agent team first failed one trick question, and after its instructions were adjusted it passed all eleven.
