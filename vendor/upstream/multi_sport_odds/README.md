# NBA, NFL, MLB & NHL Betting Odds: Historical & Closing Lines

**[▶ Run it on Apify](https://apify.com/sports-odds-lab/nba-nfl-mlb-nhl-odds)** · [API docs](https://apify.com/sports-odds-lab/nba-nfl-mlb-nhl-odds/api) · [Input schema](schemas/input_schema.json) · [Output schema](schemas/dataset_schema.json) · [Changelog](CHANGELOG.md)

![Sample output: NBA 2024/25 with fair moneylines, spread and total at the open and the close](assets/preview.png)

Get **NBA, NFL, MLB and NHL odds — and every other basketball, American football, ice hockey and baseball league** — with the **opening and closing line of up to 42 bookmakers**, including **DraftKings, FanDuel, BetMGM, Fanatics** and bet365: **moneyline, spread (point spread, run line, puck line), total and 3-way**, a **no-vig market consensus**, the **main lines at the open and at the close**, **line movement**, final and period-by-period **scores** and **team box-score statistics**. One clean row per game, ready for a spreadsheet, a database or a model.

**Two modes:**
- **Recent games** — every league of the chosen sports, from 7 days back to 7 days ahead (upcoming games with current prices)
- **Full seasons** — complete seasons of the leagues you choose, with **odds history back to 2009**: regular season, play-offs, play-in, wild card, bowls

Most odds scrapers give you today's lines from a handful of US books. This Actor gives you the **history** — opening and closing lines season after season — the data you need to build and backtest betting models or to measure closing line value.

## Quick start

Create a free [Apify account](https://apify.com/), copy your API token from [Console → Settings → Integrations](https://console.apify.com/settings/integrations) and export it:

```bash
export APIFY_TOKEN="<your Apify API token>"
```

### Python

```bash
pip install -U apify-client   # version 3 or newer
```

```python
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
```

Full script: [examples/quickstart.py](examples/quickstart.py).

### JavaScript / Node.js

```bash
npm install apify-client
```

```javascript
import { ApifyClient } from 'apify-client';

const client = new ApifyClient({ token: process.env.APIFY_TOKEN });

// maxGames keeps this demo small — remove it to get everything.
const run = await client.actor('sports-odds-lab/nba-nfl-mlb-nhl-odds').call({
  mode: 'seasons',
  leagues: ['NBA'],
  seasons: ['2024-2025'],
  maxGames: 5,
});
const { items } = await client.dataset(run.defaultDatasetId).listItems();

for (const g of items) {
  console.log(g.startTime.slice(0, 10), g.awayTeam, '@', g.homeTeam, g.score);
}
```

Save it as `quickstart.mjs` (ES modules) — full script: [examples/quickstart.mjs](examples/quickstart.mjs).

### cURL

```bash
curl -s -X POST "https://api.apify.com/v2/acts/sports-odds-lab~nba-nfl-mlb-nhl-odds/run-sync-get-dataset-items" \
  -H "Authorization: Bearer $APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d @examples/input.json
```

`run-sync-get-dataset-items` waits for the run (up to 5 minutes). For long runs start the Actor asynchronously and poll it — see the [Apify API docs](https://docs.apify.com/api/v2).

### AI agents (MCP)

Expose the Actor as a tool to any MCP client (Claude, Cursor, VS Code…) through the [Apify MCP server](https://docs.apify.com/platform/integrations/mcp):

```json
{
  "mcpServers": {
    "nba-nfl-mlb-nhl-odds": {
      "url": "https://mcp.apify.com?tools=sports-odds-lab/nba-nfl-mlb-nhl-odds"
    }
  }
}
```

Sign in with your Apify account when the client asks; the agent then calls the Actor with the same input fields as above.

## What you get for each game

- **Game**: start time (UTC), sport, country, league, stage and **season type** (regular / postseason / preseason / all-star), round, home and away team, Flashscore IDs and link
- **Result**: status, final score (overtime included; a hockey shoot-out counts as one goal for the winner, as in the official result), **regulation score**, score after overtime, shoot-out, **periods** (quarters, periods or innings), overtime / extra-innings flag, winner, regulation result (for 3-way bets)
- **Odds per bookmaker** — opening price and latest price; once a game has started the latest price is the **closing line**:
  - **Moneyline** (including overtime) with the bookmaker margin
  - **Spread** — each bookmaker's own main line at the close, or every alternate line
  - **Total** — each bookmaker's own main line at the close, or every alternate line
  - **3-way** on regulation time *(optional)*
- **Market consensus** (median across bookmaker brands, margin removed):
  - fair moneyline odds and win probability at the open and at the close, **line movement** in percentage points
  - the **main spread and total at the open and at the close** (voted across bookmakers) with their fair prices
  - best available prices, median moneyline margin
- **Team statistics** *(where available)*: field goals, 3-pointers, rebounds, assists, turnovers; shots, power plays, faceoffs, hits; hits, errors, home runs; yards, first downs, turnovers …
- **Odds format**: decimal or **American** (`-110`, `+150`)

## Historical odds: full seasons back to 2009

| League and season | Bookmakers per game (moneyline) |
|---|---|
| NBA 2009/10 – 2012/13 | 6 |
| NFL 2011/12 · NHL 2012/13 | 8–9 |
| MLB 2014 | 7 |
| NBA · NFL · NHL 2019/20 · MLB 2019 | 9–11 |
| NBA · NFL · NHL 2024/25 · MLB 2024 | 17–22 |
| Current season (e.g. MLB 2026) | 30+ listings |

Spreads and totals are quoted by fewer books than the moneyline (roughly half to two thirds as many). A full season comes complete: e.g. **2,473 MLB games in 2024**, **1,386 NBA games in 2024/25** (preseason and all-star games are skipped unless you ask for them).

**About line-moving books:** US books move the line and keep the price at -110. Only the line still quoted at the close counts as that book's closing line; the opening main line is the one the market started from.

## Leagues

Everything Flashscore covers for these four sports — the **NBA, WNBA, NCAA, EuroLeague** and hundreds of basketball leagues; the **NFL, NCAA, CFL**; the **NHL, KHL, AHL, SHL, Liiga, DEL**; **MLB, NPB, KBO, CPBL** and more. In *Full seasons* mode use the short names `NBA`, `NFL`, `MLB`, `NHL`, `WNBA`, `NCAAB`, `NCAAF`, `EuroLeague`, `KHL`, `AHL`, `CFL`, `NPB`, `KBO`, or `Sport: Country: League` as shown on Flashscore (`Basketball: Spain: ACB`, `Hockey: Sweden: SHL`), or paste the league's Flashscore URL.

## Use cases

- **Build and backtest models** — closing-line probabilities are the most efficient price the market produces
- **Closing Line Value (CLV)** — compare the price you bet with the consensus close
- **Line movement** — find games where the spread or total moved between open and close
- **Line shopping history** — see which book offered the best price, game after game
- **Your own odds database** — schedule a daily run of recent games and keep appending

## Using the Apify Console (no code)

1. Choose *Recent games* (sports, days back/ahead) or *Full seasons* (leagues and seasons).
2. Pick the markets and the odds format.
3. Click **Start**. 30 recent games take about half a minute; a full NBA season (1,314 games with the play-offs) about 18 minutes. For many leagues and seasons, raise the run timeout (the default is 6 hours).
4. Download the results as JSON, CSV or Excel, or read them through the Apify API.

## Ready-made examples

One click, preconfigured — open, press **Start**, adjust if you like:

- [NBA odds history: moneyline, spread and total](https://apify.com/sports-odds-lab/nba-nfl-mlb-nhl-odds/examples/nba-odds-history)
- [NFL closing lines](https://apify.com/sports-odds-lab/nba-nfl-mlb-nhl-odds/examples/nfl-closing-lines-history)
- [MLB odds history](https://apify.com/sports-odds-lab/nba-nfl-mlb-nhl-odds/examples/mlb-odds-history)
- [NHL odds history](https://apify.com/sports-odds-lab/nba-nfl-mlb-nhl-odds/examples/nhl-odds-history)
- [Tonight's NBA, NFL, MLB and NHL odds](https://apify.com/sports-odds-lab/nba-nfl-mlb-nhl-odds/examples/tonights-odds-nba-nfl-mlb-nhl)
- [College football (NCAAF) odds history](https://apify.com/sports-odds-lab/nba-nfl-mlb-nhl-odds/examples/ncaa-football-odds-history)

### Input example — full seasons

```json
{
  "mode": "seasons",
  "leagues": ["NBA", "NFL", "NHL", "MLB"],
  "seasons": ["2024-2025", "2024"],
  "markets": ["moneyline", "spread", "total"],
  "oddsFormat": "american"
}
```

Seasons follow the league's own format: `2024-2025` for the NBA and NHL, `2024` for MLB and other calendar-year leagues; for the NFL both `2024` and `2024-2025` work. Leave `seasons` empty and set `lastSeasons` to get the current season plus the ones before it.

### Input example — recent games

```json
{
  "mode": "recent",
  "sports": ["basketball", "baseball"],
  "competitions": ["USA: NBA", "USA: MLB"],
  "daysBack": 1,
  "daysAhead": 1,
  "oddsFormat": "american"
}
```

### Output example (shortened, American odds)

```json
{
  "matchId": "YasLoKTi",
  "startTime": "2025-06-23T00:00:00Z",
  "sport": "basketball",
  "competition": "NBA - Play Offs",
  "season": "2024/2025",
  "seasonType": "postseason",
  "round": "Final",
  "homeTeam": "Oklahoma City Thunder",
  "awayTeam": "Indiana Pacers",
  "status": "finished",
  "score": "103-91",
  "periods": [[25, 22], [22, 26], [34, 20], [22, 23]],
  "winner": "home",
  "consensus": {
    "booksMoneyline": 25,
    "probHomeOpening": 0.7407,
    "probHomeLast": 0.6938,
    "fairHomeOdds": -227,
    "fairAwayOdds": 227,
    "moveHomePts": -4.69,
    "spreadLine": -6.5,
    "spreadLineOpening": -8.5,
    "fairSpreadHomeOdds": -105,
    "totalLine": 215.5,
    "totalLineOpening": 214.5,
    "fairOverOdds": 100
  },
  "odds": {
    "moneyline": [{"bookmaker": "BetMGM.us", "opening1": -385, "opening2": 290, "last1": -278, "last2": 225, "marginPct": 4.3}],
    "spread": [{"bookmaker": "BetMGM.us", "line": -6.5, "openingHome": -154, "openingAway": 125, "lastHome": -110, "lastAway": -110}],
    "total": [{"bookmaker": "BetMGM.us", "line": 215.5, "openingOver": -110, "openingUnder": -110, "lastOver": -110, "lastUnder": -110}]
  },
  "stats": {
    "fieldGoalsAttempts": {"home": 87, "away": 70},
    "fieldGoalsMade": {"home": 35, "away": 29}
  }
}
```

## Pricing

The Actor is **pay-per-result**: you pay for the rows it saves, platform usage included, nothing else. The current price per 1,000 results is on the [Actor page](https://apify.com/sports-odds-lab/nba-nfl-mlb-nhl-odds); Apify's free plan includes monthly platform credit, so you can try real data before paying. Every game comes with the odds of all bookmakers and markets you selected, the consensus and the statistics, at no extra cost. Nothing is charged for games you filter out: **Skip games without odds** is on by default. Set a spending limit on a run for a hard cap — the Actor stops as soon as the limit is reached.

## FAQ

**What is the "closing line"?** The last price before the game starts. For finished and live games the `last…` fields are the closing odds; for scheduled games the current ones.

**Do moneyline, spread and total include overtime?** Yes — they are quoted including overtime and extra innings, the way US books settle them. The 3-way market is on regulation time (`regulationResult`).

**How is the consensus calculated?** Each bookmaker's margin is removed proportionally, then the median is taken across bookmaker brands (each brand once, via its lowest-margin listing). The main spread and total are the lines most bookmakers quote closest to 50/50.

**How far back can I go?** In *Recent games* mode 7 days back and 7 ahead. In *Full seasons* mode every season Flashscore lists — odds go back to 2009 (fewer bookmakers in older seasons, see the table above). US books such as DraftKings and FanDuel appear in recent seasons.

**Which time zone?** All timestamps are UTC.

**Where does the data come from?** From publicly available game and odds information shown on Flashscore. This Actor is not affiliated with Flashscore, the leagues or any bookmaker.

## Related

- ⚽ [Football Odds API](https://apify.com/sports-odds-lab/football-odds-results) — every football match from 1,000+ competitions: opening and closing odds from up to 42 bookmakers, no-vig consensus, xG, goal events — full seasons back to 2005
- 🎾 [Tennis Odds & Scores API](https://apify.com/sports-odds-lab/tennis-odds-results) — every ATP, WTA, Challenger and ITF match: live scores, results, rankings and odds from up to 42 bookmakers back to 2009
- 📊 [Polymarket & Kalshi API](https://apify.com/sports-odds-lab/polymarket-kalshi-odds) — prediction-market odds, volume, price history and resolutions of both platforms in one table, with the full Kalshi archive
- ⏱️ [Flashscore Scraper API (24 sports)](https://apify.com/sports-odds-lab/flashscore-scraper) — live scores, results and odds of football, basketball, hockey, tennis, volleyball, handball, esports, MMA, cricket, darts and more
- 🏟️ [ESPN Box Scores & Player Stats API](https://apify.com/sports-odds-lab/espn-scraper) — box scores and player stats for the NFL, NBA, MLB, NHL, college sports and soccer leagues — one row per player per game, or one row per game
- 💼 [ATS Jobs API (Greenhouse, Lever, Ashby, Workday…)](https://apify.com/sports-odds-lab/ats-jobs-scraper) — open jobs straight from company career sites on 11 applicant tracking systems — by company name or URL, or search a directory of 15,000+ companies
- 📣 [Google Ads Transparency API](https://apify.com/sports-odds-lab/google-ads-transparency) — every ad an advertiser or domain has run on Google — creative, format, regions and first and last shown dates

All tools: [apify.com/sports-odds-lab](https://apify.com/sports-odds-lab) · GitHub: [github.com/minmaxerdev](https://github.com/minmaxerdev)

## License

Documentation and example code in this repository are [MIT](LICENSE)-licensed. The Actor itself runs on Apify under [Apify's terms](https://apify.com/terms-of-use); the data comes from publicly available sources and the Actor is not affiliated with them (see the FAQ).
