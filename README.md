<p align="center">
  <img src="docs/images/teaser.jpg" alt="Awaaz Setu: a citizen describes a burst water pipe in Hindi on their phone, and officers see tickets on a map of Bengaluru's wards, such as AS-1003, garbage at KR Market with 11 reports, high priority, routed to Solid Waste Management" width="100%">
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
- **Phone calls in five languages** (ಕನ್ನಡ, हिन्दी, English, தமிழ், తెలుగు) through Exotel or Vobiz,
  with a read-back and a keypad confirmation (press 1 to register). A **missed call** costs the
  caller nothing: we call them back with the same conversation.
- **Nothing is filed without confirmation.** An LLM can suggest wording, but the code keeps
  the yes/no check before a ticket is created. The exceptions are flagged: an emergency is
  filed at once (the caller is told to call 112), and a call the agent cannot finish is saved
  for an officer to review.
- **Routed, grouped and prioritised.** Each complaint gets a category, a department and a
  deadline. Reports of the same problem nearby join one ticket, and injuries, emergencies and
  many reporters raise its priority.
- **Citizens confirm the fix.** An officer resolves a ticket with a photo. Everyone who reported
  it then gets a call asking whether it is really fixed, and a "no" reopens it.
- **Map locations and wards** from the citizen's device or a map pin, a named Bengaluru landmark
  or area, or an officer's pin. Tickets are assigned to one of Bengaluru's 369 GBA wards.
- **Sign-in where it matters.** Officers sign in with email and password. Citizens need no
  account, but verify their mobile number with an SMS code before a web complaint is filed.

> **Status: Bengaluru pilot prototype.** Intake, understanding, routing, grouping and the
> ticket lifecycle work end to end. There is no real SMS provider, WhatsApp channel or live
> dashboard push yet, and phone-provider webhooks are not signature-checked. See
> [Roadmap](#roadmap).

## Screenshots

| Citizen: report by voice | Citizen: on a phone |
|---|---|
| <img src="docs/images/citizen-report.png" alt="Citizen page after filing a Hindi complaint: completed steps, conversation, ticket number AS-1016, its suggested ward and its approximate location on a map" width="560"> | <img src="docs/images/citizen-mobile.png" alt="Citizen page on a phone, listening for the location of the problem" width="260"> |

| Officer: ticket table | Officer: map view |
|---|---|
| <img src="docs/images/officer-tickets.png" alt="Officer dashboard: summary tiles, queue, sort and jurisdiction filters, and a ticket table with priority, department, ward, reporter count, status and overdue deadlines" width="420"> | <img src="docs/images/officer-map.jpg" alt="Officer dashboard map of Bengaluru with ward boundaries and ticket pins coloured by priority, numbered and sized by the number of reporters" width="420"> |

| Officer: one ticket | Officer: callbacks |
|---|---|
| <img src="docs/images/officer-ticket.png" alt="Ticket AS-1001, a pothole at Silk Board Junction: high priority, injury reported, overdue; status buttons, what three callers said with a recording to play, its ward and map, and its history" width="420"> | <img src="docs/images/officer-callbacks.png" alt="Callbacks queue: three calls the voice agent handed to a person, two past their 30-minute promise, each with a Mark as called button" width="420"> |

<sub>The screenshots use sample complaints on a local stack.</sub>

## How it works

```
 Citizen ── phone call ──► Exotel / Vobiz ──► Core API: GET /telephony/stream-url (Exotel)
                                     │                 or /telephony/vobiz/answer (Vobiz)
                                     └── WebSocket audio ──► voice agent ──► speech_ai (/transcribe,
                                                               │                        /speak/pcm, /phone/reply)
                                                               │         ──► Core API (/understand, /geo/resolve)
                                                               │ keypad 1 or "yes" = confirm
 Citizen ── web page /citizen ──► speech_ai (/transcribe, /dialogue, /speak)
                │ "yes" + SMS code = confirm                   │
                └──────────────► POST /complaints ◄────────────┘   (Idempotency-Key)

 Core API, one transaction: department + deadline, join a nearby open ticket or open one,
   priority; ticket + complaint + history + outbox row + idempotency key
 outbox relay ──► Redis Streams ──► workflow-starter ──► Temporal TicketLifecycle (ticket-<id>)
                                                          └─ geocodes the spoken place
 Officer dashboard (/) polls GET /tickets every 3 s; officers change statuses on the ticket page
 notifier ──► outbound Vobiz calls: "is it fixed?" after a resolve, and missed-call callbacks
```

| Path | What it is |
|---|---|
| `contracts/` | Pydantic models (tickets, statuses and their allowed transitions, callbacks, notifications), the event envelope and Bengaluru place names, shared by every service |
| `services/core_api/` | FastAPI modular monolith: `auth`, `officers`, `complaints`, `understanding`, `routing`, `geo`, `tickets`, `lifecycle`, `notifications`, `missed_calls`, `callbacks`, `recordings`, `citizens`, `telephony`. Alembic migrations, outbox relay, notifier, officer admin CLI, ward import |
| `services/workers/` | Temporal worker and Redis Streams consumer (`workflow-starter`); ticket lifecycle and geocoding |
| `services/voice_agent/` | Exotel and Vobiz WebSocket protocols, turn-taking with barge-in, the call as a state machine (`dialogue.py`), verify calls (`verify.py`), every spoken line (`lang.py`), fake callers |
| `services/speech_ai/` | Speech API: transcription (Sarvam Saaras or local faster-whisper), wording of the agent's lines (Sarvam chat: `/dialogue` for the web, `/phone/reply` and `/phone/is-place` for calls) and speech output (Sarvam Bulbul; `/speak/pcm` for calls) |
| `dashboard/` | Next.js 15: officer dashboard (`/`), ticket page (`/tickets/[id]`), callbacks queue (`/callbacks`), team and wards (`/team`), citizen voice reporting (`/citizen`), server-side speech proxy (`/api/shared-speech`) |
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
`whisper_models` Docker volume, so it needs internet access and takes longer. The Core API
also downloads a multilingual embedding model (about 240 MB) when it starts. Until that has
loaded, new complaints are not grouped with existing tickets.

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

When the caller names only an area, such as Bellandur, the agent asks once for a nearby road,
junction, building or bus stop there; "I only know the area" is accepted. A known landmark in
the answer, or a smaller area inside it such as Green Glen Layout, replaces the area. Anything
else is kept with it ("in Bellandur, near the lake road") for the read-back and for the officer. Callers often correct the place while answering
the injury question ("no, not Koramangala, it's HSR Layout"), and the agent keeps that
correction too.

The agent keeps asking about the place until it is an exact spot on the map: a landmark in
the list, or a spot found by searching the map (Ola Maps Places) during the call. The place
comes only from what the caller said; the agent never picks one on its own. "Marathahalli"
is only an area, so the caller is asked for a nearby shop, school, temple, bus stop or road
(an area alone is never searched on the map). "Nagarjuna restaurant" is then searched near
Marathahalli. A map result counts only when it is a specific place (not a locality or a whole
road) inside Bengaluru, within 5 km of the area the caller named, and the caller said its own
name: its distinctive words, not just the area or a kind of place like "PG" or "mall", and
any number in it ("Gate 10"). As soon as a spot is found the agent asks "Is the problem near
Nagarjuna Restaurant - Marathahalli? Press 1 or say yes, press 2 or say no", word for word
(never reworded by the AI). Yes moves on; no drops that spot, which is never offered again,
and the place is asked again. The place is asked at most 6 times, and the agent stops early
after two "I don't know" answers; then it says "I could not find the exact spot on the map.
Our officer will call you back to find the place." and finishes the complaint as usual, with
a callback (reason `place_unclear`) logged for an officer. Every answer about the place, and
what the map search found, is kept on the ticket for the officer. The AI-worded read-back
must name the place exactly as found, or the script's own line is said instead. Set
`OLA_MAPS_API_KEY` in `.env` (Core API) to turn the map search on; without it only the landmark
list is used, and searches that fail or take over 1.5 s are skipped.

A call never goes round in circles otherwise. The problem and the injury are each asked at most
twice: then the problem goes to the keypad menu, and a missing injury answer is skipped. Three
turns in a row that change nothing (answers about the place excepted), more than 14 turns, or
the keypad menu missed twice hand the call to a person: what the caller said is saved for an
officer to review and a callback is logged ("our staff will call you within 30 minutes").

Noisy and unclear lines. The agent judges speech against the line's own background noise
(the quietest moment of the last 1.5 s), so traffic, a fan or a TV doesn't keep a turn open
or count as the caller talking. Interrupting the agent takes 0.4 s of steady speech, so a
horn, a cough or the line's echo doesn't cut a question off; sounds with under 0.25 s of
speech in them are never sent to speech-to-text. Before speech-to-text, hum is filtered out
and a quiet or distant voice is brought up to a normal level. What comes back is cleaned:
phrases the recogniser repeated on noise are said once ("Near Lemon Tree Hotel. Near Lemon
Tree Hotel."), what it writes for pure noise ("Thank you.", "...") counts as nothing heard,
and common mishearings are put right ("portal", "porthole" -> pothole). "Hello? Can you hear
me?" gets "Yes, I can hear you" and the question again, and "wait, one minute" gets "take your
time" and 15 s more before the question is repeated; neither counts as a failed answer. When
someone clearly spoke (0.7 s or more) but nothing could be made out, the agent says at once
"Sorry, the line is not clear, please say that again, a little slowly". After three of those
in a row, questions that take keys ask for the keypad only, and the others hand the call to a
person: what was heard is saved and a callback is logged with the reason "Line too noisy".

In an emergency (a fire, a fallen live wire, electrocution, a gas leak, a collapse, heavy
bleeding, someone unconscious or not breathing) the agent tells the caller to call 112 and
files the complaint at once as critical, without a read-back. Whenever someone was hurt, the
agent asks whether to note that ambulance help is needed (1 yes, 2 no), and says that Awaaz
Setu cannot send one itself. A yes makes the complaint an emergency. After a complaint is
filed, the caller can press 1 to hear it and the ticket number again, or 2 to finish.

Call recordings, which officers play on the ticket page, have both sides of the call: the
caller and the agent, mixed on the call's own clock. A prompt the caller interrupted is cut where
they started talking, as they heard it. Recordings made before this change have the caller only.

#### Missed calls

Citizens with no call balance can give a missed call: we reject it before it is answered, so
it costs them nothing, and call them back with the same complaint conversation. To set it up,
point a Vobiz number's application answer URL at `https://<api host>/telephony/vobiz/missed`
(POST). That endpoint always answers `<Hangup reason="busy"/>`, which Vobiz documents as
rejecting the call without billing it, and queues a callback. The
[notifier](#ticket-lifecycle-and-verify-calls) places it from
`VOBIZ_FROM_NUMBER` at any hour (set `MISSED_CALL_START_HOUR`/`MISSED_CALL_END_HOUR`, e.g. 7
and 22, to hold night missed calls until morning), tries twice, 5 minutes apart, and gives up
after that. Ringing again while a callback is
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

On the web page the citizen can attach their device location or drop a pin on the map. Either
is used as is. On a call, the Core API (`/understand`, `/geo/resolve`) matches the caller's
words against the Bengaluru places in
[landmarks_bengaluru.csv](services/core_api/src/core_api/modules/geo/landmarks_bengaluru.csv):
44 landmarks such as Cubbon Park or MG Road Metro Station, and 12 areas such as Indiranagar or
HSR Layout, each with spellings in Roman and Devanagari script. Close misspellings still match.
When several places match about as well, the caller picks one on the keypad. A landmark gives
the ticket an exact point. An area gives only an approximate one. A ticket without an exact
point goes to the **Needs a place** queue on the dashboard.

Each stored point records how precise it is: the device's own GPS accuracy, about 200 m for a
landmark, and about 1,500 m for an area. The citizen page and the map say which kind of point
they show: a device GPS fix (with its accuracy), the citizen's map pin, or an approximate area.

For complaints with no point of their own, the Temporal worker also looks the spoken place up and
stores an approximate point. On a ticket that still needs a place, that point also replaces the
rough area centre used at intake; it never moves a GPS fix, a map pin or an officer's
correction. `GEOCODER_PROVIDER` in `.env` chooses how:

- `bengaluru` (default): a small offline list of Bengaluru areas, such as Koramangala,
  Whitefield or Silk Board. A landmark followed by its area also works, for example "bus stop
  near Koramangala". Every result counts as about 1,500 m.
- `nominatim`: OpenStreetMap search, limited to Bengaluru, one request a second, each answer
  cached for a day. Street-level results count as about 200 m. Set `GEOCODER_USER_AGENT` to name
  the operator and a contact (the worker won't start without it). The public endpoint
  (`GEOCODER_NOMINATIM_URL`) suits a small pilot, not heavy use.
- `disabled`: no lookup.

Officers fix a ticket's place on its page, with a map pin or by choosing a landmark. The
caller's words then become a new spelling for that landmark, so the next caller who says them
is matched.

## After a complaint is filed

### Understanding

`POST /understand` turns what a caller said into a category (pothole, water, garbage,
streetlight, drain or other), whether anyone was hurt, whether it is an emergency, the place
words and a one-line English summary. Emergency words such as fire, a live wire or a gas leak
give an answer at once. Otherwise three methods run side by side: Sarvam chat extraction (strict
JSON, given 0.8 s, only when the Core API has a `SARVAM_API_KEY`), a multilingual embedding
classifier, and keyword lists in Roman Hindi, Devanagari and English. A category is accepted
when two methods agree, or from keywords alone when the embeddings don't clearly disagree;
otherwise the agent asks again. The phone agent calls it on every turn. The web page still picks
the category in the browser from keywords. The tests check it against 50 Hindi examples in
`services/core_api/tests/golden/understand_hi.jsonl`.

### Routing, grouping and priority

Every complaint goes to a department with a deadline, shorter when someone was hurt:

| Category | Department | Deadline | If someone was hurt |
|---|---|---|---|
| pothole | Roads | 7 days | 2 days |
| water | Water Supply (BWSSB) | 3 days | 1 day |
| garbage | Solid Waste Management | 2 days | 1 day |
| streetlight | Electrical | 5 days | 2 days |
| drain | Storm Water Drains | 7 days | 2 days |
| other | Grievance Cell | 10 days | 3 days |

The Core API adds these rules to the `routing_rules` table at start-up when they are missing,
and never overwrites them, so they can be edited there, also per ward. They are a starting point
that needs the city's sign-off.

A complaint with an exact place (a device location, a map pin or a named landmark) joins an
open ticket, instead of opening a new one, when that ticket has the same category, lies within
150 m (300 m for water), was opened in the last 30 days, and means much the same thing
(embedding similarity of 0.6 or more). `GROUP_RADIUS_M`, `GROUP_RADIUS_WATER_M`, `GROUP_DAYS`
and `GROUP_SIMILARITY` change these. A lock per category means two identical complaints at the
same moment cannot open two tickets. Each ticket counts its reporters, and its priority follows:

- **critical:** an emergency, or an injury with 20 or more reporters
- **high:** an injury, or 10 or more reporters
- **normal:** everything else

### On the officer dashboard

The ticket table and map show each ticket's priority, injury and emergency flags, department and
deadline (red once overdue), and sort by urgency, number of reporters or date. Map pins grow with
the number of reporters, and critical and high tickets are ringed. **Needs a place** lists the
tickets without an exact place. A ticket's own page shows what each caller said (numbers
masked) and plays call recordings through signed links that last 5 minutes. On that page an
officer fixes the ticket's place and ward, changes its status and reads its history.
**Callbacks** lists the calls the agent handed to a person, oldest first, each due 30 minutes
after the call. An officer marks each one done.

### Ticket lifecycle and verify calls

Officers change a ticket's status on its page and pick a preset reason each time, such as "crew
assigned", "material awaited" or "duplicate". "Other" needs a written note.

| From | Can become |
|---|---|
| new | acknowledged, in progress, rejected |
| acknowledged | in progress, rejected |
| in progress | resolved |
| resolved | closed, reopened |
| reopened | in progress, resolved |
| closed | reopened |

Resolving needs a photo of the fixed problem. Every change, and who made it, is kept in the
ticket's history.

When a ticket is resolved, every citizen who reported it gets a call in the language they
reported in, asking whether it is really fixed: 1 or yes, 2 or no. The first "no" reopens the
ticket at once. Once every call has ended, the ticket closes if at least one citizen said yes
and nobody said no. If nobody answered, the officer decides. Calls go out between 09:00 and
20:00 India time, with up to 3 attempts 30 minutes apart (`NOTIFY_*`), and never to
do-not-contact citizens.

The notifier (`python -m core_api.notifier`) places these calls, and the missed-call callbacks,
through Vobiz: set `OUTBOUND_PROVIDER=vobiz`, `VOBIZ_AUTH_ID`, `VOBIZ_AUTH_TOKEN` and
`VOBIZ_FROM_NUMBER`. With the default `OUTBOUND_PROVIDER=fake` it only logs the calls. It needs
`CITIZEN_DATA_KEY`, which encrypts citizens' phone numbers: without it, complaints carry no
citizen record and nobody is called. Staging runs the notifier. The local stack doesn't run it or
set `CITIZEN_DATA_KEY`, so no verify calls are queued locally.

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

The sign-in page shows a public demo login (`DEMO_LOGIN` in `dashboard/app/officer-sign-in.tsx`).
Create that account with the password shown there, and use that password nowhere else:

```bash
echo 'AwaazDemo2026' | docker compose exec -T core_api python -m core_api.manage create-officer \
  --email admin@demo.awaazsetu.in --name "Demo Admin" --role admin --password-stdin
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

Add `SARVAM_API_KEY` to `.env` and restart Compose. speech_ai then uses Saaras v4 for
transcription, on the web page and on calls; Sarvam-105B Conversations to word the agent's lines
(`/dialogue` on the web, `/phone/reply` and `/phone/is-place` on calls); and Bulbul v4 Flash for
the agent's voice. Saaras runs once per utterance, not as streaming partials.

The Core API uses the same key for the LLM step of [`/understand`](#understanding). The local
Compose file passes the key to speech_ai only, so locally `/understand` uses the embedding
classifier and keywords. Staging passes it to every service.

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
| `NEXT_PUBLIC_HELPLINE_NUMBER` | Optional. The "call or give a missed call" number in the site header and on the Report a problem page (default 080 6427 1808) |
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

The agent's lines are spoken by Bulbul through speech_ai `/speak/pcm`, at 8 kHz. If speech
synthesis fails on a Hindi call, the agent plays a recorded clip from
`services/voice_agent/src/voice_agent/assets/` instead (`welcome`, `confirm`, `filed`,
`cancelled`, plus the `greeting` tone). A question with no clip is skipped, and the silence rules
ask it again. The clips are 8 kHz 16-bit mono PCM placeholders in English. Re-record them with
`powershell -File services/voice_agent/scripts/make_prompts.ps1`, or convert a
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
on every pull request, after applying the migrations. The `/understand` and grouping tests load
the real embedding model (about 240 MB) on their first run; CI caches it. `services/speech_ai`
has tests but is not type-checked yet.

## Deployment

- **Staging.** `infra/terraform/staging` creates one EC2 instance in ap-south-1 with DNS records
  for `api-staging`, `voice-staging`, `dash-staging` and `speech-staging`. `compose.staging.yml`
  and `infra/staging/Caddyfile` run the stack behind HTTPS. The speech service is reachable only
  with the team token. CI builds images to GHCR and deploys on every push to `main`, once the
  `STAGING_HOST` and `API_HOST` repository variables and the `STAGING_SSH_KEY` secret are set.
  Set `WHISPER_MODEL` in the server's `/opt/awaaz/.env` to change the speech model. That file
  also needs `CORE_API_SERVICE_TOKEN` and `SESSION_COOKIE_SECURE=true` (see `.env.example`), and
  `CITIZEN_DATA_KEY`, `VOBIZ_AUTH_ID`, `VOBIZ_AUTH_TOKEN` and `VOBIZ_FROM_NUMBER` for the
  `notifier` service's outbound calls.
  Create officers with `docker compose -f compose.staging.yml exec core_api python -m core_api.manage create-officer …`.
- **Single server.** [deploy/README.md](deploy/README.md) runs the same stack behind Caddy with
  automatic HTTPS. It does not run the notifier yet.

Neither deployment has per-IP rate limiting or a real SMS provider yet, and phone-provider
webhooks are not signature-checked. Add them before opening the service to the public.

## Roadmap

| Module | Where it stands |
|---|---|
| M1 missed calls | Done: rejected unanswered and called back; one number can take both missed and answered calls |
| M2 voice agent | Done without Pipecat or Silero VAD: silence-based turn-taking with barge-in, Sarvam speech in and out, AI-worded lines |
| M3 WhatsApp | Not started |
| M4 understanding | Done for calls (`/understand`). The web page still picks the category from keywords in the browser |
| M5 geo | Done: landmark matching, GBA wards, and officers' fixes that teach new spellings |
| M6 grouping | Done: PostGIS + pgvector, a lock per category |
| M7 lifecycle | Statuses, history and resolution photos done. Deadline timers and escalation not yet: the Temporal workflow only geocodes (`workflows/ticket_lifecycle.py`) |
| M8 notifications | "Is it fixed?" calls done. Progress updates to citizens and a real SMS provider not yet |
| M9 live dashboard | Not started: the dashboard polls every 3 s (`dashboard/app/page.tsx`) |
