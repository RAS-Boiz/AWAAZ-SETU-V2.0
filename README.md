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
Callers hear a spoken welcome and a tone, then after each recognised utterance
"press 1 to register, press 2 to cancel", then "registered" or "cancelled".
The prompts are English (Indian voice) placeholders. Test a real Exotel or Vobiz
audio stream before relying on its format or silence threshold.

### Optional Sarvam conversation AI

Add `SARVAM_API_KEY` to the ignored root `.env` file (copy `.env.example` first)
and rebuild/restart Compose
to enable Saaras v4 for browser speech turns, Sarvam-105B Conversations for
schema-constrained turn suggestions, and Bulbul v4 Flash for spoken browser
replies. Without a key, speech uses local faster-whisper, dialogue uses guided
prompts, and playback uses browser speech. Saaras REST transcription runs once
per utterance (not streaming partials) and is not yet connected to the Exotel
stream. LLM output only suggests wording; the application retains the explicit
confirmation gate before creating a ticket.

### Shared or deployed browser access

The dashboard's Core API and speech-service URLs are public browser endpoints
and are baked into the dashboard image during its build. For a shared or
deployed environment, set `NEXT_PUBLIC_API_URL` and
`NEXT_PUBLIC_SPEECH_AI_URL` to the HTTPS URLs reachable by users before building
the dashboard. Set `SPEECH_CORS_ORIGINS` to a JSON array containing the exact
dashboard origin, for example `["https://awaaz.example.in"]`. Put
`SARVAM_API_KEY` in the speech service's server-side secret/environment settings;
never add it to a `NEXT_PUBLIC_*` variable or frontend code. Rebuild the
dashboard whenever its public service URLs change.

### Temporary shared Sarvam service for developers

The root `render.yaml` defines an `awaazsetu` Render Blueprint. From Render,
create a Blueprint linked to `feature/AWAAZ-SETU-V2.0-layer-4` after the file is
pushed. Enter `SARVAM_API_KEY` in Render when prompted. Render generates a
separate `SPEECH_TEAM_TOKEN`. Share that token with teammates privately along
with the deployed HTTPS URL from Render. Open `/healthz` on that URL to check
that `sarvam_configured` is true.

Each teammate runs the following from their updated clone in PowerShell.
Replace the example URL if Render assigns a different hostname.

```powershell
$env:SHARED_SPEECH_URL = "https://awaazsetu.onrender.com/"
$env:SPEECH_TEAM_TOKEN = Read-Host "Shared speech team token" -MaskInput
$env:NEXT_PUBLIC_SPEECH_AI_URL = "/api/shared-speech"
$env:DASHBOARD_BIND_HOST_PORT = "127.0.0.1:3000"
docker compose up -d --build
Remove-Item Env:SPEECH_TEAM_TOKEN
```

Use PowerShell 7 for `Read-Host -MaskInput`. Open
`http://localhost:3000/citizen` and test with a sample complaint. The local
dashboard forwards speech requests to Render using the team token. Each
developer's Core API and tickets run locally. Enter the token again before
recreating the dashboard container. The Free Render service can take about
a minute to wake up after inactivity.

### Try approximate Bengaluru locations

Start the full Compose stack so the outbox relay and Temporal worker are running.
File a new complaint at `http://localhost:3000/citizen` and say a supported area
such as “Indiranagar, Bengaluru”, “Koramangala”, or “HSR Layout” for the place.
The citizen confirmation and the officer dashboard's Map view show the area's
approximate point after the worker processes the ticket. Attached device
coordinates take precedence. Unmatched places remain in the ticket table.
Set `GEOCODER_PROVIDER=disabled` in the root
`.env` to turn off the offline Bengaluru lookup.

### Bengaluru ward identification

Apply the Core API migrations before importing boundaries. Use a GeoJSON
conversion of the verified [final GBA ward map](https://data.opencity.in/dataset/gba-wards-delimitation-2025)
with properties `Corporation`, `ward_id`, `ward_name`, and `ward_name_kn`.
Run this from the repo root against the intended PostgreSQL database:

```bash
uv run python -m core_api.ward_import path/to/wards.geojson \
  --version gba-369-2025-12 --source-url https://data.opencity.in/dataset/gba-wards-delimitation-2025
```

The importer requires 369 distinct corporation and ward-number pairs with
English and Kannada names. It stores the version and source and replaces the
boundary set in one transaction. Only install a file checked against the
applicable final notifications. The migration starts with an empty ward table.

For a pilot, add `--pilot-ward East:47` to import only Bellanduru from that
GeoJSON. Repeat the option to select more wards. A pilot import updates only
the selected wards and preserves existing wards. Use the same boundary version
as any installed wards. Points outside the loaded polygons stay in verification.

Without a verified point match, the Core API can suggest wards from the
reported place. The bundled names come from the 369-ward OpenCity layer
distributed by [Bharatlas](https://bharatlas.com/api/v1/layers/wards_bengaluru_gba).
Matching checks English and Kannada ward names and the known Bengaluru
speech aliases. It can show multiple candidates and leaves unmatched names
for review. Suggestions use only name metadata, so they work before any
polygons are imported. They do not change a ticket's ward verification status
or route it to an authority.

In the citizen flow, attach device GPS or select and attach a map pin before
confirming. The ticket shows its ward and corporation if a single polygon
covers the location and its uncertainty is clear of the boundary. Spoken-only
locations, GPS points without accuracy, and ambiguous points show **Ward
verification needed**. The officer dashboard displays boundaries, identifies
the ward on each ticket, and can filter tickets by jurisdiction. The ward
lookup identifies geography only. Registration stays within Awaaz Setu.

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

The spoken prompts in `services/voice_agent/src/voice_agent/assets/` (`welcome`, `confirm`,
`filed`, `cancelled`; `greeting.raw` is the tone) are 8 kHz 16-bit mono PCM. Re-record them with
`powershell -File services/voice_agent/scripts/make_prompts.ps1` (Windows voice), or replace one
with a real recording:
`ffmpeg -i confirm.mp3 -ar 8000 -ac 1 -f s16le services/voice_agent/src/voice_agent/assets/confirm.raw`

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
