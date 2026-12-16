# Independent AG-UI frontend: assistant-ui

The Docker deployment has moved to the [unified Compose demo](../cli-agent-docker/README.md).
Start both the native UI and this frontend there with one `docker compose up --build`.
The shared Compose stack pins cli-agent `1.1.0rc7` from PyPI.

This directory remains the build context of the official assistant-ui
`with-ag-ui` example. The only custom application code is the same-origin
AG-UI HTTP/SSE proxy, with a server-side service token and fixed
Origin/Host checks. No cli-agent-specific React adapter is installed.

Run the proxy security tests with Node 22+:

```sh
node --experimental-strip-types --test ag-ui-route.test.mjs
```

The separate Open WebUI pipe and Google ADK/A2A examples are not part
of this Compose stack.
