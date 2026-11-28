"""HTTP API and web UI: run investigations, stream their steps, approve fixes, browse history and evals."""

from __future__ import annotations

import asyncio
import hmac
import json
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel, Field

from . import postmortem
from . import repo as git
from .agent import InvestigationResult, diagnose, investigate, resume
from .agent.fixer import apply_edits, propose_fix
from .agent.followup import answer
from .config import Settings
from .live import chaos, metrics
from .live import docker_tools as docker
from .live.watcher import Finding, Watcher
from .llm import get_chat_model, tracing_callbacks
from .notify import notify
from .simulator import SCENARIOS, SCENARIOS_BY_ID, Scenario, generate
from .store import Store, memory_text
from .telemetry import get_service_map

watcher: Watcher | None = None  # watch mode, when switched on


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    if watcher:
        await watcher.stop()


TOKEN_COOKIE = "sherlog_token"
OPEN_PATHS = frozenset({"/", "/health", "/login"})  # the page itself, the liveness probe and the way in


def _same(given: str | None, expected: str) -> bool:
    return bool(given) and hmac.compare_digest(given.encode(), expected.encode())


def require_token(request: Request) -> None:
    """When SHERLOG_API_TOKEN is set, every route needs it: as a bearer token or as the cookie /login sets."""
    expected = Settings().api_token
    if not expected or request.url.path in OPEN_PATHS:
        return
    scheme, _, bearer = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and _same(bearer.strip(), expected):
        return
    if _same(request.cookies.get(TOKEN_COOKIE), expected):
        return
    raise HTTPException(401, "This server needs its access token", headers={"WWW-Authenticate": "Bearer"})


app = FastAPI(title="Sherlog", description="Incident investigation agent", lifespan=lifespan,
              dependencies=[Depends(require_token)])
STATIC = Path(__file__).parent / "static"
EVAL_RESULTS = Path("evals/results")


def get_model() -> BaseChatModel:
    try:
        return get_chat_model()
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


def get_store() -> Store:
    return Store(Settings().data_dir)


Mode = Literal["team", "single"]


class StartRequest(BaseModel):
    scenario_id: str
    seed: int = 0
    require_approval: bool = True
    mode: Mode | None = None  # defaults to SHERLOG_MODE


class Login(BaseModel):
    token: str = Field(min_length=1, max_length=500)


class Decision(BaseModel):
    decision: Literal["approve", "reject"]


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class FixDelivery(BaseModel):
    delivery: Literal["branch", "pull_request"]


class WatchRequest(BaseModel):
    enabled: bool
    project: str | None = None


def _scenario(scenario_id: str) -> Scenario:
    scenario = SCENARIOS_BY_ID.get(scenario_id)
    if not scenario:
        raise HTTPException(404, f"Unknown scenario '{scenario_id}'")
    return scenario


def _record(result: InvestigationResult, events: list[dict], **extra) -> dict:
    record = asdict(result)
    record["id"] = record.pop("thread_id")
    record["report"] = result.report.model_dump() if result.report else None
    record["events"] = events
    return record | extra


def _sse(work) -> StreamingResponse:
    """Run `work(on_event)` and stream its events, then its final record, as server-sent events."""
    queue: asyncio.Queue = asyncio.Queue()

    async def run() -> None:
        try:
            record = await work(queue.put_nowait)
            queue.put_nowait({"type": "result", **{k: v for k, v in record.items() if k != "events"}})
        except Exception as exc:
            detail = "; ".join(f"{type(e).__name__}: {e}" for e in _leaves(exc))
            queue.put_nowait({"type": "error", "detail": detail[:600]})
        queue.put_nowait(None)

    async def events():
        task = asyncio.create_task(run())
        try:
            while (event := await queue.get()) is not None:
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            task.cancel()

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


def _leaves(exc: BaseException) -> list[BaseException]:
    """The real errors inside nested ExceptionGroups (async task groups wrap them)."""
    inner = getattr(exc, "exceptions", None)
    return [leaf for e in inner for leaf in _leaves(e)] if inner else [exc]


async def _investigate(scenario: Scenario, seed: int, require_approval: bool, model: BaseChatModel,
                       store: Store, on_event=None, mode: Mode | None = None) -> dict:
    settings = Settings()
    mode = mode or settings.mode
    investigation_id = uuid.uuid4().hex
    db = generate(scenario, store.incident_db(investigation_id), seed)
    events: list[dict] = []

    def record_event(event: dict) -> None:
        events.append(event)
        if on_event:
            on_event(event)

    result = await investigate(db, model, max_tool_calls=settings.max_tool_calls,
                               require_approval=require_approval, callbacks=tracing_callbacks(),
                               thread_id=investigation_id, on_event=record_event,
                               use_runbooks=settings.use_runbooks, checkpoint_db=store.checkpoints,
                               team=mode == "team")
    if result.status != "awaiting_approval":
        db.unlink(missing_ok=True)
    record = _record(result, events, mode="practice", agent_mode=mode, scenario_id=scenario.id,
                     expected={"service": scenario.truth_service, "category": scenario.truth_category})
    store.save(record)
    return record


async def _diagnose(problem: str, project: str | None, require_approval: bool, model: BaseChatModel,
                    store: Store, on_event=None, trigger: str = "user", mode: Mode | None = None) -> dict:
    """Investigate the real Docker containers on this machine."""
    settings = Settings()
    mode = mode or settings.mode
    investigation_id = uuid.uuid4().hex
    events: list[dict] = []

    def record_event(event: dict) -> None:
        events.append(event)
        if on_event:
            on_event(event)

    past = store.similar(problem, project) if settings.use_memory else []
    if past:
        record_event({"type": "memory", "incidents": [
            {"id": r["id"], "problem": r["problem"], "service": r["report"]["root_cause_service"],
             "category": r["report"]["category"]} for r in past]})
    result = await diagnose(problem, model, project=project, max_tool_calls=settings.max_tool_calls,
                            require_approval=require_approval, callbacks=tracing_callbacks(),
                            thread_id=investigation_id, on_event=record_event, checkpoint_db=store.checkpoints,
                            memory=memory_text(past) or None, team=mode == "team")
    record = _record(result, events, mode="live", agent_mode=mode, scenario_id="live", problem=problem, project=project,
                     expected=None, trigger=trigger)
    store.save(record)
    return record


@app.get("/", include_in_schema=False)
def ui() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health() -> dict:
    """Liveness probe. Says nothing about the model or Docker; /status does that."""
    return {"status": "ok"}


@app.post("/login")
def login(body: Login, request: Request, response: Response) -> dict:
    """Exchange the access token for a cookie, so the browser UI and its event streams are let in."""
    expected = Settings().api_token
    if expected and not _same(body.token, expected):
        raise HTTPException(401, "Wrong access token")
    if expected:
        response.set_cookie(TOKEN_COOKIE, body.token, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", max_age=30 * 24 * 3600)
    return {"authenticated": True}


@app.get("/status")
def status() -> dict:
    """Whether a model is configured, so the UI can say so before a run fails."""
    settings = Settings()
    try:
        get_chat_model(settings)
    except RuntimeError as exc:
        return {"ready": False, "detail": str(exc)}
    return {"ready": True, "detail": f"{settings.provider} / {settings.model_name}", "mode": settings.mode,
            "metrics": bool(metrics.base_url())}


@app.get("/scenarios")
def list_scenarios() -> list[dict]:
    return [{"id": s.id, "title": s.title, "difficulty": s.difficulty, "alert": s.alert_text,
             "alert_service": s.alert_service} for s in SCENARIOS]


@app.get("/service-map")
def service_map() -> dict:
    return get_service_map()


@app.get("/evals")
def eval_results() -> list[dict]:
    """Saved eval runs (written by `sherlog eval`), newest first."""
    runs = [json.loads(path.read_text()) for path in EVAL_RESULTS.glob("*.json")]
    return sorted(runs, key=lambda run: run["run_at"], reverse=True)


@app.post("/investigations")
async def start(request: StartRequest, model: BaseChatModel = Depends(get_model),
                store: Store = Depends(get_store)) -> dict:
    return await _investigate(_scenario(request.scenario_id), request.seed, request.require_approval, model, store,
                              mode=request.mode)


@app.get("/investigations")
def history(store: Store = Depends(get_store)) -> list[dict]:
    """Past investigations, newest first, without their step-by-step events."""
    return [{key: value for key, value in record.items() if key not in ("events", "tool_calls")}
            for record in store.recent()]


@app.get("/investigations/stream")
async def stream(scenario_id: str, seed: int = 0, require_approval: bool = True, mode: Mode | None = None,
                 model: BaseChatModel = Depends(get_model), store: Store = Depends(get_store)) -> StreamingResponse:
    """Run a practice investigation and stream every step as server-sent events."""
    scenario = _scenario(scenario_id)
    return _sse(lambda on_event: _investigate(scenario, seed, require_approval, model, store, on_event, mode))


@app.get("/live/containers")
def live_containers(project: str | None = None) -> dict:
    """The real containers the agent can inspect, and the Compose projects to choose from."""
    try:
        scope = project or Settings().docker_project
        return {"available": True, "projects": docker.list_projects(), **docker.list_containers(scope)}
    except docker.LiveError as exc:
        return {"available": False, "detail": str(exc), "projects": [], "containers": []}


@app.get("/live/metrics")
def live_metrics() -> dict:
    """Memory now, its limit, trend and recent history per service, from Prometheus. Drives the UI's memory column."""
    if not metrics.base_url():
        return {"available": False, "detail": "Set SHERLOG_PROMETHEUS_URL to see metric history.", "services": {}}
    try:
        services = metrics.overview()
    except metrics.MetricsError as exc:
        return {"available": False, "detail": str(exc), "services": {}}
    return {"available": True, "services": services, "warnings": metrics.memory_warnings(services)}


@app.get("/live/stream")
async def live_stream(problem: str = Query(max_length=2000), project: str | None = None, require_approval: bool = True,
                      mode: Mode | None = None, model: BaseChatModel = Depends(get_model), store: Store = Depends(get_store)) -> StreamingResponse:
    """Diagnose the user's real containers and stream every step as server-sent events."""
    if not problem.strip():
        raise HTTPException(422, "Describe the problem first")
    scope = project or Settings().docker_project
    return _sse(lambda on_event: _diagnose(problem.strip(), scope, require_approval, model, store,
                                           on_event, mode=mode))


@app.get("/investigations/{investigation_id}")
def get_investigation(investigation_id: str, store: Store = Depends(get_store)) -> dict:
    record = store.get(investigation_id)
    if record is None:
        raise HTTPException(404, "No such investigation")
    return record


@app.post("/investigations/{investigation_id}/decision")
async def decide(investigation_id: str, body: Decision, model: BaseChatModel = Depends(get_model),
                 store: Store = Depends(get_store)) -> dict:
    record = store.get(investigation_id)
    if record is None or record["status"] != "awaiting_approval":
        raise HTTPException(404, "No investigation is awaiting approval under this id")
    settings = Settings()
    live = record.get("mode") == "live"
    db = None if live else store.incident_db(investigation_id)
    result = await resume(db, model, investigation_id, body.decision, max_tool_calls=settings.max_tool_calls,
                          callbacks=tracing_callbacks(), use_runbooks=settings.use_runbooks,
                          checkpoint_db=store.checkpoints, project=record.get("project"),
                          on_event=record["events"].append, verify_delay=settings.verify_delay)
    if db:
        db.unlink(missing_ok=True)
    record["tool_calls"] = result.tool_calls
    record.update(status=result.status, remediation=result.remediation, decision=body.decision,
                  verification=result.verification, input_tokens=result.input_tokens,
                  output_tokens=result.output_tokens)
    store.save(record)
    return record


@app.post("/investigations/{investigation_id}/ask")
async def ask(investigation_id: str, body: Question, model: BaseChatModel = Depends(get_model),
              store: Store = Depends(get_store)) -> dict:
    """Ask a follow-up question. It is answered from the investigation's own transcript."""
    record = get_investigation(investigation_id, store)
    if not record.get("report"):
        raise HTTPException(409, "This investigation has no report to ask about")
    try:
        reply = await answer(record, body.question.strip(), model)
    except Exception as exc:
        raise HTTPException(502, "; ".join(f"{type(e).__name__}: {e}" for e in _leaves(exc))[:400]) from exc
    item = {"question": body.question.strip(), "answer": reply}
    record.setdefault("followups", []).append(item)
    store.save(record)
    return item


@app.get("/investigations/{investigation_id}/postmortem")
def get_postmortem(investigation_id: str, store: Store = Depends(get_store)) -> PlainTextResponse:
    """The investigation as a Markdown postmortem document."""
    record = get_investigation(investigation_id, store)
    return PlainTextResponse(postmortem.render(record), media_type="text/markdown", headers={
        "Content-Disposition": f'attachment; filename="postmortem-{investigation_id[:8]}.md"'})


@app.get("/watch")
def watch_status() -> dict:
    return watcher.status() if watcher else {"enabled": False, "detections": [], "investigating": False}


@app.post("/watch")
async def set_watch(body: WatchRequest, model: BaseChatModel = Depends(get_model),
                    store: Store = Depends(get_store)) -> dict:
    """Switch watch mode on or off. While on, Sherlog investigates failing containers on its own.

    A fix still waits for a human: automatic investigations stop at the approval step.
    """
    global watcher
    if watcher:
        await watcher.stop()
        watcher = None
    if body.enabled:
        settings = Settings()
        scope = body.project or settings.docker_project

        async def investigate_findings(problem: str, _findings: list[Finding]) -> dict:
            record = await _diagnose(problem, scope, True, model, store, trigger="watch")
            report = record["report"]
            verdict = (f"No problem found. {report['summary']}" if report and report["category"] == "not_reproduced"
                       else f"Root cause: {report['root_cause_service']} ({report['category']}). {report['summary']}"
                       if report else "The agent could not produce a grounded diagnosis.")
            await notify(f"Sherlog: {problem}\n{verdict}")
            return record

        def trends() -> list[Finding]:
            return [Finding(w["service"], "memory_trend", metrics.describe_warning(w))
                    for w in metrics.memory_warnings(metrics.overview())]

        watcher = Watcher(investigate_findings, project=scope, trends=trends if metrics.base_url() else None,
                          interval=settings.watch_interval,
                          settle=settings.watch_settle, cooldown=settings.watch_cooldown,
                          max_per_hour=settings.watch_max_per_hour)
        watcher.start()
    return watch_status()


# ---------- proposed code fixes ----------
@app.get("/fix/options")
def fix_options(repo: str | None = None, project: str | None = None) -> dict:
    """Which repository a fix would be proposed against, and how it can be delivered."""
    settings = Settings()
    path = repo or (str(settings.repo) if settings.repo else None)
    try:
        if not path and project == chaos.PROJECT:
            path = str(chaos.demo_repo(settings.data_dir))  # the demo shop comes with its own repository
        if not path:
            return {"repo": None, "valid": False, "detail": "Enter the path of the application's git repository."}
        root = git.open_repo(path)
    except (git.RepoError, RuntimeError, OSError) as exc:
        return {"repo": path, "valid": False, "detail": str(exc)}
    return {"repo": str(root), "valid": True, "detail": "", "github": git.github(root)}


@app.get("/investigations/{investigation_id}/fix/stream")
async def fix_stream(investigation_id: str, repo: str, model: BaseChatModel = Depends(get_model),
                     store: Store = Depends(get_store)) -> StreamingResponse:
    """Run the fix agent on a diagnosed incident and stream its steps. It writes nothing to the repository."""
    record = get_investigation(investigation_id, store)
    if (not record.get("report") or record.get("mode") != "live"
            or record["report"]["category"] == "not_reproduced"):
        raise HTTPException(409, "A code fix needs a diagnosis of a live system with a root cause")

    async def work(on_event) -> dict:
        def record_event(event: dict) -> None:
            record["events"].append(event)
            on_event(event)

        record["fix"] = await propose_fix(record, repo, model, max_tool_calls=Settings().fix_max_tool_calls,
                                          on_event=record_event)
        store.save(record)
        return record

    return _sse(work)


@app.post("/investigations/{investigation_id}/fix/deliver")
async def deliver_fix(investigation_id: str, body: FixDelivery, store: Store = Depends(get_store)) -> dict:
    """Write an approved fix to a new branch, and optionally open a draft pull request for it."""
    record = get_investigation(investigation_id, store)
    fix = record.get("fix") or {}
    if fix.get("status") != "proposed":
        raise HTTPException(409, "There is no proposed fix waiting for a decision")
    report, incident = record["report"], f"INC-{investigation_id[:6].upper()}"
    branch = f"sherlog/fix-{investigation_id[:6]}"
    body_text = (f"{fix['explanation']}\n\nRoot cause ({incident}): {report['root_cause_service']}, "
                 f"{report['category']}. {report['summary']}\n\nHow to check: {fix['test_plan']}\n\n"
                 "Proposed by Sherlog after an automated investigation. Review before merging.")

    def deliver() -> dict:
        root = git.open_repo(fix["repo"])
        if body.delivery == "pull_request" and not (hub := git.github(root))["available"]:
            raise git.RepoError(hub["detail"])
        contents, problems = apply_edits(root, fix["edits"])
        if problems or git.head(root) != fix["base"]:  # line edits are only valid against the commit they were made for
            raise git.RepoError("The repository changed since the fix was proposed. Propose the fix again.")
        done = git.commit_on_branch(root, branch, f"{fix['title']}\n\n{body_text}", contents) | {"delivery": "branch"}
        if body.delivery == "pull_request":
            try:
                done |= {"delivery": "pull_request",
                         "pr_url": git.open_draft_pull_request(root, branch, fix["title"], body_text)}
            except git.RepoError as exc:  # the branch exists locally; say why the pull request does not
                done["pr_error"] = str(exc)
        return done

    try:
        result = await asyncio.to_thread(deliver)
    except git.RepoError as exc:
        raise HTTPException(409, str(exc)) from exc
    fix.update(status="delivered", **result)
    record["events"].append({"type": "fix_delivered", **result})
    store.save(record)
    return record
