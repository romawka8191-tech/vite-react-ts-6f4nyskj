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
