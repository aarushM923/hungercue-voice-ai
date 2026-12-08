# Runbook: live phone calls against your laptop

How to take real calls on +1 (888) 958-3920 with the server running on your Mac. Twilio has to reach the server over the internet, so a **tunnel** gives your laptop a temporary public https address.

Steps marked **(owner)** change the phone number or cost money; only the owner does those, or approves them first.

## 0. Before you start
- `.env` needs the real `TWILIO_ACCOUNT_SID` and `TWILIO_AUTH_TOKEN` from the Twilio Console home page (Account Info box). Without them the server can't check that webhook requests really come from Twilio, and it rejects every call. (Fixed and checked Dec 7 2026.)
- Calls cost about $0.026 per minute in Twilio charges (toll-free inbound plus the audio stream) plus about $0.05 per call in OpenAI and Deepgram usage: roughly $0.10 for a 2-minute call.

## 1. Install the tunnel (free, once)
We use Cloudflare's `cloudflared`. A "quick tunnel" needs no account; its address changes each time you start it.
Already done on this Mac: Cloudflare's official release is at `.venv/bin/cloudflared` (signed by Cloudflare, team ID 68WVV388M8). To install it again, this downloads the release archive and unpacks it there:
```bash
curl -L -o /tmp/cloudflared.tgz https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-darwin-arm64.tgz && tar xzf /tmp/cloudflared.tgz -C .venv/bin
```

## 2. Start the server
```bash
.venv/bin/uvicorn hungercue.main:app --port 8000
```
Leave it running. Check http://localhost:8000/healthz says `{"ok":true}`.

## 3. Start the tunnel (second terminal tab)
```bash
.venv/bin/cloudflared tunnel --no-autoupdate --url http://localhost:8000
```
It prints an address like `https://random-words.trycloudflare.com`. Put it in `.env` as `PUBLIC_BASE_URL` (no trailing slash), then restart the server (step 2). The server uses this address to rebuild the URL Twilio signed, and to tell Twilio where the audio WebSocket is.

## 4. Point the number at the tunnel **(owner)**
1. Twilio Console, Phone Numbers, Manage, Active numbers, click +1 888 958 3920.
2. Under Voice Configuration, note the current "A call comes in" URL so it can be restored. As of Dec 7 2026 it is `https://hungercue-voice-ai.onrender.com/voice` (recorded in `docs/PROGRESS.md`).
3. Set "A call comes in" to Webhook, `https://<tunnel address>/voice`, HTTP POST. Save.
4. Leave the Messaging settings alone while SMS verification is pending.

## 5. Make the test calls **(owner)**
1. A restaurant booking a donation (food, amount, pickup window, address; say "yes" when it reads it back).
2. A volunteer updating availability (days and times, neighborhoods, car or not).
3. A booking where you talk over the agent twice while it's mid-sentence.

After each call, open http://localhost:8000/dashboard (login from `DASHBOARD_USER` and `DASHBOARD_PASSWORD` in `.env`): the call's transcript and audio, the pickup and its match, and the latency chart.

## 6. Afterwards **(owner)**
Either restore the webhook value you wrote down in step 4, or leave it on the tunnel. A quick tunnel's address dies when you close it, so a webhook left pointing there makes calls fail until the server is deployed.

## Troubleshooting
- **Caller hears an error message right away:** check the server log. A `403 invalid Twilio signature` means `PUBLIC_BASE_URL` doesn't match the tunnel address, or the auth token is wrong.
- **Call connects but silence:** the WebSocket couldn't open. Check the tunnel is still running and `PUBLIC_BASE_URL` starts with `https://`.
- **Agent only echoes your voice:** `OPENAI_API_KEY` or `DEEPGRAM_API_KEY` is missing, so the server is in echo mode.
