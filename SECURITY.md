# Security

## What Sherlog can do on your machine

- **Read** the logs, state, statistics and events of your Docker containers, and your git
  repository when you ask for a code fix.
- **Restart a container**, only after you approve that specific action.
- **Create a branch or a draft pull request** with a proposed fix, only after you choose to.

Log excerpts and container details are sent to the model provider you configure. Use
`SHERLOG_PROVIDER=ollama` to keep everything on your machine.

## Running it safely

- The server listens on `127.0.0.1` by default. It refuses to listen on any other address
  unless `SHERLOG_API_TOKEN` is set.
- With `SHERLOG_API_TOKEN` set, every API route needs the token, as an
  `Authorization: Bearer` header or through the browser sign-in. Use a long random value,
  for example `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
- The token is a single shared secret, not user accounts. Put the server behind HTTPS (a
  reverse proxy) before using it across a network you do not control.
- Never commit `.env`. It holds your model API key.

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's **Report a vulnerability** button on the
repository's Security tab, and include steps to reproduce. You will get a reply within a
week.
