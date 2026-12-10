# Production Docker deployment

This Compose overlay runs the app behind Caddy with automatic HTTPS. Only Caddy
publishes ports 80 and 443. The dashboard, speech API, Core API, voice agent,
Postgres, Redis, and Temporal ports remain on Compose's internal network.

## Requirements

- A Linux server with Docker Engine and Docker Compose v2.24.4 or newer.
- Four DNS names (`app`, `api`, `speech`, and `voice`) pointing to that server.
- Inbound TCP ports 80 and 443 open in the host firewall.
- A Sarvam API key if the deployment should use Sarvam instead of the local
  speech fallback.

## Configure and start

1. Copy `deploy/production.env.example` to the repository root as `.env`.
2. Edit `.env`: set the four domain names, use the matching HTTPS browser URLs,
   set a long random Postgres password in both `POSTGRES_PASSWORD` and
   `DATABASE_URL`, and add `SARVAM_API_KEY` if available.
3. Ensure `APP_CORS_ORIGINS` and `SPEECH_CORS_ORIGINS` contain the exact app
   origin, including `https://` and without a trailing slash.
4. From the repository root, run:

   ```bash
   docker compose --env-file .env -f docker-compose.yml -f deploy/docker-compose.production.yml up --build -d
   ```

Caddy obtains TLS certificates after DNS is pointing at the server and ports 80
and 443 are reachable. Open `https://<APP_DOMAIN>/citizen` to use the voice
agent. The browser calls the HTTPS API and speech subdomains; the Sarvam key is
passed only into the server-side `speech_ai` container.

## Verify

```bash
docker compose --env-file .env -f docker-compose.yml -f deploy/docker-compose.production.yml ps
curl https://<SPEECH_DOMAIN>/healthz
```

The health response reports whether the speech service received a Sarvam key.
Do not print or share `.env`; it contains the Sarvam key and database password.

This is a prototype deployment. The speech and complaint APIs do not yet have
user authentication or application-level rate limiting. CORS is a browser
policy, not an access-control mechanism. Add gateway limits and abuse controls
before inviting unrestricted public traffic.
