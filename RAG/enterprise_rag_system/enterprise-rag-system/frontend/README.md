# Enterprise RAG — Test UI (React)

A minimal React + Vite page for manually testing the FastAPI backend:
health status, ask a question (or click a sample question), see the
answer with its **computed/cache** badge, response time, and sources.

## Run

Backend first (from the project root, with your `.env` / environment
configured as in [../HOW_IT_WORKS.md](../HOW_IT_WORKS.md)):

```powershell
uvicorn src.main:app --port 8000
```

Then the UI:

```powershell
cd frontend
npm install        # first time only
npm run dev        # http://localhost:5173
```

Open <http://localhost:5173> in a browser. CORS is enabled in the
backend for `localhost:5173` (dev UI origin only).

## Configuration

| Variable | Default | Meaning |
|----------|---------|---------|
| `VITE_API_BASE_URL` | `http://localhost:8000` | Backend base URL, e.g. `VITE_API_BASE_URL=http://localhost:8000 npm run dev` (PowerShell: `$env:VITE_API_BASE_URL="http://localhost:8000"; npm run dev`) |

Other scripts: `npm run build` (production bundle in `dist/`),
`npm run preview` (serve the bundle on http://localhost:4173).
