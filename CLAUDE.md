# Coach of Legends - setup and run guide (macOS)

League of Legends analytics dashboard. Flask app (`dashboard/app.py`) plus a Python
`classifier/` package. Developed on Windows; this file explains how to run it on a Mac.

## The plan (read this first)

- The real, main database lives on the Windows PC only. Never push `data/` to GitHub.
- The Mac works from a **frozen copy** of the data (`coach-data.zip`) and a **branch**, for
  cosmetic and tweaking work only (HTML, CSS, JS, wording).
- Mac workflow: clone, `git checkout -b mac-tweaks`, unzip the data into the repo, run the dashboard,
  commit and push the branch. Merge it into `main` on the PC after `git pull`. Only code moves
  through git; the data never moves back.
- On the Mac, do NOT run `build_features.py`, `build_all_players.py` or `riot_ingest.py`. They
  write data that would never reach the PC. `python -m classifier.run_all <account> --force` is
  safe (it only rewrites the cache).

## 1. Get the code

```
git clone https://github.com/Aaronduo7536/Coach-of-Legends.git
cd Coach-of-Legends
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Use `python3` / `pip3` outside the venv. Inside the venv, `python` works. Python 3.10+ is fine
(built on 3.12).

## 2. Copy the data (NOT in git)

`data/` and `.env` are gitignored, so a fresh clone has neither. Copy them from the Windows PC
(AirDrop, USB drive, or a cloud drive; zip the folder first). Put them in the repo root.

Minimum for the dashboard to run:

| Path | Size | Needed for |
|---|---|---|
| `data/league.db` | 1.1 GB | Required. The app refuses to start without it. |
| `data/features/*.db` | 80 MB | One feature DB per tracked account (Overview page). |
| `data/features.db` | 10 MB | Variables page (`/features`). |
| `data/classifier.db` | 0.5 MB | Cache. Safe to skip, it rebuilds itself. |

Not needed just to view the dashboard: `data/matches` (47 MB), `data/timelines` (465 MB),
`data/players` (220 KB, the account list), logs. Only copy these if you want to re-ingest or
rebuild features on the Mac. `data/players` is tiny, so copy it anyway.

`.env` holds the Riot key as `LOL_API=...`. Only `riot_ingest.py` uses it, so skip it unless
you will pull new games.

## 3. Run

```
source .venv/bin/activate
python dashboard/app.py
```

Open http://127.0.0.1:5000. Pages: Overview (`/`), Stats (`/games`), Variables (`/features`).
Press Ctrl+F5 after code changes (static JS is cached by the browser).

### macOS gotcha: port 5000 is taken by AirPlay
On macOS Monterey and later, "AirPlay Receiver" listens on port 5000 and the browser will show
a 403 or a blank page from Apple instead of this app. Fix one of these:
- System Settings > General > AirDrop & Handoff > turn off **AirPlay Receiver**, or
- change the port in the last lines of `dashboard/app.py` (`app.run(... port=5000 ...)`) to
  `5001`, and open http://127.0.0.1:5001. Do not commit that change unless you want it on Windows too.

## 4. Rebuild things (only if needed)

```
python -m classifier.run_all <account_folder> --force            # rebuild one account's Overview payload
python -m classifier.run_all <account_folder> --force --verbose  # also prints z per role, agreement, tier, score
python build_all_players.py [folder ...]                         # rebuild feature DBs (needs data/league.db + data/players)
python riot_ingest.py                                            # pull new games from Riot (needs .env key)
```

Account folders are the names under `data/players/` (for example `Elder-Andre_jesus`).
The payload cache (`data/classifier.db`) is keyed on the data build and the newest mtime of the
classifier code, so editing any `classifier/*.py` file invalidates it automatically.

## 5. Tests

```
python -m unittest discover -s tests -t .
```

Expect everything to pass (56 tests). Some real-data tests need `data/features/*.db`.

## 6. Code map

- `classifier/general.py` - cross-role math: per-feature z against same-role players, agreement,
  Cohen's d, bootstrap confidence, role exceptions.
- `classifier/takeaways.py` - fills the fixed Takeaways slots (2 general pros, 2 general cons,
  up to 3 role pros, up to 3 role cons); tiers confirmed > likely > relative.
- `classifier/takeaway_text.py` - wording and badges.
- `classifier/modules/duels.py`, `profile.py` - duel selection/execution and role profile cards.
- `classifier/run_all.py` - builds and caches the per-player payload.
- `dashboard/app.py`, `dashboard/templates/`, `dashboard/static/classifier.js` - the web UI.
- `build_features.py`, `analyze_features.py`, `build_all_players.py` - feature building.

## 7. Conventions

- Plain code style: explicit loops and if/else, no comprehensions or one-liners.
- Takeaways must never use game-window features or style traits; vision is display-only.
- The dashboard only reads `data/league.db` (opened read-only) and listens on 127.0.0.1.
- Keep the Riot key and player data private. Never commit `.env` or `data/`.
