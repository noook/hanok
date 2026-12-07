# openGym (gym.nook.sh)

My workout tracker: routines, sets, weigh-ins, with an Android app that syncs to this server. Stack: `stacks/opengym`. Sign-in only through Pocket ID, for the `foyer` group (ADR 0009).

## Deploy

1. **Pocket ID**, at `https://id.nook.sh`: Administration > OIDC Clients > Add OIDC Client.
   - Name: `openGym`
   - Callback URLs: `https://gym.nook.sh/api/oidc/callback` (the only one; the phone app needs none)
   - Public client: off. PKCE: on (openGym always sends it).
   - Save, then copy the **Client ID** and the **Client secret** (shown once).
   - Open the client's **Access** tab and tick only `foyer`. Until then nobody can sign in.
2. **Secrets**, on the Mac, from the repo root: `sops stacks/opengym/secrets.enc.env` and write the two keys of `stacks/opengym/.env.example` with those values. Commit and push.
3. **docker-host**, as root: `cd /opt/hanok && git pull && scripts/up.sh opengym`. Expect `api` and `web` both `(healthy)` in the `ps` table at the end.
4. **Cloudflare**: nothing to add. `*.nook.sh` already goes to Traefik.
5. **Sign in right away**, before anyone else of the household: the first profile created becomes the admin (`FIRST_USER_ADMIN`). Open `https://gym.nook.sh`, **Sign in with Pocket ID**. Then:
   - Settings > Account: add a passkey. With `OIDC_ONLY`, admins keep passkey sign-in, so this is the way in when Pocket ID is down.
   - Admin > Identity provider: the provider answered and its signing keys are loaded.

## Checks

```sh
curl -s https://gym.nook.sh/api/health        # {"ok":true,"users":...,"writable":true}
curl -s https://gym.nook.sh/api/config        # contains "allow_guest":false and "oidc":{"label":"Pocket ID","only":true}
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' https://gym.nook.sh/api/oidc/start
                                              # 302 https://id.nook.sh/authorize?...client_id=<the client id>...
curl -si -X OPTIONS https://gym.nook.sh/api/pair/redeem -H 'Origin: https://localhost' \
  -H 'Access-Control-Request-Method: POST' -H 'Access-Control-Request-Headers: content-type' | head -1
                                              # HTTP/2 204: the phone app's preflight gets through
```

Someone outside `foyer` who signs in at Pocket ID is refused there; if the Access tab were ever widened, openGym refuses them too (`OIDC_ALLOWED_GROUPS`, `auth.oidc.fail` in the activity log).

## Phone

openGym Android app > Connect to my server > `https://gym.nook.sh` > **Sign in with Pocket ID** (opens the browser, comes back to the app). Weigh-ins from a smart scale: let the scale's app write weight to Health Connect, then in openGym Settings > Integrations > Health Connect, turn on weigh-ins from other apps.

## Data and backups

Everything (accounts, workouts, the key that signs sessions) is in the volume `opengym_opengym-data`. Nothing backs it up automatically yet. A copy by hand, on docker-host as root:

```sh
docker run --rm -v opengym_opengym-data:/data:ro -v /root:/out alpine tar czf /out/opengym-data.tar.gz -C /data .
```

## Updating

Renovate opens one pull request for both images (`opengym-api` and `opengym-web` move together). Merge it, then on docker-host: `cd /opt/hanok && git pull && scripts/up.sh opengym`.
