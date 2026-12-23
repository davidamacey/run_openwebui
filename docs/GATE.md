# One sign-in for the apps at home (the gate)

Sign in once on a phone or laptop, and every app opens already signed in. It works on the home network only. It runs as
its own small compose project, `hearth-gate` (`gate/compose.yaml`), run by `scripts/gate.sh`.

`<domain>` is your domain and `home.<domain>` the household sub-domain. `SERVER_ADDRESS` is the server's address on the
home network and `LAN_SUBNET` the router's address range. The real values go only into git-ignored files.

**State:** built and unit tested. The stack has not been started yet, and no app has been moved behind it. The image
scan exceptions in [Images](#images) were accepted by the owner on 2026-12-23.

## Your part

Tip: copy these steps into `GATE_SETUP.local.md` in the repository folder with your own domain and addresses filled
in. Git ignores `*.local.md`, so it never reaches GitHub, and you can work through it over several sittings.

1. **Give the server a fixed address** in the router (DHCP reservation). Note it (`SERVER_ADDRESS`) and the router's
   range (`LAN_SUBNET`); `scripts/gate.sh init` asks for both.
2. **Tell the Pi-hole** where `*.home.<domain>` is ([below](#the-pi-hole)).
3. **A Cloudflare token** for the certificate: dash.cloudflare.com, profile icon, My Profile, API Tokens, Create
   Token, Create Custom Token. Permissions **Zone / Zone / Read** and (Add more) **Zone / DNS / Edit**; Zone Resources:
   Include, Specific zone, your `<domain>`; no IP filter and no expiry. Continue to summary, Create Token, Copy (it is
   shown once). After `init`, save it without echoing it or keeping it in shell history:

   ```bash
   umask 077; read -rsp 'Cloudflare token: ' t; echo; printf '%s\n' "$t" > gate/secrets/cf_dns_token; unset t
   chmod 600 gate/secrets/cf_dns_token
   ```

   It stays there: the certificate renews with it every two or three months.
4. **The household list:** each person's name, group (Family, Kids, Admins; you are Family and Admins) and e-mail. The
   e-mail must be **the same as their Hearth account's**, or Hearth makes a second, empty account.
5. **Each person, each device, once** ([below](#first-sign-in-on-a-device)).
6. **Say when each app's old network port may close**, one app at a time.

## The Pi-hole

The Pi-hole must answer every name under `home.<domain>` with `SERVER_ADDRESS`. Nothing is added to public DNS.

**A. One line for every app, now and later (recommended).** On the Pi-hole machine:

```bash
# Shows what is there now: the second command replaces the whole list, so keep any existing lines in it.
pihole-FTL --config misc.dnsmasq_lines
sudo pihole-FTL --config misc.dnsmasq_lines '["address=/home.<domain>/SERVER_ADDRESS"]'
```

With Pi-hole in Docker, set the environment variable
`FTLCONF_misc_dnsmasq_lines: "address=/home.<domain>/SERVER_ADDRESS"` instead. A wrong line can stop Pi-hole's DNS, so
check it right away.

**B. One record per name.** Pi-hole web page, Settings, Local DNS Records: add `SERVER_ADDRESS` for each of `auth`,
`hearth`, `suite`, `transcribe`, `photos`, `audio`, `speakers`, `cutroom`, `ring` and `whoami` under `home.<domain>`.
Every new app needs a new record.

**Check it:**

1. A laptop on the Wi-Fi: `nslookup whoami.home.<domain>` answers `SERVER_ADDRESS`.
2. A phone on the Wi-Fi: open `https://whoami.home.<domain>`. Before the gate runs you get "cannot connect" (the name
   was found); once it runs, the sign-in page. "Server not found" means the phone did not ask the Pi-hole: on Android set Private DNS to Off or
   Automatic; on iPhone turn iCloud Private Relay off for the home network; turn off "secure DNS" with a named provider
   in the browser. In Firefox: Settings, Privacy & Security, DNS over HTTPS, **Off** or **Default Protection**
   ("Increased" and "Max" skip the Pi-hole).
3. A phone on mobile data: the name does not resolve.

## Set it up on the server

In the repository folder:

```bash
scripts/gate.sh init --domain home.<domain> --lan-subnet LAN_SUBNET --bind SERVER_ADDRESS --email <your e-mail>
# save the Cloudflare token (step 3 above)
scripts/gate.sh add-user <you> --group Family --group Admins --email <your Hearth e-mail>
scripts/gate.sh add-user <name> --group Kids --email <their Hearth e-mail>
scripts/gate.sh add-app opentranscribe     # the client secret for its OpenID Connect sign-in
scripts/gate.sh up        # with a staging certificate (browsers warn)
```

`up` renders the configuration and has Authelia check it, offline, before anything starts or restarts.

`init` writes `gate/.env`, makes every gate secret, copies the app list to `gate/apps.yaml` and creates each app's Docker
network ([below](#networks-one-per-app)). It can be run again: it only makes what is missing. A `gate_<id>` network
that exists already must be as the gate makes it (bridge, internal, labelled with that app); otherwise `init` and `up`
stop and say what differs.

`add-user` generates a first password into `gate/secrets/passwords/<name>` (open it in an editor, hand it over, delete
it). Add `--ask` to type one instead.

Sign-in by OpenID Connect (OpenTranscribe, Photos) does not work with the staging certificate: the app's backend calls
the gate and verifies the certificate. `up` and `render` warn while such an app is listed and
`GATE_ACME_STAGING=true`. Never turn the app's certificate verification off.

When `up` works, switch to the real certificate: set `GATE_ACME_STAGING=false` in `gate/.env`, then:

```bash
scripts/gate.sh up
scripts/gate.sh add-user --test     # four test accounts, passwords in .claude/work/
scripts/gate.sh check
```

Remove the test accounts when the tests are done: `scripts/gate.sh remove-user t-family` (and `t-family2`, `t-kid`,
`t-admin`).

## First sign-in on a device

1. Open `https://suite.home.<domain>` (before OpenSuite is moved, `https://hearth.home.<domain>`).
2. Sign in and tick **Remember me**. The device stays signed in for a year, however long it
   is idle.
3. Optional, so that next time is one tap: open `https://auth.home.<domain>/settings` and add a passkey. The gate asks
   for a one-time code. There is no mail server, so the code is written to `gate/data/authelia/notifications.txt` on the
   server; you read it there.

Changing a password works the same way (same page, same file). "Reset password?" on the sign-in page also puts its link
into that file. **Sign out** at `https://auth.home.<domain>/logout` ends the gate's session, so no app can be reached
through the gate any more. An app that signs in by OpenID Connect (OpenTranscribe, Photos) also has a session of its
own: sign out in the app too. A shared tablet or TV uses a child's account.

## Who may open what

| Name | App | Family | Kids |
|---|---|---|---|
| `auth` | the sign-in page | yes | yes |
| `hearth` | Hearth | yes | yes, with Hearth's Kids rules |
| `suite`, `transcribe`, `photos`, `audio`, `speakers`, `cutroom`, `ring` | the other apps | yes | no |
| `whoami` | the test page | Admins only | no |

The test page runs only while `scripts/gate.sh check` does. To look at it from a phone, start it with
`scripts/gate.sh up whoami`; the next `check` or `down` removes it.

Anything else, and any request that does not come from `LAN_SUBNET`, is refused.

## People and apps

| To | Do |
|---|---|
| Add a person | `scripts/gate.sh add-user <name> --group Family --email <address>` (no restart) |
| Remove a person | `scripts/gate.sh remove-user <name>` |
| Move a person between groups | edit `groups` in `gate/data/authelia/users_database.yml` |
| Add an app | add it to `gate/apps.yaml`, then `scripts/gate.sh add-app <id>` and `scripts/gate.sh up` (which makes its network) |
| Remove an app | take it out of `gate/apps.yaml`, `scripts/gate.sh up`, then `docker network rm gate_<id>` |
| Set up the Photos sign-in | `scripts/gate.sh add-app openprocessor --redirect <callback path>`, then `scripts/gate.sh up` |
| Set up the OpenTranscribe sign-in | `scripts/gate.sh add-app opentranscribe`, then `scripts/gate.sh up` |
| Replace a leaked app secret | `scripts/gate.sh rotate <id>`, then recreate that app's container |

An app joins the gate by attaching its web container to its own external network `gate_<id>` under the container name in
`gate/apps.yaml`, publishing its own port on `127.0.0.1` or not at all, and reading its secret file:

| Secret file (mode 600) | Mounted by |
|---|---|
| `gate/secrets/gate_secret/hearth` | Hearth |
| `gate/secrets/gate_secret/opensuite` | OpenSuite web (`OPENSUITE_GATE_SECRET_FILE`) |
| `gate/secrets/gate_secret/opencutroom` | OpenCutRoom |
| `gate/secrets/gate_secret/ring` | ring detector API |
| `gate/secrets/oidc/openprocessor.secret` | OpenProcessor API (made by `add-app`) |
| `gate/secrets/oidc/opentranscribe.secret` | OpenTranscribe backend (made by `add-app`) |

A container that runs as another user than you cannot read a mode-600 file; that app's overlay has to handle it.
Apps that call each other (chat tools, service tokens) do not pass through the gate and do not change.

## Networks: one per app

Docker answers to every compose service name on every network the service joins. On one shared gate network, one app's
`backend`, `web` or `api` would answer another app's lookups. So each app in `gate/apps.yaml` has its own network,
`gate_<id>`, which only Traefik and that app join:

- `scripts/gate.sh init` and `up` make the missing ones, labelled `hearth.gate.app=<id>`. They are
  [internal](https://docs.docker.com/reference/cli/docker/network/create/#network-internal-mode): nothing leaves or
  enters the server by them. The app keeps its own network for everything else.
- Traefik joins all of them (`gate/.rendered/compose.networks.yaml`, written by `render`). Its published ports and its
  way out (the certificate) use a network of its own, `front`. Authelia and Valkey share another with it.
- On `gate_<id>`, Traefik also answers to `auth.home.<domain>` and to that app's own name
  ([network aliases](https://docs.docker.com/reference/compose-file/services/)). So a call the app makes from its
  container to the gate (OpenID Connect discovery, token, keys) reaches Traefik with the real certificate and stays on
  the server. While `GATE_ACME_STAGING=true` the app does not trust that certificate, so sign-in by OpenID Connect
  waits for the production one.
- Traefik reads its routes from a file and reaches each app by container name. Use the container name, not the compose
  service name, in `gate/apps.yaml`.

An app's overlay declares its own network as external, and no other:

```yaml
services:
  web:
    networks: [default, gate]
networks:
  gate:
    name: gate_<id>      # the id in gate/apps.yaml, e.g. gate_opensuite
    external: true
```

### Names cannot be taken over

Docker answers a name from whichever of a container's networks has it first, and Traefik is on all of them. A container
that took another's name or alias on its own `gate_<id>` could so receive that app's requests, secret header included.

- **Authelia is asked by address, not by name.** It has a fixed
  [`ipv4_address`](https://docs.docker.com/reference/compose-file/services/#ipv4_address-ipv6_address) on `internal`,
  and Traefik's [forward-auth address](https://doc.traefik.io/traefik/middlewares/http/forwardauth/#address) is that
  address. The network's [`ip_range`](https://docs.docker.com/reference/compose-file/networks/#ipam) keeps Docker from
  handing it to another container. If the default range is used by something else, set `GATE_INTERNAL_SUBNET` in
  `gate/.env`, then `scripts/gate.sh down` and `up`.
- **The apps are reached by container name**, and `scripts/gate.sh check` (G-12) tests each name: Traefik's own lookup
  must give that container's address on its `gate_<id>`, and no other running container on any of Traefik's networks
  may hold the name. Run the check after adding or moving an app. It finds a clash; it does not prevent one. Anyone who
  can write a compose file on this server can already control the whole server.

**Coming from the shared `homelab_gate` network** (only if `init` ran before this change):

1. In `gate/.env`, delete `GATE_SUBNET` and `GATE_TRAEFIK_ADDR`; nothing reads them.
2. In `gate/apps.yaml`, replace the `transcribe` entry with the one in `gate/apps.example.yaml`. The old one is refused.
3. `scripts/gate.sh add-app opentranscribe`, then `scripts/gate.sh up`.
4. Move each app's overlay to its `gate_<id>` network and recreate the app.
5. `docker network rm homelab_gate`, and delete `gate/secrets/gate_secret/opentranscribe`.

## OpenTranscribe (OpenID Connect)

OpenTranscribe signs in against the gate with its own OpenID Connect client. It gets no identity headers and no gate
secret. The gate registers it as a confidential client `opentranscribe` with PKCE, no consent page, and Family from home
only. Its settings, in its own repository:

| Setting | Value |
|---|---|
| `OIDC_ENABLED` | `true` |
| `OIDC_SERVER_URL` | `https://auth.home.<domain>` (also the issuer) |
| `OIDC_DISCOVERY_URL` | `https://auth.home.<domain>/.well-known/openid-configuration` |
| `OIDC_CLIENT_ID` | `opentranscribe` |
| `OIDC_CLIENT_SECRET` | the line in `gate/secrets/oidc/opentranscribe.secret` |
| `OIDC_CALLBACK_URL` | `https://transcribe.home.<domain>/login` (the sign-in page, not an API route) |
| `OIDC_SCOPES` | `openid email profile groups` |
| `OIDC_ROLES_CLAIM` | `groups` |
| `OIDC_ALLOWED_GROUPS` | `Family` |

Leave `OIDC_ADMIN_ROLE` alone: no gate group is called `admin`, so admin stays a role given inside OpenTranscribe.

Authelia 4.39 has [no OpenID Connect logout](https://www.authelia.com/integration/openid-connect/introduction/)
(no end-session endpoint, no post-logout redirect address). Signing out of OpenTranscribe therefore ends the gate's
session only if the app then sends the browser to `https://auth.home.<domain>/logout`; otherwise the next sign-in is
silent.

## Why a header can be trusted

Hearth, OpenCutRoom and the ring detector believe the `Remote-User` and `Remote-Email` headers, and
OpenSuite answers only requests that carry its secret. Three things make that safe:

1. The gate replaces those headers with Authelia's answer, whatever the browser sent, and drops look-alikes such as
   `Remote_User`. On routes that carry no secret it first removes any identity or secret header the browser sent.
2. The gate adds a secret header for that one app, and the app ignores the identity headers without it.
3. The app's own port is not reachable from the network.

No app takes a role from a header. The test page never gets a secret, because it shows every header it receives. The
Cloudflare tunnel stays off every network of the gate and keeps routing ntfy only (`scripts/edge.sh check` tests both). Authelia
is not published and believes forwarded addresses only because nothing but Traefik can reach it. Valkey, which holds
the sessions, asks for a password that `init` makes.

## Check it

`scripts/gate.sh check` runs the live checks from the server. G-7 and G-10 restart Authelia for a few seconds
(`--no-disruptive` leaves them out). It exits 0 only when nothing failed and nothing was skipped.

| # | Expected |
|---|---|
| G-1 | a valid certificate for `*.home.<domain>` (fails while staging) |
| G-2 | without a session, a redirect to the sign-in page |
| G-3 | the address Authelia sees: a container's is not a home address; read a home device's off the test page |
| G-4 | a container with a valid session gets 403 |
| G-5 | a forged `X-Forwarded-For` changes nothing |
| G-6 | forged identity headers are replaced (`Remote-Groups` is comma-separated) |
| G-7 | with Authelia stopped, an error, never the app |
| G-8 | the tunnel reaches ntfy only |
| G-9 | unsafe settings are refused (unit tests, `tests/gate/`) |
| G-10 | a session survives an Authelia restart |
| G-11 | a child account gets 403 on the test page and the suite |
| G-12 | each name Traefik looks up is that app's container and no other; Authelia holds its fixed address |

An app that is not running passes G-12 when nothing at all answers its name; the line lists those.

From a phone on mobile data, once: `https://hearth.home.<domain>` does not resolve, and `https://ntfy.<domain>` still
works.

## Way back in

If the gate is down, the apps behind it cannot be reached through it: it fails closed. Each app keeps its own sign-in.

| App | To use it without the gate |
|---|---|
| Hearth | `HEARTH_SSO=0 scripts/hearth.sh up`; local passwords work at once, on the server's loopback port or `HEARTH_BIND_ADDR` |
| OpenSuite | remove `docker-compose.gate.yaml` from its `COMPOSE_FILE`, recreate |
| OpenTranscribe | leave out its gate overlay and recreate; the password form is on the login page (`?local=1` behind the gate) |
| Photos (Cropwright) | set `OP_UI_BIND_ADDRESS` back, recreate; password sign-in stays on (`?password=1`) |
| OpenAudio | set `API_BIND_ADDRESS` back, recreate (it has no sign-in of its own) |
| OpenSpeakers | set `FRONTEND_BIND_ADDRESS` back, recreate (it has no sign-in of its own) |
| OpenCutRoom | set `CUTROOM_BIND_ADDR` back, recreate; its password still works |
| Ring detector | set `BIND_ADDR` back, recreate; its token still works |

These settings belong to each app's own repository and arrive with its gate change. To stop the gate:
`scripts/gate.sh down`. Sessions, users and certificates stay in `gate/data/`.

**Back up** `gate/data/` and `gate/secrets/` together. Without `storage_key`, passkeys have to be added again.

## Images

Pinned by digest in `gate/compose.yaml`. Scan them all again before the first start and after changing a pin:

```bash
scripts/release/trivy_images.sh --allowlist gate/trivy-allowlist.txt gate/compose.yaml
```

Scan of 2026-12-23 (Trivy, HIGH and CRITICAL). No CRITICAL findings, and no newer upstream release fixed any of the
HIGH ones. They are listed with a reason each in [`gate/trivy-allowlist.txt`](../gate/trivy-allowlist.txt), which covers
the gate's images only. The owner accepted them on 2026-12-23 (traefik v3.8.3, the newest, has the same busybox finding).

| Image | HIGH (CVEs) | Where |
|---|---|---|
| `traefik:v3.7.23` | 1 (in 3 packages) | busybox in the Alpine base (v3.8.3 has the same) |
| `authelia/authelia:4.39.28` | 11 | Go standard library and modules in the Authelia binary |
| `traefik/whoami:v1.12.0` | 20 | Go standard library and modules; test page, runs only during a check |
| `valkey/valkey:9.2.2-alpine` | 0 | |

### Image updates and accepted findings

- **Updates.** [Dependabot](https://docs.github.com/en/code-security/dependabot/working-with-dependabot/dependabot-options-reference)
  (`.github/dependabot.yml`) proposes new tags and digests every week. It reads a compose file only when the file's
  name contains `compose` ([its filename rule](https://github.com/dependabot/dependabot-core/blob/main/docker/lib/dependabot/docker_compose/file_fetcher.rb)),
  so the pins in `compose/*.yaml` are bumped by hand. The gate's own pins are covered.
- **Scans.** The `gate-images` workflow runs the command above every Monday, by hand from the Actions tab, and on a
  pull request that touches the gate, a compose file with pinned images, an allowlist or the scan scripts. It scans
  the gate's images only, and fails on a HIGH or CRITICAL finding that is not listed, and on an expired entry.
- **Entries expire.** Every line reads `CVE-ID exp:YYYY-MM-DD # reason`. The dates proposed now are 2027-03-23,
  90 days after the scan. From that day the scan fails: if a release fixes the finding, update the pin and delete the
  line; otherwise review the reason again before setting a new date.
- **Approval.** The owner accepted the list and its dates on 2026-12-23; a new entry needs the owner's yes again.

## Sources

- Authelia with Traefik (forward-auth, `Remote-*` headers): https://www.authelia.com/integration/proxies/traefik/
- Authelia access control: https://www.authelia.com/configuration/security/access-control/
- Authelia session and "remember me": https://www.authelia.com/configuration/session/introduction/
- Authelia passkeys and one-time codes: https://www.authelia.com/configuration/second-factor/webauthn/,
  https://www.authelia.com/configuration/identity-validation/elevated-session/
- Authelia OpenID Connect: https://www.authelia.com/configuration/identity-providers/openid-connect/provider/,
  https://www.authelia.com/configuration/identity-providers/openid-connect/clients/
- Docker Compose networks, aliases and fixed addresses: https://docs.docker.com/reference/compose-file/networks/,
  https://docs.docker.com/reference/compose-file/services/
- How Docker picks the network that answers a name (`ResolveName` and `Endpoint.Less`, v29.1.0):
  https://github.com/moby/moby/blob/docker-v29.1.0/daemon/libnetwork/sandbox.go
- Authelia secrets and file filters: https://www.authelia.com/configuration/methods/secrets/,
  https://www.authelia.com/configuration/methods/files/
- Traefik ForwardAuth, headers, entry points, ACME: https://doc.traefik.io/traefik/middlewares/http/forwardauth/,
  https://doc.traefik.io/traefik/middlewares/http/headers/,
  https://doc.traefik.io/traefik/reference/install-configuration/entrypoints/,
  https://doc.traefik.io/traefik/reference/install-configuration/tls/certificate-resolvers/acme/
- lego, Cloudflare DNS token permissions: https://go-acme.github.io/lego/dns/cloudflare/
- Pi-hole v6 settings: https://docs.pi-hole.net/ftldns/configfile/
