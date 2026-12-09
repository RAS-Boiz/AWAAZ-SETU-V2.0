# Awaaz Setu

Voice-first civic grievance platform. This repository is the **week-1 walking skeleton**: every
part of the system is connected end to end, with almost no logic yet.

```
phone call ─► Exotel ─GET /telephony/stream-url─► Core API (creates call session)
Exotel ◄══ WebSocket audio ══► voice agent (plays greeting)
call ends ─► voice agent POST /complaints (Idempotency-Key) ─► Core API
Core API, ONE transaction: ticket + complaint + outbox row + idempotency key
outbox relay ─► Redis Streams ─► workflow-starter ─► Temporal TicketLifecycle (ticket-<id>)
dashboard polls GET /tickets every 3 s
```

## Layout

| Path | What |
|---|---|
| `contracts/` | Pydantic models + event envelope shared by every service (the glue) |
| `services/core_api/` | FastAPI modular monolith: `complaints`, `telephony`, `tickets`; Alembic migrations; outbox relay |
| `services/workers/` | Temporal worker + Redis Streams consumer (`workflow-starter`) |
| `services/voice_agent/` | Exotel WebSocket protocol by hand, silence-based utterance buffering, DTMF-confirmed intake state machine (Pipecat + Sarvam arrive in week 2); fake Exotel client |
| `services/speech_ai/` | Local speech-to-text service (faster-whisper) used by the voice agent |
| `dashboard/` | Next.js 15: ticket list (`/`) and a browser voice-intake demo (`/citizen`) |
| `infra/` | Postgres image (PostGIS + pgvector), staging Caddyfile, Terraform for the staging server |
| `docs/` | Architecture notes (e.g. Layer 4 provider ports) |

## Run it locally

Needs Docker and [uv](https://docs.astral.sh/uv/) (`pip install uv`). Node is only needed if you
work on the dashboard outside Docker.

```bash
uv sync --all-packages              # one virtualenv for all Python services
docker compose up -d --build        # whole stack (add DASHBOARD_PORT=3001 if 3000 is taken)
```

| URL | |
|---|---|
| http://localhost:8000/docs | Core API (OpenAPI) |
| http://localhost:3000 | Dashboard |
| http://localhost:8233 | Temporal UI |
| http://localhost:8200/docs | Local faster-whisper API |

The `speech_ai` service provides `POST /transcribe` for audio uploads (multipart
fields: `audio`, optional `language`). It uses faster-whisper `base` on CPU by
default. The model downloads on first use into the persistent `whisper_models`
Docker volume, so the first transcription needs internet access and takes
longer. For a different speed/accuracy tradeoff, set `WHISPER_MODEL` (for example
`tiny` or `small`) in your shell or in a `.env` file next to `docker-compose.yml`:
`WHISPER_MODEL=small docker compose up -d speech_ai`. Setting it in `.env.local` has
no effect, because Compose reads that file only into the containers. The Exotel voice agent
buffers incoming 8 kHz PCM until silence, sends utterances to this service, and
only files the transcript/category after a DTMF `1` confirmation (`2` cancels).
Phone calls are transcribed in one fixed language, `SPEECH_LANGUAGE` (default `hi`).
The category is a simple keyword match (`voice_agent/intake.py`).
The agent does not yet speak follow-up prompts; the greeting asset remains a
placeholder chime. Test a real Exotel audio stream before relying on its format
or silence threshold.

Make a fake call (no Exotel account needed):

```bash
URL=$(curl -s "localhost:8000/telephony/stream-url?CallSid=CA1" | python -c "import sys,json;print(json.load(sys.stdin)['url'])")
uv run python -m voice_agent.fake_exotel "$URL"
curl localhost:8000/tickets          # no ticket: fake call sends silence and no confirmation
```

The fake caller checks the Exotel WebSocket handshake and greeting only. Ticket
creation requires recognized speech followed by DTMF `1`; DTMF `2` cancels.
`make fake-call` connects to the voice agent directly with a made-up session ID, so it
skips `/telephony/stream-url` and creates no call session.

To try speech end to end without a phone, open http://localhost:3000/citizen in Chrome or
Edge. It uses the browser's own speech recognition (Hindi, English, Tamil, Bengali,
Marathi), asks follow-up questions, and posts the confirmed complaint to `POST /complaints`.
It does not use the voice agent or `speech_ai`.

## Tests and checks

```bash
docker compose up -d --wait postgres redis
uv run pytest -q                     # uses its own database (awaaz_test) and Redis DB 15
uv run ruff check . && uv run ruff format --check .
uv run mypy contracts/src services/core_api/src services/workers/src services/voice_agent/src
```

`make test` and `make lint` wrap the same commands. `services/speech_ai` has no tests yet
and is not type-checked by mypy.

## Connecting a real Exotel number

1. `ngrok http 8000` (Core API) and `ngrok http 8100` (voice agent).
2. Set `VOICE_WSS_BASE=wss://<voice-tunnel>/ws` in `.env.local`, then `docker compose up -d core_api`.
3. Exotel flow: **Voicebot applet** (dynamic URL `https://<api-tunnel>/telephony/stream-url`) →
   **Passthru applet** (`https://<api-tunnel>/telephony/status`).
4. Call the number. On the first real call, check the voice-agent logs for the `start` message keys
   and confirm the audio format (8 kHz, 16-bit mono PCM assumed).

The greeting in `services/voice_agent/src/voice_agent/assets/greeting.raw` is a placeholder chime.
Replace it with a recording:
`ffmpeg -i greeting.mp3 -ar 8000 -ac 1 -f s16le services/voice_agent/src/voice_agent/assets/greeting.raw`

## Staging

`infra/terraform/staging` creates one EC2 instance in ap-south-1 with DNS records;
`compose.staging.yml` + `infra/staging/Caddyfile` run the same stack behind HTTPS
(`speech_ai` is internal only, with no public route). Set `WHISPER_MODEL` in the server's
`/opt/awaaz/.env` to change the model; the first call after a deploy to a fresh volume
waits for the model download. CI (`.github/workflows/ci.yml`) deploys on merge to `main`
once the `STAGING_HOST` and `API_HOST` repository variables and the `STAGING_SSH_KEY`
secret are set.

## Where the next modules plug in

| Week | Module | Starts from |
|---|---|---|
| 2 | M2 voice agent: Pipecat, Silero VAD, Sarvam STT/TTS | `voice_agent/app.py` `media` branch |
| 3–4 | M4 understanding, M5 geo | new `core_api/modules/understanding`, `geo`; replaces the keyword `detect_category` in `voice_agent/intake.py` |
| 5–6 | M6 grouping (PostGIS + pgvector, locks), M7 lifecycle signals and timers | `complaints/api.py`, `workflows/ticket_lifecycle.py` |
| 5 | M9 live dashboard (WebSocket fan-out, map) | `dashboard/app/page.tsx` polling |
| 7–8 | M1 missed calls, M3 WhatsApp, M8 notifications | `telephony/api.py`, new consumers/activities |
