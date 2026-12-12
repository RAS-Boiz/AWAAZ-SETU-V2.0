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
- **Sign-in where it matters.** Officers sign in with email and password. Citizens need no
  account, but verify their mobile number with an SMS code before a web complaint is filed.

> **Status: early prototype.** Every part of the system is connected end to end, but most
> modules are still simple: keyword categories, a fixed phone language, and no real SMS provider.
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
                │ "yes" + SMS code = confirm                   │
                └──────────────► POST /complaints ◄────────────┘   (Idempotency-Key)

 Core API, one transaction: ticket + complaint + outbox row + idempotency key
 outbox relay ──► Redis Streams ──► workflow-starter ──► Temporal TicketLifecycle (ticket-<id>)
                                                          └─ geocodes the spoken place
 Officer dashboard (/) polls GET /tickets every 3 s
```

| Path | What it is |
|---|---|
| `contracts/` | Pydantic models, the event envelope and Bengaluru place names, shared by every service |
| `services/core_api/` | FastAPI modular monolith (`auth`, `complaints`, `telephony`, `tickets`), Alembic migrations, outbox relay, officer admin CLI |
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
| http://localhost:3000 | Officer dashboard (create an account first: [Accounts and sign-in](#accounts-and-sign-in)) |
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
then whether anyone was hurt. It reads the complaint back. When you say yes or press
**Confirm and register**, it asks for your mobile number and the 6-digit code sent to it, then
files the complaint. You can attach your device location before filing.

Without a Sarvam key, the page uses local faster-whisper for transcription, fixed prompts for
the dialogue, and the browser's own voice for speech.

### By phone

Callers first choose a language: Kannada 1, Hindi 2, English 3, Tamil 4, Telugu 5. They can
also say it, and with no choice the call carries on in Hindi. The agent then asks for the
problem and the place, reads the complaint back, and files it on a "1" or a spoken yes.
Hindi and English speech is transcribed as spoken. Kannada, Tamil and Telugu speech is
transcribed straight to English (Sarvam Saaras `translate` mode), so the understanding step
and the landmark list work the same for every language. Every line the agent says is in
`voice_agent/lang.py`. "Is it fixed?" calls use the language the citizen reported in. Set
`LANGUAGE_MENU=false` to skip the menu and answer in Hindi.

The script decides what happens on a call; an AI model (Sarvam chat, through speech_ai
`/phone/reply`) words what the caller hears. The questions, the "sorry, I didn't catch that"
lines and the read-back respond to what the caller just said, in their language, much like
the web page. Keypad instructions, ticket numbers, the language menu and the emergency line
are always the fixed lines, and nothing is filed without a "1" or a clear yes. When the answer
to "where is it?" is neither a known place nor contains place words, the AI checks whether it
is a place at all (`/phone/is-place`); "my name is Ravi" or "I don't know" is asked again
instead of read back as the location. If the AI is slow (over 2.5 s), fails, rambles or
answers in the wrong language, the agent says the fixed line from `lang.py`. Set
`AI_REPLIES=false` to use only the fixed lines.

A call never goes round in circles. The problem, the place and the injury are each asked at
most twice: then the problem goes to the keypad menu, and a missing place or injury answer is
skipped (an officer places the complaint on the map). Three turns in a row that change
nothing, more than 8 turns, or the keypad menu missed twice hand the call to a person: what
the caller said is saved for an officer to review and a callback is logged ("our staff will
call you within 30 minutes").

Call recordings, which officers play on the ticket page, have both sides of the call: the
caller and the agent, mixed on the call's own clock. A prompt the caller interrupted is cut where
they started talking, as they heard it. Recordings made before this change have the caller only.

#### Missed calls

Citizens with no call balance can give a missed call: we reject it before it is answered, so
it costs them nothing, and call them back with the same complaint conversation. To set it up,
point a Vobiz number's application answer URL at `https://<api host>/telephony/vobiz/missed`
(POST). That endpoint always answers `<Hangup reason="busy"/>`, which Vobiz documents as
rejecting the call without billing it, and queues a callback. The notifier places it from
`VOBIZ_FROM_NUMBER` between 07:00 and 22:00 India time (a late-night missed call is returned at
07:00), tries twice, 5 minutes apart, and gives up after that. Ringing again while a callback is
queued adds nothing; a number that answered a callback in the last 10 minutes, or that gave 5
missed calls in a day, is not called again; do-not-contact citizens are never called. All of
this is set by `MISSED_CALL_*` in `.env`. Phone numbers are stored encrypted, like the citizens'
(`CITIZEN_DATA_KEY` is required).

One number can do both. With `MISSED_CALL_RING_S=8`, an incoming call on the main number
rings for 8 seconds before we pick up (a leading `<Wait>`, which Vobiz does not bill). A caller
who hangs up during the ringing gave a missed call and is called back; one who stays on talks
to the agent. The hangup callback (`/telephony/status`, the application's hangup URL) decides:
a cancelled or unanswered status, `BillDuration=0` or an empty `AnswerTime` counts as a missed
call; anything less clear does not. `0` (the default) turns this off.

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

The phone agent asks once more for a road, junction, building or bus stop when the first match
is only a broad neighbourhood. A known precise landmark replaces the area centre; if the caller
cannot narrow it down, the complaint keeps its approximate area point and remains unverified.
The geocoding worker copies a successful result to the ticket map unless a GPS fix, citizen map
pin or officer correction already exists. Spoken areas and geocoder results never assign an
official GBA ward; that requires a validated pin inside a verified ward boundary.

For a small, single-worker pilot, optional street-level search can use Nominatim by setting
`GEOCODER_PROVIDER=nominatim` and an identifying `GEOCODER_USER_AGENT` (include an operator
contact). It is rate-limited to one request per second per worker and caches results for a day.
The public OSM endpoint is not for bulk imports or multi-replica production use. Keep the
default `bengaluru` provider for offline approximate area matching, or configure a hosted or
self-hosted geocoder endpoint that permits your expected traffic. Geocoded points show an
estimated radius because the provider does not return a survey-grade accuracy measurement.

## Accounts and sign-in

**Officers** sign in at http://localhost:3000 with an email and password. There is no sign-up
page: create accounts from the command line.

```bash
docker compose exec core_api python -m core_api.manage create-officer \
  --email asha@example.in --name "Asha Rao"         # prompts for a password (10+ characters)
docker compose exec core_api python -m core_api.manage reset-password --email asha@example.in
docker compose exec core_api python -m core_api.manage deactivate --email asha@example.in
```

Signing in sets an httpOnly session cookie (12 hours). `GET /tickets` and the dashboard need it.
Five wrong passwords lock the account for 15 minutes. Resetting a password or deactivating an
account ends that officer's sessions.

**Roles and wards.** Each officer has one role:

| Role | Sees and does |
|---|---|
| `admin` | Everything, and the **Team** page (roles and wards) |
| `supervisor` | Every ward's tickets; assigns tickets to wards |
| `ward_officer` (default) | Only the tickets in their own wards |
| `callback_agent` | Only the callbacks queue |

Wards are the 369 GBA wards (2025, five corporations). Load them once, then give a ward
officer their wards with `--ward Corporation:number`:

```bash
curl -L -o gba_wards.geojson \
  https://data.bharatlas.com/admin/wards-bengaluru-gba/wards_bengaluru_gba.a181f1d8.geojson
docker compose cp gba_wards.geojson core_api:/tmp/gba_wards.geojson
docker compose exec core_api python -m core_api.ward_import /tmp/gba_wards.geojson \
  --version gba-2025 --source-url https://data.opencity.in/   # OpenCity data, CC0
docker compose exec core_api python -m core_api.manage create-officer \
  --email ravi@example.in --name "Ravi Kumar" --role ward_officer --ward East:47 --ward East:45
docker compose exec core_api python -m core_api.manage demo-team   # demo accounts, one password
```

A ticket gets its ward from the first report's GPS fix or map pin, from the landmark the caller
named (the ward its point falls in), from an officer's pin, or from a supervisor who assigns
one. Tickets without a ward are visible to supervisors and admins only.

| Officer sign-in | Signed in |
|---|---|
| <img src="docs/images/officer-sign-in.png" alt="Officer sign-in form with official email and password fields" width="420"> | <img src="docs/images/officer-signed-in.png" alt="Officer dashboard with a 'Signed in as Demo Officer' bar and sign-out link above the ticket summary" width="420"> |

**Citizens** don't need an account. When they confirm a web report, they verify their mobile
number with a 6-digit SMS code (10 minutes, 5 tries, one new code per 30 seconds and at most 5
an hour). The complaint is then filed under that verified number. The citizen can see only
their own ticket (`GET /citizen/tickets/{id}`). Phone calls are filed by the voice agent with a
server-to-server token, `CORE_API_SERVICE_TOKEN`. The caller's number comes from the call.

<p align="center">
  <img src="docs/images/citizen-verify.png" alt="Citizen page after confirming a Hindi complaint: a 'Verify your mobile number to file' panel with the masked number, a test-mode code, a 6-digit code field and a resend countdown" width="640">
</p>

There is no SMS provider yet (`MESSAGING_PROVIDER=fake`). The Core API logs each message with
the number masked. Locally, `AUTH_OTP_ECHO=true` also shows the code on screen in a "Test mode"
note. Turn it off anywhere real people use the service, because it lets anyone verify any number.

| Setting | Local default | Behind HTTPS |
|---|---|---|
| `CORE_API_SERVICE_TOKEN` | `local-dev-service-token` | a long random value (`openssl rand -hex 32`), same for Core API and voice agent |
| `SESSION_COOKIE_SECURE` | `false` | `true` |
| `AUTH_OTP_ECHO` | `true` | `false`, once a real SMS provider exists |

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
  Set `WHISPER_MODEL` in the server's `/opt/awaaz/.env` to change the speech model. That file
  also needs `CORE_API_SERVICE_TOKEN` and `SESSION_COOKIE_SECURE=true` (see `.env.example`).
  Create officers with `docker compose -f compose.staging.yml exec core_api python -m core_api.manage create-officer …`.
- **Single server.** [deploy/README.md](deploy/README.md) runs the same stack behind Caddy with
  automatic HTTPS.

Neither deployment has per-IP rate limiting or a real SMS provider yet, and phone-provider
webhooks are not signature-checked. Add them before opening the service to the public.

## Roadmap

| Week | Module | Starts from |
|---|---|---|
| 2 | M2 voice agent: Pipecat, Silero VAD, Sarvam STT/TTS on calls | `voice_agent/app.py` `media` branch |
| 3–4 | M4 understanding, M5 geo | new `core_api/modules/understanding`, `geo`; replaces the keyword category in `voice_agent/intake.py` |
| 5–6 | M6 grouping (PostGIS + pgvector, locks), M7 lifecycle signals and timers | `complaints/api.py`, `workflows/ticket_lifecycle.py` |
| 5 | M9 live dashboard (WebSocket fan-out) | `dashboard/app/page.tsx` polling |
| 7–8 | M1 missed calls, M3 WhatsApp, M8 notifications | `telephony/api.py`, new consumers and activities |
