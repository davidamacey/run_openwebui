# Hearth docs site

Docusaurus 3 site (npm only; Node version in `.nvmrc`). Published at `https://davidamacey.github.io/run_openwebui/`.

```bash
cd docs-site
npm ci
npm start            # live-reloading dev server
npm run typecheck
npm run build        # fails on a broken link or anchor
```

The framework (theme, components, config shape) is shared with sibling projects. Project values live in `site.config.ts`, `src/data/*.json`, `docs/**` and `static/img/**`. A page that is not listed in `sidebars.ts` has no navigation entry.

`.github/workflows/docs.yml` builds the site on every pull request that touches it and publishes to GitHub Pages only on a push to `main`. One-time owner setup: repository Settings > Pages > Source: "GitHub Actions".

The facts on these pages come from the code and from `../docs/`. When a setting, command, route or tool changes, change the page in the same commit.

## npm audit: what stays and why

`npm audit fix` (no `--force`) is applied; it took 38 findings (13 high) to 33 (11 high) on 2026-12-22, within Docusaurus 3.10.2, the newest 3.x release then. The 33 that stay are three packages and everything that depends on them:

| Package (advisories) | Fixed in | Why it stays |
|---|---|---|
| `css-what` (moderate) | 8.1.0 | `css-select` 4 and 5 and `svgo` 3, used by Docusaurus, require `css-what` 6 |
| `domutils` (high) | 4.x | `cheerio`, `htmlparser2` 6 and 8 and `css-select` 4 and 5 require `domutils` 2 or 3 |
| `parse5` 7 (high) | 8.1.1 | `cheerio` requires `parse5` 7, also in its newest release |

The advisories are about denial of service or injection through crafted HTML, CSS or selectors. These packages run while the site is built, on the pages in this repository; the published site is static files. Overriding a dependency across a major version would replace an API its parent was not written for. Check again when Docusaurus releases (`npm outdated`, then `npm audit`).

## Screenshots wanted

Put each file in `static/img/screenshots/` under the name below. Until it exists, the page shows a "Screenshot pending" box.

**Use test accounts and sample data only.** No real names, faces, chats, recordings, camera pictures, addresses, network addresses or keys. Look at every image before committing it: this repository is public. Keep each file small (aim under 500 KB).

In place (2026-12-23, test accounts and sample data, each checked by eye): `chat-document.png`, `web-search.png`, `memory.png`, `models-panel.png`, `tools-tab.png`, `kids-account.png`.

| File | What to show | Used on |
|---|---|---|
| `chat-home.png` | Phone-sized view: the Hearth assistant with its suggestion prompts | landing page |
| `chat-image.png` | A chat that asked for a picture, with the picture in the reply | landing page |
| `gallery.png` | Library > Media with pictures, videos and audio | landing page, Open WebUI changes |
| `models-panel.png` | Library > Models with the connection chips at the top | landing page, Running it |
| `chat-video.png` | A short generated video in a chat | First run |
| `chat-document.png` | A summary of an attached sample document | Chat and models |
| `media-detail.png` | One gallery item's detail view (prompt, model, time taken) | Images and video |
| `progress-bar.png` | The loading status line with its moving bar | Images and video |
| `speech-player.png` | Spoken audio playing in a chat | Speech and recordings |
| `recordings.png` | A sample recording being cleaned | Speech and recordings |
| `tools-tab.png` | Library > Tools with status chips | Chat tools |
| `photos-tool.png` | A numbered thumbnail grid from a public sample photo library | Photos |
| `transcripts-tool.png` | Numbered results with links from sample recordings | Transcripts |
| `camera-tool.png` | A camera event made of sample data, never a real camera picture | Home camera |
| `web-search.png` | A reply with web sources | Web search |
| `memory.png` | Settings > Personalization > Memory with sample entries | Memory |
| `ntfy-alert.png` | A phone notification "... is down" (no server address visible) | Status alerts |
| `hearth-build.png` | An approval request in a Hearth Build chat | Hearth Build |
| `kids-account.png` | A Kids test account's model list | Accounts and safety |
| `admin-groups.png` | Admin Panel > Users > Groups with test accounts | Accounts and safety |
