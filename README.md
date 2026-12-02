# review-queue

A small web app for reviewing open items from a notes tree, plus a list of blockers that bots post in. One tap clears an item, turns it into a task, or sends a short answer.

I'm a technical seller, not a full-time engineer. I built this so I can clear a morning queue from a phone or a browser, without giving the page write access to my notes. The app is real. This copy is sanitized. It holds no live items and no secrets.

## How it works

- The container mounts a notes tree **read-only** at `/vault`. It parses `## Needs your call` sections under configured folders (by default `notes/work` and `notes/personal`). It never writes the notes.
- An item is closed when a sub-bullet matches a known resolution marker, such as `Owner confirmed` or `Resolved by assistant`. It stays open if it says `Waiting on Owner` or has no closing marker.
- Bot items arrive through `POST /api/sync`, protected by a bearer token. They live in `/data/waiting.json`, which is created at run time and is gitignored.
- Clicks go to `POST /api/actions`. The server hides the item in `/data/pending.json` and POSTs a JSON payload to your webhook. The body is signed with `X-Review-Queue-Signature: t=<unix_seconds>,v1=<hex HMAC-SHA256 of "{t}.{raw_json_body}">`. The webhook URL and the signing key never go to the browser.
- Put an access policy at the edge in front of the UI if it will be on the internet. Leave the webhook signing and the sync token in the app, not in the page.

## HTTP

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/health` | none | `{ "ok": true }` for a LAN probe |
| GET | `/api/items` | edge access policy | Open note items plus the bot list |
| POST | `/api/sync` | `Authorization: Bearer $REVIEW_SYNC_TOKEN` | Replace `data/waiting.json` |
| POST | `/api/actions` | edge access policy | Clear, make a task, or answer |

## Run it

```bash
cp .env.example .env
# Fill APP_BIND_IP, VAULT_HOST_PATH, WEBHOOK_URL, WEBHOOK_SENDER_KEY and REVIEW_SYNC_TOKEN.
mkdir -p data
docker compose up -d --build
curl -sS http://127.0.0.1:8080/health
```

The image is digest-pinned `python:3.11.15-slim`. No `:latest`.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The fixture in `tests/fixtures/sample.md` is a made-up note. It is not from a real queue.

## Licence

MIT. See [LICENSE](LICENSE).
