# WeatherGPT: full-stack prototype

Conversational weather forecasts, alerts and climate info.

| Layer    | Tech                                                           |
|----------|----------------------------------------------------------------|
| Frontend | HTML + CSS + vanilla JS (`frontend/`)                          |
| Backend  | Python 3.8+ standard library REST API (`backend/server.py`)    |
| Database | SQLite: users, sessions, messages, locations, alerts, cache    |
| Data     | Open-Meteo (forecast, geocoding, 10-year historical archive)   |
| AI       | Optional: Claude phrases answers from tool data only           |

## Run
    python backend/server.py        # then open http://localhost:8000
No pip installs are needed. Optional: `export ANTHROPIC_API_KEY=...` for LLM-written replies.
Env vars: `PORT`, `MONITOR_SECONDS` (alert check interval, default 1800), `WEATHERGPT_DB`.

## API
POST /api/register, /api/login | POST /api/chat | GET /api/history
GET/POST /api/locations, DELETE /api/locations/<id> | GET /api/alerts

## How it works
1. Chat message -> `weather.parse` (intent, city, day) -> tools (geocode, forecast, climate) -> reply.
2. Forecasts are cached in SQLite for 15 min, climate data for 30 days.
3. A background thread checks every saved city and stores new derived alerts (heat, heavy rain, wind, UV, frost, thunderstorm).
4. Alerts are threshold-based and labelled as such; always defer to IMD / national agencies for official warnings.
