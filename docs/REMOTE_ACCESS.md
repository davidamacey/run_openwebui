# Phone alerts for every app (hearth-edge)

One ntfy server for the whole house. Any app on this server can send it a notification, and the ntfy app on your phone
shows it, at home or away. A Cloudflare tunnel carries the phone's traffic in. Nothing on the router is opened.

It runs as its own small compose project, `hearth-edge` (`edge/compose.yaml`), so stopping Hearth or its models never
stops alerts. The design and its reasons are in OpenRingDetector's `docs/design/remote_push_plan.md`.

**State (2026-12-22):** live and tested end to end on mobile data. OpenRingDetector, the main sender, and Hearth's
status alerts both use it; OpenRingDetector's own ntfy is stopped.

## Your part

Three things, once:

1. **A Cloudflare API token** (dashboard → profile → API Tokens → Create Token → custom): Account → Cloudflare Tunnel →
   Edit; your zone only → DNS → Edit, Zone → Read, Cache Rules → Edit. Put it in `edge/.env` (or the main `.env`) as
   `CLOUDFLARED=<token>`. Both files are mode 600 and git-ignored. Delete the token once the setup is done.
2. **Browser Integrity Check off** for the zone (Security → Settings). It answers the ntfy app with
   "error code: 1010" on mobile data. Bot Fight Mode must be off too. Neither has an API on the free plan.
3. **The ntfy app on the phone** (below).

Everything else is a command.

## What runs

| Part | What it does |
|---|---|
| `ntfy` (v2.39.0, pinned) | Stores and serves the notifications. Nobody can read or send without a sign-in (`deny-all`). Its web page is off. |
| `cloudflared` (2026.12.2, pinned) | Opens an outgoing tunnel to Cloudflare, so `https://ntfy.<your domain>` reaches ntfy. It reads its token from `edge/tunnel_token`, never from the command line. |
| network `homelab_ntfy` | Apps that send alerts join it and post to `http://homelab-ntfy/<topic>`. |
| network `homelab_edge` | Only the tunnel and ntfy. A wrong route in the Cloudflare dashboard can reach ntfy and nothing else. |
| port `127.0.0.1:9570` | Scripts on this machine send through it (`scripts/edge.sh notify`). It is open on this machine only, and still needs a token. |

## Accounts and topics

`scripts/edge.sh init` makes all of them and writes them to `edge/.env` (mode 600, git-ignored). It prints names only.

| Account | Can do | Used by |
|---|---|---|
| `phone` | read every topic `<prefix>-*` | the ntfy app on your phone (password you choose) |
| `pub-ring` | send to `<prefix>-ring` only | OpenRingDetector |
| `pub-hearth` | send to `<prefix>-hearth` only | Hearth's gateway (status alerts) |
| `pub-host` | send to `<prefix>-host` only | scripts on this machine (`scripts/edge.sh notify`) |

`<prefix>` is random, so topic names cannot be guessed. Each app sends with its own token, which can only write to that
app's topics and cannot read anything. Add an app with `scripts/edge.sh add-app <name>`. Replace a leaked token with
`scripts/edge.sh rotate <name>`, and change the phone password with `scripts/edge.sh rotate phone --generate-phone-password`. Then run
`scripts/edge.sh up` again so ntfy picks up the change.

## Who sees what

| Who | Sees | Does not see |
|---|---|---|
| ntfy.sh | a message id for each alert, a hash of the topic address, when and how many, the house's public address | titles, text, pictures, topic names |
| Apple | a "New message" push to the phone | the content |
| Cloudflare | everything that goes through the tunnel: titles, text, pictures, the phone's sign-in (HTTPS ends at Cloudflare) | alerts that apps send inside this server |
| Anyone on the internet | that `ntfy.<your domain>` exists | any topic or message |

iPhones are woken through ntfy.sh. ntfy.sh limits how many wake-ups one address may send per day. Normal use is far
below it. If you ever hit it, add a free ntfy.sh account's token as `NTFY_UPSTREAM_ACCESS_TOKEN` in `edge/.env`.

## Setup

### On the server

```bash
cd /mnt/nvm/repos/run_openwebui
scripts/edge.sh init --domain <your domain> --generate-phone-password --app-env hearth=$PWD/.env
scripts/edge.sh up                  # ntfy
scripts/edge.sh check               # ten lines, every one "pass"; run it once, not in a loop
scripts/edge.sh cloudflare --dry-run
scripts/edge.sh cloudflare          # tunnel "home", route, DNS record, cache rule
scripts/edge.sh up                  # now with the tunnel
scripts/edge.sh status              # "tunnel: connected to Cloudflare"
```

`scripts/edge.sh cloudflare` (Cloudflare's own Python SDK, pinned in `requirements-dev.txt`) creates the remotely managed
tunnel `home` and saves its connector token to `edge/tunnel_token` (mode 600). It routes `ntfy.<domain>` to
`http://homelab-ntfy:80` with a catch-all 404, and adds a cache rule that keeps the zone's other rules. It replaces an
old record for that name only when the record points at another tunnel. It never deletes an old tunnel unless you name
it with `--delete-tunnel <name>`, and only when that tunnel is not healthy. A second run changes nothing.

`--generate-phone-password` writes an easy-to-type password (five groups of four, no `0 o 1 l i`, about 99 bits) to
`edge/phone_password` (mode 600). Read it in an editor. `cat` with `!` in an agent session puts it in the chat.

### On the iPhone

You need the password (`edge/phone_password`) and the topic prefix (`EDGE_TOPIC_PREFIX=` in `edge/.env`, eight
characters; not `edge/.env.example`, whose `0a1b2c3d` is a placeholder). Send the password to yourself (Signal) and
paste it; typed by hand it fails easily.

1. Install **ntfy** from the App Store.
2. **Settings** → **Users** → add: server `https://ntfy.<domain>` (no slash at the end), user `phone` (lowercase),
   the password.
3. **Settings** → **Default server**: the same address.
4. **+** → **Use another server** → the same address → topic `<prefix>-hearth`. Again for `<prefix>-ring` and
   `<prefix>-host`.
5. Allow notifications. Test with Wi-Fi off: `scripts/edge.sh notify "Test" "Hello"` reaches the host topic.

### When the phone says "not authorized"

| Cause | How to tell | Fix |
|---|---|---|
| Topic without the prefix, or a wrong prefix | `scripts/edge.sh logs ntfy` with `NTFY_LOG_LEVEL=debug` shows another topic | the full name, `<prefix>-hearth` |
| Wrong user or password | debug log: `Authentication failed ... 401` | user `phone` lowercase; paste the password |
| Cloudflare blocks the app | the request never reaches ntfy; `curl -A Python-urllib/3.12 https://ntfy.<domain>/v1/health` gives `error code: 1010` | Browser Integrity Check and Bot Fight Mode off |

### The apps

- **Hearth:** `init --app-env hearth=...` wrote `HEARTH_NTFY_URL` and `HEARTH_NTFY_TOKEN` into `.env`. Then
  `scripts/hearth.sh up` adds `compose/hearth-ntfy.yaml`, which puts the gateway on `homelab_ntfy`.
- **OpenRingDetector** (moved 2026-12-22): its api and worker join the external network `homelab_ntfy` (its
  `docker-compose.ntfy-shared.yml`), `scripts/edge.sh app-env --app-env ring=<its .env>` wrote the settings, and its
  own ntfy is stopped.
- **Another app:** `scripts/edge.sh add-app <name> --app-env <name>=<its .env>`. Join its sending container to
  `homelab_ntfy` and send to `http://homelab-ntfy/<prefix>-<name>` with `Authorization: Bearer <token>`. Subscribe to
  the new topic on the phone. The phone's account already covers it.
- **A script on this machine:** `scripts/edge.sh notify "Backup done" "All disks copied." --priority 2`.

## Limits

- ntfy limits each sender address: a burst of about 60 messages, then one every 5 seconds. Apps in containers each
  have their own address, so normal alerts never come near it. Scripts on this machine share one address.
- `check` sends about three messages per app, and each one also goes to ntfy.sh as a wake-up. Do not run it in a loop.

## Rollback

| Part | How |
|---|---|
| An app | Put back the lines saved in its `.env.pre-edge`, then restart the app. |
| The stack | `scripts/edge.sh down`. The data volume stays. Apps log that ntfy cannot be reached, and nothing else breaks. |
| Cloudflare | Delete the `ntfy` route, or the whole tunnel, in the dashboard. Nothing on the router was changed. |
| The tunnel token | Dashboard → the tunnel → refresh the token, then `scripts/edge.sh cloudflare` saves the new one; `scripts/edge.sh up cloudflared`. |

## Sources

- ntfy configuration, access control, behind a proxy, iOS: https://docs.ntfy.sh/config/
- ntfy publishing (title, priority, tags, click, tokens): https://docs.ntfy.sh/publish/
- Create a tunnel with the API: https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel-api/
- Cloudflare Python SDK (5.11.0): https://github.com/cloudflare/cloudflare-python
- Browser Integrity Check: https://developers.cloudflare.com/waf/tools/browser-integrity-check/
- Cache rules: https://developers.cloudflare.com/cache/how-to/cache-rules/create-dashboard/
- Option names checked against `ntfy serve --help` (v2.39.0) and `cloudflared tunnel run --help` (2026.12.2).
