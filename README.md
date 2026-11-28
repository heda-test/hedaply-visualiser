# Hedaply AI Visualiser

Interior render app for HEDA Plywoods. React (CRA) frontend + FastAPI backend, hosted on Vercel, MongoDB Atlas, Google Gemini (own API key). No Emergent dependencies.

## Layout
- `frontend/` — React app (built to `frontend/build`)
- `backend/server.py` — FastAPI app (all `/api/*` routes)
- `api/index.py` — Vercel entry that serves `backend/server.py`
- `vercel.json` — build + routing + 300s function limit

## Environment variables (Vercel → Project → Settings → Environment Variables)
| Name | Required | Value |
|---|---|---|
| `MONGO_URL` | yes | Atlas connection string (`mongodb+srv://...`) |
| `DB_NAME` | no | default `hedaply` |
| `GEMINI_API_KEY` | yes | Google AI Studio key (billing on) |
| `JWT_SECRET` | yes | any long random string (40+ chars) |
| `OWNER_EMAIL` | yes | owner login, created on first request |
| `OWNER_PASSWORD` | yes | owner password (first boot only; change later in the app) |
| `OWNER_NAME` | no | e.g. `Arnav` |
| `RENDER_CAP_PER_USER_24H` | no | default 20 (owner is exempt). Changeable in Admin. |
| `RENDER_CAP_GLOBAL_24H` | no | default 150. Changeable in Admin. |
| `RENDER_TTL_DAYS` | no | default 30 (pinned renders never expire) |
| `HERO_MODEL` | no | default `gemini-3-pro-image-preview` |
| `EDIT_MODEL` | no | default `gemini-3.1-flash-image` |
| `RENDER_IMAGE_SIZE` | no | `1K` (default) or `2K` |
| `TRANSCRIBE_MODEL` | no | Gemini model for voice notes (auto-picks if unset) |
| `USD_TO_INR` | no | default 84, used in the spend dashboard |

## How a render works
POST `/api/generate` renders inside the request (30–90s, Vercel allows 300s). The phone also polls `/api/generate/jobs/{idempotency_key}`, so a dropped connection still gets its result. The same key is never billed twice.

## Local dev
```
pip install -r requirements.txt
cd backend && uvicorn server:app --port 8001   # needs MONGO_URL etc. in backend/.env
cd frontend && REACT_APP_BACKEND_URL=http://localhost:8001 yarn start
```
