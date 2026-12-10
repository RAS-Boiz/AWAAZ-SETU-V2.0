<p align="center">
  <img src="docs/images/teaser.jpg" alt="Awaaz Setu: a citizen speaks a complaint about a burst water pipe in Hindi into their phone's microphone, and the complaint appears as a ticket on the officer dashboard map" width="100%">
</p>

# Awaaz Setu · आवाज़ सेतु

**Report civic problems by voice, in your own language.**

Awaaz Setu is a voice-first grievance service. A citizen calls a phone number or opens a web
page and describes a problem such as a pothole, a water supply failure, uncollected garbage,
a broken streetlight or a blocked drain. The agent asks what happened, where it is and whether
anyone was hurt. It reads the complaint back, and files a ticket only after the citizen
confirms. Officers see every ticket as it arrives, in a table and on a map.

- **Eight languages on the web:** हिन्दी, English, తెలుగు, தமிழ், বাংলা, मराठी, ಕನ್ನಡ, മലയാളം. The page can detect
  the language from the citizen's first answer.
- **Phone calls** through Exotel or Vobiz, with a keypad confirmation (press 1 to register,
  2 to cancel).
- **Nothing is filed without confirmation.** An LLM can suggest wording, but the code keeps
  the yes/no check before a ticket is created.
- **Map locations** from the citizen's device, or approximate points for spoken Bengaluru areas.

> **Status: early prototype.** Every part of the system is connected end to end, but most
> modules are still simple: keyword categories, a fixed phone language, and no officer login.
> See [Roadmap](#roadmap).

## Screenshots

| Citizen: report by voice | Citizen: on a phone |
|---|---|
| <img src="docs/images/citizen-report.png" alt="Citizen page after filing a Hindi complaint: completed steps, conversation, ticket number AS-1010 and its location on a map" width="560"> | <img src="docs/images/citizen-mobile.png" alt="Citizen page on a phone, listening for the location of the problem" width="260"> |

| Officer: ticket table | Officer: map view |
|---|---|
| <img src="docs/images/officer-tickets.png" alt="Officer dashboard with summary tiles and a table of grievance tickets" width="420"> | <img src="docs/images/officer-map.jpg" alt="Officer dashboard map of Bengaluru with tickets coloured by category" width="420"> |

<sub>The screenshots use sample complaints on a local stack.</sub>

## How it works

```
 Citizen ── phone call ──► Exotel / Vobiz ──► Core API: GET /telephony/stream-url (Exotel)
                                     │                 or /telephony/vobiz/answer (Vobiz)
                                     └── WebSocket audio ──► voice agent ──► speech_ai (/transcribe)
                                                               │ keypad 1 = confirm
 Citizen ── web page /citizen ──► speech_ai (/transcribe, /dialogue, /speak)
                │ spoken "yes" = confirm                       │
                └──────────────► POST /complaints ◄────────────┘   (Idempotency-Key)

 Core API, one transaction: ticket + complaint + outbox row + idempotency key
 outbox relay ──► Redis Streams ──► workflow-starter ──► Temporal TicketLifecycle (ticket-<id>)
                                                          └─ geocodes the spoken place
 Officer dashboard (/) polls GET /tickets every 3 s
```

| Path | What it is |
|---|---|
| `contracts/` | Pydantic models, the event envelope and Bengaluru place names, shared by every service |
| `services/core_api/` | FastAPI modular monolith (`complaints`, `telephony`, `tickets`), Alembic migrations, outbox relay |
| `services/workers/` | Temporal worker and Redis Streams consumer (`workflow-starter`); ticket lifecycle and geocoding |
| `services/voice_agent/` | Exotel and Vobiz WebSocket protocols, silence-based utterance buffering, keypad-confirmed intake, spoken prompts, fake callers |
| `services/speech_ai/` | Speech API: transcription (Sarvam Saaras or local faster-whisper), dialogue suggestions and speech output (Sarvam) |
| `dashboard/` | Next.js 15: officer dashboard (`/`), citizen voice reporting (`/citizen`), server-side speech proxy (`/api/shared-speech`) |
| `infra/` | Postgres image (PostGIS + pgvector), staging Caddyfile, Terraform for the staging server |
| `deploy/` | Single-server production overlay behind Caddy ([deploy/README.md](deploy/README.md)) |
| `docs/` | Architecture notes, e.g. [Layer 4 provider ports](docs/architecture/layer-4-provider-ports.md) |

## Quick start

You need Docker and [uv](https://docs.astral.sh/uv/). Node 22 and pnpm are only needed to work
on the dashboard outside Docker.

```bash
uv sync --all-packages           # one virtualenv for all Python services
docker compose up -d --build     # whole stack; add DASHBOARD_PORT=3001 if 3000 is taken
```

| URL | What |
|---|---|
| http://localhost:3000/citizen | Report a problem by voice (use Chrome or Edge, and allow the microphone) |
| http://localhost:3000 | Officer dashboard |
| http://localhost:8000/docs | Core API (OpenAPI) |
| http://localhost:8200/docs | Speech API |
| http://localhost:8233 | Temporal UI |

The first transcription downloads the faster-whisper model (`base` by default) into the
`whisper_models` Docker volume, so it needs internet access and takes longer.

### Settings files

- **`.env.local`** (committed, safe local values) is loaded *into the containers*.
- **`.env`** (ignored; copy `.env.example`) is read *by Compose* for `${…}` substitution and build
  arguments. Put secrets such as `SARVAM_API_KEY` here, never in `.env.local`.

For example, `WHISPER_MODEL=small` in `.env` changes the speech model. The same line in
`.env.local` has no effect.

## Reporting a problem

### On the web

Open `/citizen`, choose a language or leave it on automatic detection, and press
**Start speaking**. The page records one short turn at a time, stopping when you pause, and
sends each turn to `speech_ai` for transcription. It asks for the problem, then the place,
then whether anyone was hurt. It reads the complaint back and files it when you say yes or
press **Confirm and register**. You can attach your device location before filing.

Without a Sarvam key, the page uses local faster-whisper for transcription, fixed prompts for
the dialogue, and the browser's own voice for speech.

### By phone

Callers hear a spoken welcome and a tone. After each recognised utterance they hear
"press 1 to register, press 2 to cancel", then "registered" or "cancelled". Calls are
transcribed in one fixed language, `SPEECH_LANGUAGE` in `.env.local` (default `hi`). The
category is a keyword match in `voice_agent/intake.py`.

Try the protocol without a telephony account:

```bash
# Exotel: create a call session, then stream a fake call to the voice agent
URL=$(curl -s "localhost:8000/telephony/stream-url?CallSid=CA1" | python -c "import sys,json;print(json.load(sys.stdin)['url'])")
uv run python -m voice_agent.fake_exotel "$URL"

# Vobiz
uv run python -m voice_agent.fake_vobiz "ws://localhost:8100/ws?session=s1&provider=vobiz"
```

The fake callers send silence and no keypad press, so they check the handshake and greeting
only and create no ticket. `make fake-call` connects to the voice agent directly with a made-up
session ID, skipping `/telephony/stream-url`.

### Locations on the map

A device location attached on the web page is used as is. Otherwise the Temporal worker matches
the spoken place against a small offline list of Bengaluru areas, such as Indiranagar,
Koramangala, HSR Layout, Whitefield or Silk Board, and stores an approximate point. A
landmark followed by its area also works, for example "bus stop near Koramangala". Unmatched
places stay in the ticket table without a map point. Set `GEOCODER_PROVIDER=disabled` in `.env`
to turn this off.

## Configuration

### Sarvam (optional)

Add `SARVAM_API_KEY` to `.env` and restart Compose. The web page then uses Saaras v4 for
transcription, Sarvam-105B Conversations to suggest the agent's wording, and Bulbul v4 Flash for
the agent's voice. Saaras runs once per utterance, not as streaming partials, and is not yet
connected to phone calls.

### Shared speech service for teammates

To use the team's Sarvam-backed speech service instead of running your own, point your local
dashboard at it. The dashboard's server-side proxy (`/api/shared-speech`) adds the team token,
so the token never reaches the browser.

```bash
export SHARED_SPEECH_URL=https://speech-staging.awaazsetu.in/
read -rs -p "Shared speech team token: " SPEECH_TEAM_TOKEN && export SPEECH_TEAM_TOKEN
export NEXT_PUBLIC_SPEECH_AI_URL=/api/shared-speech
export DASHBOARD_BIND_HOST_PORT=127.0.0.1:3000
docker compose up -d --build dashboard
unset SPEECH_TEAM_TOKEN
```

In PowerShell 7, set the same variables with `$env:NAME = "…"` and read the token with
`Read-Host -MaskInput`. Get the token privately from a teammate. Enter it again whenever you
recreate the dashboard container. Check the service at `/healthz`, where `sarvam_configured`
should be `true`.

`render.yaml` defines an alternative free Render deployment of the same service. A cold Render
service takes about a minute to wake up.

### Dashboard build settings

`NEXT_PUBLIC_*` values are compiled into the dashboard when it is built, so rebuild it after
changing them.

| Variable | Purpose |
|---|---|
| `NEXT_PUBLIC_API_URL` | Core API URL as the browser reaches it |
| `NEXT_PUBLIC_SPEECH_AI_URL` | Speech API URL, or `/api/shared-speech` for the proxy |
| `NEXT_PUBLIC_HELPLINE_NUMBER` | Optional. Shows a tap-to-call "Call to report" number in the site header |
| `NEXT_PUBLIC_MAP_TILE_URL`, `NEXT_PUBLIC_MAP_TILE_ATTRIBUTION` | Optional. Replaces the default OpenStreetMap tiles |

For a shared environment, also set `SPEECH_CORS_ORIGINS` to a JSON array with the exact dashboard
origin, for example `["https://awaaz.example.in"]`. Keep `SARVAM_API_KEY` server-side only.

## Connecting a real phone number

1. Expose the Core API and the voice agent over HTTPS, for example `ngrok http 8000` and
   `ngrok http 8100`.
2. Set `VOICE_WSS_BASE=wss://<voice-tunnel>/ws` in `.env.local`, then `docker compose up -d core_api`.
3. Configure the provider:
   - **Exotel:** a Voicebot applet with dynamic URL `https://<api-tunnel>/telephony/stream-url`,
     then a Passthru applet with `https://<api-tunnel>/telephony/status`.
   - **Vobiz:** set the application's answer URL to `https://<api-tunnel>/telephony/vobiz/answer`
     and its hangup URL to `https://<api-tunnel>/telephony/status`.
4. Call the number. On the first real call, check the Core API and voice agent logs for the
   parameter names they record, and confirm the audio format (8 kHz, 16-bit mono PCM assumed)
   and the silence threshold.

The spoken prompts in `services/voice_agent/src/voice_agent/assets/` (`welcome`, `confirm`,
`filed`, `cancelled`, plus the `greeting` tone) are 8 kHz 16-bit mono PCM placeholders in English.
Re-record them with `powershell -File services/voice_agent/scripts/make_prompts.ps1`, or convert a
recording:
`ffmpeg -i confirm.mp3 -ar 8000 -ac 1 -f s16le services/voice_agent/src/voice_agent/assets/confirm.raw`

## Tests and checks

```bash
docker compose up -d --wait postgres redis
uv run pytest -q                     # uses its own database (awaaz_test) and Redis DB 15
uv run ruff check . && uv run ruff format --check .
uv run mypy contracts/src services/core_api/src services/workers/src services/voice_agent/src

cd dashboard && pnpm install && pnpm lint && pnpm typecheck && pnpm build
```

`make test` and `make lint` wrap the Python commands. CI
([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs both the Python and dashboard checks
on every pull request. `services/speech_ai` has no tests yet and is not type-checked.

## Deployment

- **Staging.** `infra/terraform/staging` creates one EC2 instance in ap-south-1 with DNS records
  for `api-staging`, `voice-staging`, `dash-staging` and `speech-staging`. `compose.staging.yml`
  and `infra/staging/Caddyfile` run the stack behind HTTPS. The speech service is reachable only
  with the team token. CI builds images to GHCR and deploys on every push to `main`, once the
  `STAGING_HOST` and `API_HOST` repository variables and the `STAGING_SSH_KEY` secret are set.
  Set `WHISPER_MODEL` in the server's `/opt/awaaz/.env` to change the speech model.
- **Single server.** [deploy/README.md](deploy/README.md) runs the same stack behind Caddy with
  automatic HTTPS.

Neither deployment has user authentication or rate limiting yet. Add them before opening the
service to the public.

## Roadmap

| Week | Module | Starts from |
|---|---|---|
| 2 | M2 voice agent: Pipecat, Silero VAD, Sarvam STT/TTS on calls | `voice_agent/app.py` `media` branch |
| 3–4 | M4 understanding, M5 geo | new `core_api/modules/understanding`, `geo`; replaces the keyword category in `voice_agent/intake.py` |
| 5–6 | M6 grouping (PostGIS + pgvector, locks), M7 lifecycle signals and timers | `complaints/api.py`, `workflows/ticket_lifecycle.py` |
| 5 | M9 live dashboard (WebSocket fan-out) | `dashboard/app/page.tsx` polling |
| 7–8 | M1 missed calls, M3 WhatsApp, M8 notifications | `telephony/api.py`, new consumers and activities |
