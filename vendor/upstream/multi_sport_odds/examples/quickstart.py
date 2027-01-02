import os
from apify_client import ApifyClient

client = ApifyClient(os.environ["APIFY_TOKEN"])

# maxGames keeps this demo small — remove it to get everything.
run = client.actor("sports-odds-lab/nba-nfl-mlb-nhl-odds").call(run_input={
    "mode": "seasons",
    "leagues": ["NBA"],
    "seasons": ["2024-2025"],
    "maxGames": 5,
})
items = client.dataset(run.default_dataset_id).list_items().items

for g in items:
    print(g["startTime"][:10], g["awayTeam"], "@", g["homeTeam"], g["score"])
