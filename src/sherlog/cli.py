from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from .config import Settings
from .simulator import SCENARIOS, SCENARIOS_BY_ID, generate

app = typer.Typer(help="Sherlog: an agent that investigates production incidents.", no_args_is_help=True)
console = Console()
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


def _model(settings: Settings):
    from .llm import get_chat_model
    try:
        return get_chat_model(settings)
    except RuntimeError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc


TEAM_OPTION = typer.Option(None, "--team/--single", help="Lead, parallel investigators and a reviewer, "
                           "or one agent. Default: SHERLOG_MODE")


def _team(settings: Settings, team: bool | None) -> bool:
    return settings.mode == "team" if team is None else team


def _print_result(result) -> None:
    for i, call in enumerate(result.tool_calls, 1):
        args = ", ".join(f"{k}={v}" for k, v in call["args"].items() if v is not None)
        console.print(f"  [dim]{i:>2}. {call.get('agent', 'lead'):<4} {call['name']}({args})[/dim]")
    if result.team:
        marks = {"supported": "[green]supported[/green]", "refuted": "[red]refuted[/red]"}
        for f in result.team["findings"]:
            console.print(f"  {f['id']} {marks.get(f['verdict'], f['verdict'])}: {escape(f['statement'])}")
        if review := result.team["review"]:
            console.print(f"  Reviewer: {review['verdict']}. {escape(review['reasoning'])}")
    if not result.report:
        console.print("[red]No report: the agent did not produce a grounded conclusion.[/red]")
        return
    r = result.report
    body = (f"[bold]{r.root_cause_service}[/bold]  ({r.category}, confidence {r.confidence:.0%})\n\n"
            f"{escape(r.summary)}\n\n[bold]Evidence[/bold]\n"
            + "\n".join(f"- {escape(f'[{e.source_tool}]')} {escape(e.finding)}" for e in r.evidence)
            + ("\n\n[bold]Ruled out[/bold]\n" + "\n".join(f"- {escape(x)}" for x in r.ruled_out)
               if r.ruled_out else "")
            + f"\n\n[bold]Recommended action:[/bold] {r.recommended_action}"
            + ("\n\n[bold]How to fix[/bold]\n" + "\n".join(f"{i}. {escape(step)}" for i, step in
                                                          enumerate(r.fix_steps, 1))
               if getattr(r, "fix_steps", None) else ""))
    console.print(Panel(body, title="Root cause report"))
    console.print(f"[dim]{len(result.tool_calls)} tool calls, {result.input_tokens + result.output_tokens} tokens, "
                  f"{result.duration_s}s, {result.rejections} guardrail rejections[/dim]")


@app.command()
def scenarios() -> None:
    """List the incident scenarios."""
    table = Table("id", "difficulty", "what the on-call engineer sees")
    for s in SCENARIOS:
        table.add_row(s.id, s.difficulty, s.alert_text)
    console.print(table)


@app.command()
def investigate(scenario_id: str, seed: int = 0,
                approve: bool = typer.Option(False, help="Ask for approval, then run the remediation"),
                team: bool = TEAM_OPTION) -> None:
    """Investigate one scenario and print the report."""
    from .agent import investigate as run
    from .agent import resume
    from .llm import tracing_callbacks

    if scenario_id not in SCENARIOS_BY_ID:
        raise typer.BadParameter(f"Unknown scenario. Choose from: {', '.join(SCENARIOS_BY_ID)}")
    settings = Settings()
    model = _model(settings)
    scenario = SCENARIOS_BY_ID[scenario_id]

    async def main() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = generate(scenario, Path(tmp) / "incident.db", seed)
            console.print(f"[bold]ALERT[/bold] {scenario.alert_text}\n")
            result = await run(db, model, max_tool_calls=settings.max_tool_calls,
                               require_approval=approve, callbacks=tracing_callbacks(),
                               use_runbooks=settings.use_runbooks, team=_team(settings, team))
            _print_result(result)
            if result.status == "awaiting_approval":
                ok = typer.confirm(f"Run '{result.report.recommended_action}' on {result.report.root_cause_service}?")
                result = await resume(db, model, result.thread_id, "approve" if ok else "reject",
                                      max_tool_calls=settings.max_tool_calls,
                                      use_runbooks=settings.use_runbooks)
                console.print(f"Remediation: {result.remediation or 'not executed'}")
            truth = f"{scenario.truth_service} ({scenario.truth_category})"
            console.print(f"\n[dim]Ground truth: {truth}[/dim]")

    try:
        asyncio.run(main())
    except Exception as exc:  # show provider errors (quota, overload) without a stack trace
        console.print(f"[red]Investigation failed:[/red] {escape(f'{type(exc).__name__}: {exc}'[:600])}")
        raise typer.Exit(1) from exc


@app.command()
def diagnose(problem: str = typer.Argument(..., help="What is wrong, in your own words"),
             project: str = typer.Option(None, help="Only look at this Docker Compose project"),
             approve: bool = typer.Option(False, help="Offer to restart a container when that is the fix"),
             team: bool = TEAM_OPTION) -> None:
    """Investigate your real, running Docker containers and explain what is wrong."""
    from .agent import diagnose as run
    from .agent import resume
    from .llm import tracing_callbacks

    settings = Settings()
    model = _model(settings)
    scope = project or settings.docker_project

    async def main() -> None:
        console.print(f"[bold]PROBLEM[/bold] {escape(problem)}\n")
        result = await run(problem, model, project=scope, max_tool_calls=settings.max_tool_calls,
                           require_approval=approve, callbacks=tracing_callbacks(), team=_team(settings, team))
        _print_result(result)
        if result.status == "awaiting_approval":
            ok = typer.confirm(f"Restart the '{result.report.root_cause_service}' container now?")
            result = await resume(None, model, result.thread_id, "approve" if ok else "reject",
                                  max_tool_calls=settings.max_tool_calls, project=scope)
            console.print(f"Remediation: {result.remediation or 'not executed'}")

    try:
        asyncio.run(main())
    except Exception as exc:
        console.print(f"[red]Diagnosis failed:[/red] {escape(f'{type(exc).__name__}: {exc}'[:600])}")
        raise typer.Exit(1) from exc


@app.command()
def watch(project: str = typer.Option(None, help="Only watch this Docker Compose project")) -> None:
    """Watch your containers and diagnose a failure the moment it happens. Stop with Ctrl+C."""
    from .agent import diagnose as run
    from .live.watcher import Watcher
    from .llm import tracing_callbacks
    from .notify import notify

    settings = Settings()
    model = _model(settings)
    scope = project or settings.docker_project

    async def investigate(problem: str, _findings: list) -> None:
        console.print(f"\n[bold red]DETECTED[/bold red] {escape(problem)}")
        result = await run(problem, model, project=scope, max_tool_calls=settings.max_tool_calls,
                           callbacks=tracing_callbacks(), team=settings.mode == "team")
        _print_result(result)
        if result.report:
            await notify(f"Sherlog: {problem}\nRoot cause: {result.report.root_cause_service} "
                         f"({result.report.category}). {result.report.summary}")

    async def main() -> None:
        def trends() -> list:
            from .live import metrics
            from .live.watcher import Finding
            return [Finding(w["service"], "memory_trend", metrics.describe_warning(w))
                    for w in metrics.memory_warnings(metrics.overview())]

        watcher = Watcher(investigate, project=scope, trends=trends if settings.prometheus_url else None,
                          interval=settings.watch_interval,
                          settle=settings.watch_settle, cooldown=settings.watch_cooldown,
                          max_per_hour=settings.watch_max_per_hour)
        console.print(f"Watching {scope or 'all containers'} every {settings.watch_interval:g} s. Ctrl+C to stop.")
        await watcher.run_forever()

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        console.print("Stopped watching.")


@app.command()
def eval(investigator: str = typer.Option("agent", help="agent or baseline"),
         seeds: int = typer.Option(1, help="Runs per scenario, each with different noise"),
         runbooks: bool = typer.Option(True, help="Give the agent the runbook search tool"),
         team: bool = typer.Option(False, "--team/--single", help="Score the team instead of one agent")) -> None:
    """Score the agent (or the non-LLM baseline) on every scenario."""
    from .evals import run_evals, save, summarise

    settings = Settings()
    model, label, callbacks = None, "baseline", []
    if investigator == "agent":
        from .llm import tracing_callbacks
        model, callbacks = _model(settings), tracing_callbacks()
        label = (f"agent-{settings.provider}-{settings.model_name}" + ("" if runbooks else "-no-runbooks")
                 + ("-team" if team else ""))
    elif investigator != "baseline":
        raise typer.BadParameter("investigator must be 'agent' or 'baseline'")

    table = Table("scenario", "level", "expected", "got", "service", "service+category", "tools", "tokens", "secs")

    def on_row(r) -> None:
        mark = lambda ok: "[green]yes[/green]" if ok else "[red]no[/red]"
        got = r.error or f"{r.got_service} / {r.got_category}"
        table.add_row(r.scenario, r.difficulty, f"{r.expected_service} / {r.expected_category}", got,
                      mark(r.service_correct), mark(r.category_correct), str(r.tool_calls), str(r.tokens),
                      str(r.duration_s))
        console.print(f"[dim]done {r.scenario} (seed {r.seed})[/dim]")

    rows = asyncio.run(run_evals(investigator, model, seeds=seeds, max_tool_calls=settings.max_tool_calls,
                                 callbacks=callbacks, use_runbooks=runbooks, on_row=on_row, team=team))
    console.print(table)
    console.print(summarise(rows))
    console.print(f"Saved to {save(rows, label)}")


@app.command()
def demo(command: str = typer.Argument("list", help="reset, down, list, or the name of a fault to inject")) -> None:
    """Run the demo shop (real containers) and break it on purpose."""
    from .live import chaos

    try:
        if command == "list":
            console.print("Faults: " + ", ".join(chaos.FAULTS) + "\nAlso: reset (start or repair the shop), down, repo (source repository for fixes)")
        elif command == "reset":
            chaos.reset()
            console.print("The demo shop is healthy at http://localhost:8080/checkout")
        elif command == "down":
            chaos.down()
        elif command == "repo":
            console.print(f"Git repository of the shop's source: {chaos.demo_repo(Settings().data_dir).resolve()}")
        elif command in chaos.FAULTS:
            chaos.inject(command)
            console.print(f"Injected [bold]{command}[/bold]. Now ask Sherlog what is wrong.")
        else:
            raise typer.BadParameter("Unknown command. Run: sherlog demo list")
    except RuntimeError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(1) from exc


@app.command("live-eval")
def live_eval(settle: int = typer.Option(45, help="Seconds to wait after injecting each fault"),
              team: bool = typer.Option(False, "--team/--single", help="Score the team instead of one agent")) -> None:
    """Inject each real fault into the demo shop and score the agent's diagnosis."""
    from .evals import save, summarise
    from .evals.live import run_live_evals
    from .llm import tracing_callbacks

    settings = Settings()
    model = _model(settings)
    table = Table("fault", "expected", "got", "service", "service+category", "tools", "tokens", "secs")

    def on_row(r) -> None:
        mark = lambda ok: "[green]yes[/green]" if ok else "[red]no[/red]"
        table.add_row(r.scenario, f"{r.expected_service} / {r.expected_category}",
                      escape(r.error or f"{r.got_service} / {r.got_category}"), mark(r.service_correct),
                      mark(r.category_correct), str(r.tool_calls), str(r.tokens), str(r.duration_s))
        console.print(f"[dim]done {r.scenario}[/dim]")

    rows = asyncio.run(run_live_evals(model, settle_seconds=settle, max_tool_calls=settings.max_tool_calls,
                                      callbacks=tracing_callbacks(), on_row=on_row, team=team))
    console.print(table)
    console.print(summarise(rows))
    console.print(f"Saved to {save(rows, f'live-{settings.provider}-{settings.model_name}' + ('-team' if team else ''))}")


@app.command("robustness-eval")
def robustness_eval(settle: int = typer.Option(40, help="Seconds to wait after setting up each case"),
                    team: bool = typer.Option(False, "--team/--single", help="Score the team instead of one agent"),
                    only: str = typer.Option(None, help="Run only the case with this id")) -> None:
    """Trick cases: healthy systems, misleading reports and problems that are already over."""
    from .evals import save, summarise
    from .evals.robustness import CASES, run_robustness
    from .llm import tracing_callbacks

    settings = Settings()
    model = _model(settings)
    cases = tuple(c for c in CASES if not only or c.id == only)
    table = Table("case", "acceptable cause", "got", "proposed action", "pass", "tools", "secs")

    def on_row(r) -> None:
        mark = "[green]pass[/green]" if r.category_correct else "[red]FAIL[/red]"
        table.add_row(r.scenario, r.expected_service, escape(r.error or str(r.got_service)), str(r.got_category), mark,
                      str(r.tool_calls), str(r.duration_s))
        console.print(f"[dim]done {r.scenario}: {'pass' if r.category_correct else 'FAIL'}[/dim]")

    rows = asyncio.run(run_robustness(model, settle_seconds=settle, max_tool_calls=settings.max_tool_calls,
                                      callbacks=tracing_callbacks(), cases=cases, on_row=on_row, team=team))
    console.print(table)
    console.print(summarise(rows))
    if not only:
        console.print(f"Saved to {save(rows, f'robustness-{settings.provider}-{settings.model_name}' + ('-team' if team else ''))}")


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Start the HTTP API."""
    import uvicorn

    if host not in LOOPBACK and not Settings().api_token:
        # the API can restart containers and write to git repositories: never offer that to a network unguarded
        console.print(f"[red]Refusing to listen on {host} without an access token.[/red] "
                      "Set SHERLOG_API_TOKEN to a long random value, or use --host 127.0.0.1.")
        raise typer.Exit(1)
    uvicorn.run("sherlog.api:app", host=host, port=port)
