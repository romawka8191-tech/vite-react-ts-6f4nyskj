#!/usr/bin/env bash
# Runs the Actor and returns the results as JSON in one request (waits up to 5 minutes).
curl -s -X POST "https://api.apify.com/v2/acts/sports-odds-lab~nba-nfl-mlb-nhl-odds/run-sync-get-dataset-items" \
  -H "Authorization: Bearer $APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d @"$(dirname "$0")/input.json"
