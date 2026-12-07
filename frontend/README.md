# Frontend

This React and TypeScript app renders the July 2026 incident case study, timeline, source explorer, and chat. Use Node.js 22.12 or later.

```sh
npm ci
npm run dev
```

Vite serves the app at `http://localhost:5173` and sends API requests to `http://localhost:8000` in development. Chat appears after the backend reports it is available. The case study and its sources can be read with only the frontend running.

Run `npm run lint`, `npm test`, and `npm run build` from this directory. Production assumes a same-origin API under `/api`. For a subpath, pass `--base=/outside-of-the-sandbox/` after `npm run build --`. The API path will follow the base path. Set `VITE_API_URL` at build time to use a separate API origin or prefix.
