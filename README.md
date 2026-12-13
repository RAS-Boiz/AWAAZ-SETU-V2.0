<p align="center">
  <img src="docs/images/teaser.jpg" alt="Awaaz Setu: a citizen describes a burst water pipe in Hindi on their phone, and officers see tickets on a map of Bengaluru's wards, such as AS-1003, garbage at KR Market with 11 reports, high priority, routed to Solid Waste Management" width="100%">
</p>

# Awaaz Setu · आवाज़ सेतु

**Report civic problems by voice, in your own language.**

Citizens call a number, give a free missed call, or open a web page, and describe a pothole,
a water failure, garbage, a broken streetlight or a blocked drain. The agent asks what happened,
where it is and whether anyone was hurt, reads the complaint back, and files a ticket once the
citizen says yes. Officers see every ticket in a table and on a map of Bengaluru's 369 wards.

**[Live demo](https://dash-staging.awaazsetu.in/)** · **[Video](docs/images/demo.mp4)** · **[Full guide](docs/guide.md)**

## Demo

<p align="center">
  <a href="docs/images/demo.mp4"><img src="docs/images/demo.gif" alt="Screen recording: a citizen reports a pothole in Hindi on the web page, verifies their mobile number and gets ticket AS-1017; an officer signs in, finds AS-1017 in the ticket table routed to Roads with a 7-day deadline, switches to the ward map, and opens the ticket page" width="100%"></a>
</p>

<sub>Recorded on the local stack with sample tickets, shown at 1.5× speed. Click it for the full-speed MP4.
A screen recording can't speak into the microphone, so the citizen's answers are scripted
transcripts; everything else, from filing to the dashboard, is the real app.</sub>

## What it does

- **Any phone, no data.** Calls in ಕನ್ನಡ, हिन्दी, English, தமிழ், తెలుగు (Exotel or Vobiz). A missed call
  costs nothing: it's rejected unanswered and we call back. The web page speaks 8 languages and
  detects which one from the first answer.
- **Finds the exact place.** Bengaluru landmarks, map search during the call (Ola Maps) and a
  yes/no check, the device's GPS or a map pin on the web, and the ward the point falls in.
- **Robust on bad lines.** Noise-aware turn-taking, interruptions, cleaned-up transcripts, and a
  fallback for every outside service: local Whisper for speech, fixed lines when the AI is slow,
  the keypad when speech fails, and a person calls back if the call still can't finish.
- **Routed, grouped, prioritised.** Each ticket gets a department and deadline. Reports of the same
  problem nearby join one ticket; injuries, emergencies and many reporters raise its priority.
- **Citizens confirm the fix.** A ticket is resolved with a photo, everyone who reported it gets an
  "is it fixed?" call, and a "no" reopens it.

## Screenshots

| Citizen: report by voice | Officer: map of tickets |
|---|---|
| <img src="docs/images/citizen-report.png" alt="Citizen page after filing a Hindi complaint: conversation, ticket number, suggested ward and location map" width="420"> | <img src="docs/images/officer-map.jpg" alt="Officer map of Bengaluru with ward boundaries and ticket pins coloured by priority and sized by reporters" width="420"> |
| **Officer: ticket table** | **Officer: one ticket** |
| <img src="docs/images/officer-tickets.png" alt="Officer ticket table with priority, department, ward, reporters, status and deadlines" width="420"> | <img src="docs/images/officer-ticket.png" alt="Ticket AS-1001: status buttons, what three callers said with a recording, ward, map and history" width="420"> |

## How it works

```text
 phone call ─► Exotel / Vobiz ─► voice_agent ─┐
                                              ├─► core_api ─► Postgres (PostGIS + pgvector)
 web page /citizen ───────────────────────────┘   understand → route → group → prioritise → ticket
   both use speech_ai: speech-to-text (Sarvam, or local Whisper), AI-worded replies, text-to-speech

 core_api ─► outbox ─► Redis Streams ─► Temporal worker (geocodes the spoken place)
 notifier ─► outbound calls: "is it fixed?" after a resolve, missed-call callbacks
 dashboard (Next.js) ◄─ core_api: ticket table, ward map, ticket page, callbacks queue
```

| Path | What |
|---|---|
| `services/core_api/` | FastAPI: complaints, understanding, routing, geo and wards, tickets, auth, notifications |
| `services/voice_agent/` | Phone calls: telephony WebSockets, turn-taking, the call script (`dialogue.py`), spoken lines (`lang.py`) |
| `services/speech_ai/` | Speech in and out, AI-worded replies |
| `services/workers/` | Temporal worker and Redis Streams consumer |
| `dashboard/` | Officer dashboard and the citizen voice page |
| `contracts/` · `infra/` · `deploy/` | Shared models · Postgres image and Terraform · single-server deploy |

## Quick start

You need Docker and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --all-packages
docker compose up -d --build        # DASHBOARD_PORT=3001 if 3000 is taken
echo 'AwaazDemo2026' | docker compose exec -T core_api python -m core_api.manage create-officer \
  --email admin@demo.awaazsetu.in --name "Demo Admin" --role admin --password-stdin
```

Open <http://localhost:3000/citizen> to report by voice (Chrome or Edge, allow the microphone), and
<http://localhost:3000> for the officer dashboard (the sign-in page has a **Fill in** button for the
demo account). Without a `SARVAM_API_KEY` in `.env`, speech runs on local Whisper with fixed
prompts. Settings, phone numbers, wards and deployment are in the [full guide](docs/guide.md).

```bash
make test        # pytest, against its own database
make lint        # ruff + mypy
```

## Status

Bengaluru pilot prototype, live on staging. Intake, understanding, routing, grouping and the
ticket lifecycle work end to end. Not built yet: a real SMS provider, WhatsApp, progress updates
to citizens, deadline escalation, a live-push dashboard, and signature checks on phone-provider
webhooks. See the [roadmap](docs/guide.md#roadmap).
