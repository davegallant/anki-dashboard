# Anki Dashboard

Review, edit and manage your Anki decks in the browser, on top of an [Anki sync server](https://docs.ankiweb.net/sync-server.html): yours, or the built-in one.
Sign in with a sync server account to see your decks like Anki's main screen,
review them with Anki's own scheduler, and manage them. Everything goes
through the sync server, so desktop Anki and AnkiDroid see the same progress.

![Signing in, reviewing the Kaishi 1.5k deck, Browse, Stats, Settings and the dark theme](docs/demo.gif)

The Japanese cards shown are from [Kaishi 1.5k](https://github.com/donkuri/kaishi), with
illustrations by [Irasutoya](https://www.irasutoya.com/).

This is an unofficial project, not affiliated with or endorsed by Anki or AnkiWeb.

- **Decks:** every deck with cards, with Anki's New / Learn / Due counts,
  and how much you studied today. Subdecks fold away, as in desktop Anki.
- **Review:** Show answer (Space), then Again / Hard / Good / Easy (1–4).
  Undo (Ctrl+Z) takes back the last answer and R replays the audio.
  The ⋯ menu buries (-), suspends (@), flags, reschedules or resets the card,
  buries (=) or suspends (!) its whole note, marks the note (*), and edits its
  fields and tags with a live preview (E); those can be undone too. It also shows card info with the review history (I), and opens the
  deck in Browse, in a new tab (B).
  Cards use the deck's own templates, styling, media and scripts, and
  type-in-the-answer fields, MathJax formulas, image occlusion and
  text-to-speech work like in Anki. Deck scripts run in an isolated
  frame that can't reach your account or send data anywhere; scripts that call
  desktop- or AnkiDroid-only APIs won't work. When today's new cards are
  used up, "Add 10 more new cards today" raises Anki's "Today only" limit.
  Custom study reviews ahead, goes over forgotten cards or crams by tag.
  Audio plays by itself unless the deck's options say not to.
- **Browse:** find cards with Anki's search (`tag:verb`, `is:due`), look at both
  sides, edit their notes and suspend them. Select several to suspend, flag, tag,
  move or delete them together, with undo. Adding notes stays in desktop Anki.
- **Stats:** reviews and upcoming cards over a month or year, a calendar, retention,
  answer buttons, hours, intervals and ease or FSRS memory, for everything or one deck.
- **Settings:** add a shared deck from a direct `.apkg` link (such as a GitHub
  release download) or an uploaded file; create, rename, export,
  hide or delete a deck; rebuild or empty a filtered one.
  Added decks import in the background and sync, media included. Links to private
  or internal addresses are refused.
- **Deck options:** each deck's Options in Settings, laid out like desktop Anki's:
  daily limits, new cards, lapses, display order, FSRS and burying, with
  presets to make, copy and rename. Optimize fits FSRS to your reviews.
  Deleting presets stays in desktop Anki, because it forces a full sync.
- **Reminders (optional):** a daily message listing each deck with
  cards due, through [Apprise](https://github.com/caronc/apprise): ntfy, Gotify,
  Discord, Telegram, email and many more.
- Light, dark and auto themes, and it installs to a phone's home screen as an
  app (online only).

## Why this one

It adds a browser to your sync server, or brings one along, and stays small.

- **No new accounts.** Sign in with your sync server username and password.
  Everyone on the server gets their own decks, with no users to set up here.
- **Your sync server stays in charge.** This is one more Anki client, next to
  desktop Anki and AnkiDroid.
- **No sync server yet? It has one.** Anki's own official server can run inside the
  container, on the same address as the website.
- **Daily reminders.** One message at the times you choose, listing the decks with
  cards due, through any service Apprise supports.
- **Shared decks by link.** Paste a direct `.apkg` link and it imports in the
  background, then syncs to your other devices.
- **Little to run.** One container, a handful of Python dependencies, and no
  database server or frontend build.

Other self-hosted projects cover more of Anki, and may suit you better:

| | Syncs with | Accounts | Reminders | Card search | Stats |
|---|---|---|---|---|---|
| **Anki Dashboard** | your sync server or the built-in official one | your sync server's | daily, via Apprise | yes | yes |
| [AnkiBase](https://github.com/Macro002/AnkiBase) | AnkiWeb, your sync server or its own | its own, multi-user | not documented | yes | yes |
| [Cardly](https://github.com/cardly-anki/cardly) | is a sync server itself | its own, multi-user | not documented | yes | yes |
| [Better Anki Web](https://github.com/0liverKot/Better-Anki-Web) | AnkiWeb or your sync server | one password | not documented | yes | no |
| [ankiweb](https://github.com/aitsc/ankiweb) | nothing, by design | one optional password | webhook when a deck's counts change | yes | yes |

Pick AnkiBase for offline apps, AI stories and Quizlet sets, Cardly for a
template editor and FSRS optimizer, Better Anki Web for adding and editing
cards, or ankiweb for the AnkiConnect API. Compared in December 2026 from each
project's own documentation; corrections are welcome.

## Run it

If you have a sync server, point the app at it:

```bash
docker run -p 8000:8000 -v anki-dashboard:/data \
  -e ANKI_DASHBOARD_SECRET_KEY="$(python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')" \
  -e ANKI_DASHBOARD_SYNC_ENDPOINT=https://sync.example.com/ \
  ghcr.io/davegallant/anki-dashboard:latest
```

If you don't, replace the `ANKI_DASHBOARD_SYNC_ENDPOINT` line with the accounts you
want, and use the [built-in sync server](#built-in-sync-server):

```bash
  -e ANKI_DASHBOARD_SYNC_USERS="dave:password ann:password2" \
```

Away from `localhost`, sign-in needs HTTPS in front of the app; to try it over plain HTTP, add
`-e ANKI_DASHBOARD_SECURE_COOKIES=0`.

Keep the secret key stable: it encrypts stored sync keys and signs session
cookies. The app runs one worker and keeps each account's collection open, so
run a single replica. Each account's collection and media live under
`/data/profiles/<user>/`.

| Env | Default | Meaning |
|---|---|---|
| `ANKI_DASHBOARD_SECRET_KEY` | required | Fernet key |
| `ANKI_DASHBOARD_SYNC_ENDPOINT` | `http://127.0.0.1:27701/` | your sync server's URL, with trailing slash |
| `ANKI_DASHBOARD_SYNC_USERS` | unset | turns on the built-in sync server: `user:password` pairs separated by spaces. Set this or the endpoint, not both |
| `ANKI_DASHBOARD_DATA` | `/data` in the image | accounts, collections and synced media |
| `ANKI_DASHBOARD_SECURE_COOKIES` | `1` in the image | set `0` only for plain-HTTP testing |
| `ANKI_DASHBOARD_PORT` | `8000` | port to listen on |
| `ANKI_DASHBOARD_IMPORT_MAX_MB` | `500` | largest deck file Settings accepts |
| `ANKI_DASHBOARD_MEDIA_DIR` | unset | Anki media folder used when an account has no synced media (local development) |

### Built-in sync server

`ANKI_DASHBOARD_SYNC_USERS` runs Anki's [official sync server](https://docs.ankiweb.net/sync-server.html)
inside the container. In desktop Anki (Preferences → Syncing) and AnkiDroid, set the
self-hosted sync server to the website's own address, such as `https://anki.example.com/`,
and sign in with the same username and password.

- **Data** is in `/data/sync`, so backing up `/data` covers everything. Stop the container
  first, and back up before you upgrade: an older version may not open newer data.
- **Hashed passwords** keep the real ones out of your configuration. This prints one to use
  in place of a password; hash all of them or none. A password with spaces has to be hashed. Quote it in a shell, and write each `$`
  as `$$` in a Compose file.

  ```bash
  docker run --rm -it ghcr.io/davegallant/anki-dashboard:latest python -m server.hashpw
  ```
- **Changing a password**, or hashing it, means signing in again on every device.
- **Behind a reverse proxy**, let `/sync/` and `/msync/` past any extra login page, and
  allow large uploads. The server itself takes up to 100 MB per upload; raise that with
  `MAX_SYNC_PAYLOAD_MEGS`. Uploads pass through `/tmp`, so it needs that much room.

To move from another official sync server, sync every device, stop the old server, and copy
its data folder (`SYNC_BASE`, `~/.syncserver` by default) to `/data/sync`, readable and
writable by user 1000. Keep the usernames and passwords, then change the address on each device.

Reminders are off unless the first two are set. At each reminder time the
app syncs each listed account and sends one message listing every top-level
deck with cards due, as Anki's deck list counts them. Nothing is sent when
nothing is due.

| Env | Default | Meaning |
|---|---|---|
| `ANKI_DASHBOARD_NOTIFY_URLS` | unset | [Apprise addresses](https://github.com/caronc/apprise/wiki), separated by commas or spaces, e.g. `ntfy://my-topic` or `gotifys://gotify.example.com/<token>`. They can hold passwords, so treat this as a secret |
| `ANKI_DASHBOARD_REMIND_USERS` | unset | comma-separated accounts (each must have signed in once) |
| `ANKI_DASHBOARD_REMIND_AT` | `18:00` | comma-separated times, e.g. `08:00,18:00` |
| `ANKI_DASHBOARD_TZ` | `UTC` | your time zone, e.g. `America/Toronto`: when Anki's day rolls over (4 AM) and the reminder times |
| `ANKI_DASHBOARD_PUBLIC_URL` | unset | link to this app, added to each reminder. With Gotify, tapping the notification opens it too |

## Development

Needs [uv](https://docs.astral.sh/uv/) and [just](https://just.systems).

```bash
just dev    # local sync server + app on http://localhost:8000; sign in as dev / pw
just test   # uv run pytest
just test-browser  # the pages in headless Chromium
just demo   # re-record docs/demo.gif from demo decks (needs ffmpeg; downloads Kaishi 1.5k)
```

`just dev` takes `ANKI_DASHBOARD_DEV_USERS` (space-separated `user:password`
pairs), `ANKI_DASHBOARD_PORT`, `ANKI_DASHBOARD_SYNC_PORT` and
`ANKI_DASHBOARD_ANKI_PROFILE` (a desktop Anki profile folder whose media is
served for cards).

Pushes to `main` that touch `server/` or `scripts/demo.py` re-record
`docs/demo.gif` in CI and commit it when it changes. Pushes to `main` also run the tests and publish `ghcr.io/davegallant/anki-dashboard`
tagged `latest` and with the commit SHA.

The `anki` version in `pyproject.toml` is also the built-in sync server's version. Upgrading
it is at least a minor release here. The page footer shows both versions.

## License

MIT, see [LICENSE](LICENSE). The app uses Anki's Python library
([`anki`](https://pypi.org/project/anki/)), which is AGPL-3.0-or-later, so the
published image, which bundles it, is distributed under the AGPL's terms too.
[MathJax](https://www.mathjax.org) in `server/static/mathjax` is under the
Apache License 2.0.
