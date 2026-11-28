FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

# Dependencies first, so code changes do not reinstall them
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY evals ./evals
RUN uv sync --frozen --no-dev

# Run as an unprivileged user that owns only the data volume
RUN useradd --system --uid 10001 --home-dir /app sherlog && mkdir /data && chown sherlog /data
USER sherlog

ENV SHERLOG_DATA_DIR=/data PATH="/app/.venv/bin:$PATH"
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s     CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
# Listening on every interface needs SHERLOG_API_TOKEN: docker run -e SHERLOG_API_TOKEN=... -p 8000:8000
CMD ["sherlog", "serve", "--host", "0.0.0.0", "--port", "8000"]
