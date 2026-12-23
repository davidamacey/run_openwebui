# Phone alerts for every app (hearth-edge)

One ntfy server for the whole house. Any app on this server can send it a notification, and the ntfy app on your phone
shows it, at home or away. A Cloudflare tunnel carries the phone's traffic in. Nothing on the router is opened.

It runs as its own small compose project, `hearth-edge` (`edge/compose.yaml`), so stopping Hearth or its models never
stops alerts. The design and its reasons are in OpenRingDetector's `docs/design/remote_push_plan.md`.

## Your to-do list

Nothing is live until you do these. Each step says what you should see; stop at the first one that differs and ask.

| # | Do | You should see |
|---|---|---|
| 1 | At `dash.cloudflare.com`, find the domain you will use | its status is **Active** |
| 2 | `scripts/edge.sh init --app-env hearth=.env --app-env ring=<OpenRingDetector .env path>` | `wrote .env (phone user and apps: ring, hearth, host)`, the three topic names (write them down), and `wrote ... to` once per app. No token or password is printed. |
| 3 | `ls -l edge/.env` | `-rw-------` (only you can read it) |
| 4 | `scripts/edge.sh up` | `only ntfy starts`, then `Container hearth-edge-ntfy-1 Healthy` |
| 5 | `scripts/edge.sh check` | ten lines, every one starting with `pass`. Run it once, not in a loop. |
| 6a | If `ntfy.<your domain>` was used before (an older tunnel): clear the old name first (Setup, part 2, "Used the name before?") | no DNS record named `ntfy` left; any old tunnel shows **Inactive** or is deleted |
| 6 | Cloudflare: create the tunnel `home`, copy its token (Setup, part 2, steps 1-2) | a page with an install command; you did not run it |
| 7 | Save the token at the hidden prompt, then `scripts/edge.sh up` | `Container hearth-edge-cloudflared-1 Healthy` |
| 8 | `scripts/edge.sh status` | `tunnel: connected to Cloudflare`; the dashboard shows the tunnel **Healthy** |
| 9 | Add the route `ntfy.<your domain>` → `http://homelab-ntfy:80`, Access off (part 2, step 5) | the route is listed on the tunnel's **Routes** tab |
| 10 | Add the cache rule and turn Bot Fight Mode off (part 2, steps 6-7) | the rule "ntfy no cache" is listed as active |
| 11 | On the phone, Wi-Fi off, open `https://ntfy.<your domain>/v1/health` | `{"healthy":true}` |
| 12 | On the phone, Wi-Fi off, open `https://ntfy.<your domain>/` | an error or empty page (the web app is off, as intended) |
| 13 | ntfy app: server, `phone` user, the three topics (part 3) | the three topics are listed, with no error |
| 14 | `scripts/edge.sh check --to-phone`, phone on mobile data | three notifications, one per topic |
| 15 | `scripts/edge.sh notify "Hello" "From the server"` | one notification on the host topic |
| 16 | `scripts/hearth.sh up`, then `docker stop hearth-searxng`; wait 3 minutes; `docker start hearth-searxng` | "Web search (SearXNG) is down", then "... is back", on the hearth topic |
| 17 | Tell the ring agent the stack is live | it switches OpenRingDetector over; a camera alert arrives on the ring topic |

If step 5 or 14 fails, `scripts/edge.sh logs ntfy` shows why. If step 8 fails, `scripts/edge.sh logs cloudflared`.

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
`scripts/edge.sh rotate <name>`, and change the phone password with `scripts/edge.sh rotate phone`. Then run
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

### 1. On the server (about 2 minutes)

```bash
cd /mnt/nvm/repos/run_openwebui
scripts/edge.sh init --app-env hearth=.env --app-env ring=<OpenRingDetector .env path>
scripts/edge.sh up        # ntfy only, until the tunnel token exists
scripts/edge.sh check     # every line must say pass
```

`init` asks for your domain and a password for the phone. It writes each app's address and token into that app's own
`.env`, and keeps the replaced lines in `<file>.pre-edge` (mode 600) for rollback.

### 2. In the Cloudflare dashboard (about 10 minutes)

Your domain must show **Active** at `dash.cloudflare.com`.

**Used the name before?** If an older tunnel served `ntfy.<your domain>`, clear it before step 5. Otherwise Cloudflare
refuses the new route ("a record with that host already exists"), or the name keeps pointing at the dead tunnel.

- **Networking** → **Tunnels**: open the old tunnel. If it shows **Healthy**, a connector still runs on some machine:
  stop it there first. On its **Routes** tab (older menus: **Public Hostname**), delete the `ntfy` route.
- On your domain, **DNS** → **Records**: if a record named `ntfy` is still there (usually a CNAME ending in
  `cfargotunnel.com`), delete it. The new route creates a fresh one.
- Delete the old tunnel itself once nothing uses it. You do not need it.

1. **Networking** → **Tunnels** → **Create a tunnel** → **Cloudflared**. Name it `home` → **Create Tunnel**.
2. The next page shows an install command with a long token after `--token`. Copy only the token. Do not run the command.
3. On the server, paste it at a hidden prompt:

   ```bash
   cd /mnt/nvm/repos/run_openwebui
   (umask 077; read -rs -p 'tunnel token: ' t; printf '%s' "$t" > edge/tunnel_token); echo
   scripts/edge.sh up
   scripts/edge.sh status    # "tunnel: connected to Cloudflare"
   ```

4. Back in the dashboard the tunnel shows a connector. Press **Continue**.
5. On the tunnel, open the **Routes** tab → **Add route** → **Published application**. Subdomain `ntfy`, your domain,
   path empty, **Service URL** `http://homelab-ntfy:80`. Leave **Protect with Access** off: the phone app cannot pass
   it. Save.
6. On your domain: **Caching** → **Cache Rules** → **Create rule**. Name it "ntfy no cache". **Custom filter
   expression**: Hostname equals `ntfy.<your domain>`. **Then**: **Bypass cache**. **Deploy**. Without this rule,
   pictures in alerts could stay in Cloudflare's cache.
7. On your domain: **Security** → **Bots**. Turn **Bot Fight Mode** off if it is on, because it blocks the ntfy app.

Check from the phone's browser on mobile data: `https://ntfy.<your domain>/v1/health` shows `{"healthy":true}`.

### 3. On the iPhone (about 3 minutes)

1. Install or update **ntfy** from the App Store.
2. **Settings** → **Default server**: `https://ntfy.<your domain>`, with no slash at the end.
3. **Settings** → **Users** → add: server `https://ntfy.<your domain>`, user `phone`, your password.
4. **+** → subscribe to each topic `init` printed: `<prefix>-ring`, `<prefix>-hearth`, `<prefix>-host`.
5. Allow notifications.
6. On the server: `scripts/edge.sh check --to-phone`. With Wi-Fi off, the phone shows one test message per topic.

### 4. The apps

- **Hearth:** `init` wrote `HEARTH_NTFY_URL` and `HEARTH_NTFY_TOKEN` into `.env`. Then `scripts/hearth.sh up` adds
  `compose/hearth-ntfy.yaml`, which puts the gateway on `homelab_ntfy`.
- **OpenRingDetector:** its agent switches it to the shared ntfy (its plan, section 4.4). Its own ntfy stays until a
  real camera alert has reached the phone.
- **Another app:** `scripts/edge.sh add-app <name> --app-env <name>=<its .env>`. Join its sending container to the
  external network `homelab_ntfy` and send to `http://homelab-ntfy/<prefix>-<name>` with
  `Authorization: Bearer <token>`. Then subscribe to the new topic on the phone. The phone's account already covers it.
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
| The tunnel token | Dashboard → the tunnel → refresh the token. Write the new one to `edge/tunnel_token`, then `scripts/edge.sh up cloudflared`. |

## Sources

- ntfy configuration, access control, behind a proxy, iOS: https://docs.ntfy.sh/config/
- ntfy publishing (title, priority, tags, click, tokens): https://docs.ntfy.sh/publish/
- Create a tunnel in the dashboard: https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel/
- Cache rules: https://developers.cloudflare.com/cache/how-to/cache-rules/create-dashboard/
- Option names checked against `ntfy serve --help` (v2.39.0) and `cloudflared tunnel run --help` (2026.12.2).
