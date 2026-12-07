# Public apps sign in through Pocket ID with their own OpenID Connect

A public app that needs a login (openGym first) uses Pocket ID (`id.nook.sh`) through its own OpenID Connect support, as a client limited to the household group. The app keeps its own sessions; Pocket ID only answers "who is this, and are they in the group".

Why not a login in front of the app (Traefik forward-auth with oauth2-proxy or tinyauth, or Cloudflare Access): the app's phone client and API callers talk to `/api/` with their own bearer tokens. A proxy login answers them with a redirect or a 401, and their CORS preflights never carry a cookie, so they could never sign in. openGym's own docs say to exclude `/api/` from proxy auth, which leaves the part that matters unprotected by the proxy anyway.

Why not the tailnet (ADR 0002's private path): the phone app syncs from anywhere, and people of the household should not need Tailscale on their phone for a workout log.

What it asks of each app: OIDC with PKCE (a public client, no secret, when the app supports it: nothing to keep in sops), a group check on its side too (on top of the client's Access tab in Pocket ID), signups and guest access off, and a passkey or local admin login kept as a way in when Pocket ID is down.

**Rejected:** forward-auth in Traefik (breaks the apps, above); Cloudflare Access (same, plus bypass rules to maintain per path); tailnet only (above).