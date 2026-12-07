# Deployment example

The sample Nginx configuration serves the Vite build at `/outside-of-the-sandbox/` and forwards its `api/` subpath to FastAPI. The sample systemd unit runs one uvicorn worker on loopback. Adapt the service user, install paths, environment file, and HTTPS configuration to your host.

Build the frontend with `npm ci` and `npm run build -- --base=/outside-of-the-sandbox/` from `frontend/`. Use the same base path in Nginx. Place the backend credentials in the unit's environment file and limit access to that file. See [backend setup](../backend/README.md) for database configuration and ingestion.

The proxy sends the client address to uvicorn, which trusts proxy headers from loopback. Keep buffering off for the chat route so the browser receives chunks as they arrive. Restarting the backend clears in-memory chat sessions.
