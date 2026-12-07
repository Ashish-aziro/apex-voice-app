# Voice Assistant (APEX Voice API)

A small web app that adds voice to an ApexFlow using the APEX Voice API (`https://apex.aziro.io/voice`).

- `server.py`: a Python backend that uses only the standard library. It creates voice sessions, so the tenant key and flow key never reach the browser. It also receives webhooks.
- `docs/`: the page. It mounts the APEX widget (`embed.js`) and shows what the user said and each reply. GitHub Pages publishes this folder as is.

Live site: https://ashish-aziro.github.io/apex-voice-app/

## Two modes

- **With the backend** (`python server.py`, http://localhost:8790): the server creates sessions and the keys never reach the page.
- **GitHub Pages** (no server): the page calls the voice API itself. The first time, paste your voice API key into the key box. It is saved only in that browser's localStorage, never in the repo. Only origins on the tenant's allow list can call from a browser (now `https://ashish-aziro.github.io`). Settings that are safe to make public live in `docs/config.js`.

## Run

```powershell
python C:\apex-voice-app\server.py
```

Then open http://localhost:8790 and click **Start talking**.

All settings live in `.env` (copy from `.env.example`). `.env` is gitignored.

## Routes

| Route | What it does |
|---|---|
| `POST /api/session` | Creates a voice session. Body: `{session_id?, speed?}`. Returns `widget_url`, `session_token`, … |
| `POST /api/hangup` | Ends a session: `{session_token}` |
| `POST /webhook` | Receives APEX events. Checks `X-Apex-Signature` with `APEX_WEBHOOK_SECRET` and rejects timestamps older than 5 minutes. Writes events to `webhook-events.jsonl`. |
| `GET /api/webhook-events` | The last 200 webhook events |

## Webhooks

APEX needs a public https URL to deliver webhooks to:

1. Expose the server, for example with `ngrok http 8790`.
2. Set `PUBLIC_BASE_URL=https://<your-domain>` in `.env`. Every new session then gets `callback_url = PUBLIC_BASE_URL/webhook`.
3. Set `APEX_WEBHOOK_SECRET` to the webhook secret the APEX team sends with your key. Without it, every webhook is rejected with 401.

The page does not need webhooks: it gets live events straight from the widget.

## Tests

```powershell
python -m unittest discover -s C:\apex-voice-app\tests -v
```

## The flow must accept plain text

The voice service sends what the user said to the flow as a plain `question` string, with the session id as `sessionId`. The flow has to answer that with readable text.
