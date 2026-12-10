# Layer 4 provider ports

Layer 4 contains capabilities supplied by external vendors. Application code
depends on protocols in `contracts/src/awaaz_contracts/providers.py`, not vendor
SDKs. Concrete adapters should live in the service that uses them (voice agent
for speech; Core API or workers for telephony and messaging). This keeps vendor
changes from leaking through the application.

## Current walking-skeleton slice

- Shared async protocols define speech-to-text, text-to-speech, LLM, telephony,
  messaging, and government-draft boundaries.
- `ProviderSettings` reads provider names from environment variables. Defaults
  (`fake`, `disabled`, `draft_only`) require no credentials and make clear that
  no external service is contacted.
- `.env.example` lists the selectors and the existing provider credential
  placeholders.

This is a boundary and configuration foundation, not a live integration. No
Sarvam, Exotel, WhatsApp/SMS, LLM, or government portal adapter is implemented
or selected by default. In particular, `draft_only` must not submit anything
to a government portal.

## Adding an adapter

1. Implement the matching protocol in the owning service and keep vendor SDK
   imports inside that adapter.
2. Select it through the corresponding `*_PROVIDER` environment variable; keep
   the local fake as the key-free default.
3. Add explicit request timeouts, bounded retries with jitter, and a circuit
   breaker at the adapter/router boundary. Provider errors must map to stable
   application errors and must not discard a complaint.
4. Add contract and integration coverage using a fake vendor endpoint before
   enabling credentials in staging.
5. Validate webhook signatures and never log credentials, full phone numbers,
   or raw audio.

The selector variables are `STT_PROVIDER`, `TTS_PROVIDER`, `LLM_PROVIDER`,
`TELEPHONY_PROVIDER`, `MESSAGING_PROVIDER`, and `GOVERNMENT_PORTAL_PROVIDER`.
