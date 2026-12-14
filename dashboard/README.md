# Dashboard

Local, read-only dashboard for `data/league.db`. It only reads the database, listens on 127.0.0.1, and never calls Riot.

Run these two commands from the project folder:

```
pip install flask
python dashboard/app.py
```

Then open http://127.0.0.1:5000 (the dashboard is the home page; the original landing page is at /about)

Notes
- Riot IDs (name#tag) are shown so you can see who you played with. PUUIDs are never sent to the browser.
- A remake is a game under 5 minutes or an early surrender (the "Exclude remakes" toggle, on by default).
- No augment win rates are computed (Arena / Mayhem).

## Variables page (`/features`)

Implements `docs/new_variables_ideas`. Two steps build its data (both read `data/league.db` read-only and write `data/features.db`):

```
python build_features.py      # derived tables + player_game_features (one row per match, player)
python analyze_features.py    # validation plan, models, your layer, archetypes (about 1 minute)
```

- Timeline variables are measured at minute 10 / 14 and as diffs against the lane opponent.
- The doc's variable list is fitted as written ("as_specified") and again with only features measured by minute 14 ("window14"). The first is far more accurate (AUC about 0.8 for Top and Support) because whole-game features such as objective-costing deaths are results of winning. Only window14 is used for coaching claims.
- Not implemented: role-quest variables (no quest keys in the match JSON), duo flag (not in the data), champion class tags for the scaling archetype, gold spent at first back (item costs are not stored).
