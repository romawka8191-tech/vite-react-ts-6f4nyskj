-- QuantData's live, provider-listed football schedule and original Pinnacle runs.
-- One ledger event per provider ID, across schedule generations. Use the latest
-- revision before filtering on state or season, so an old listing cannot reappear.
WITH
competitions(league_id, league, sport) AS (
    VALUES ('en-premier-league','EPL','soccer_epl'),
           ('tr-super-lig','Turkish Süper Lig','soccer_turkey_super_league'),
           ('br-serie-a','Brazilian Série A','soccer_brazil_campeonato'),
           ('uefa-champions-league','UEFA Champions League','soccer_uefa_champs_league'),
           ('uefa-europa-league','UEFA Europa League','soccer_uefa_europa_league')
),
aliases(source_name, team) AS (
    VALUES ('Brighton and Hove Albion','Brighton'), ('Brighton & Hove Albion','Brighton'),
           ('AFC Bournemouth','Bournemouth'), ('Spurs','Tottenham Hotspur'),
           ('Man Utd','Manchester United'), ('Man City','Manchester City'),
           ('Man United','Manchester United'), ('Nott''m Forest','Nottingham Forest')
),
ranked AS (
    SELECT f.*, comp.league, comp.sport, row_number() OVER (
        PARTITION BY f.league_id,f.provider_id ORDER BY f.observed_at DESC, f.generation DESC
    ) AS position
    FROM provider_fixture_revisions f
    JOIN competitions comp ON comp.league_id=f.league_id
    JOIN provider_discovery d ON d.id=f.discovery_id AND d.league_id=f.league_id
    WHERE d.status=200 AND d.reason IS NULL
),
listed AS (
    SELECT r.*, coalesce(h.team,r.home) AS home_team, coalesce(a.team,r.away) AS away_team
    FROM ranked r
    LEFT JOIN aliases h ON h.source_name=r.home
    LEFT JOIN aliases a ON a.source_name=r.away
    WHERE position=1 AND state='listed'
      AND kickoff >= '2026-07-01'
),
unambiguous AS (
    SELECT *, count(*) OVER (PARTITION BY league_id,home_team,away_team,kickoff) AS pair_count FROM listed
),
-- Rolling collection uses the reviewed QuantData fixture ID when a pinned
-- schedule exists, otherwise it uses the provider's versioned fixture ID.
calendar AS (
    SELECT j.value->>'$.fixture_id' AS capture_id, j.value->>'$.kickoff' AS kickoff,
           coalesce(h.team,j.value->>'$.home') AS home_team,
           coalesce(a.team,j.value->>'$.away') AS away_team
    FROM pilot_checkpoints p, json_each(p.data,'$.fixtures') j
    LEFT JOIN aliases h ON h.source_name=j.value->>'$.home'
    LEFT JOIN aliases a ON a.source_name=j.value->>'$.away'
    WHERE p.id GLOB 'pinnacle-slate:epl-2026-*:inventory'
      AND p.data->>'$.league_id'='en-premier-league' AND p.data->>'$.sport_key'='soccer_epl'
      AND p.data->>'$.category'='senior_men'
),
matched AS (
    SELECT u.*, c.capture_id AS reviewed_id, c.kickoff AS reviewed_kickoff,
           count(c.capture_id) OVER (PARTITION BY u.league_id,u.provider_id) AS calendars
    FROM unambiguous u
    LEFT JOIN calendar c ON u.league='EPL' AND c.home_team=u.home_team AND c.away_team=u.away_team
      AND abs(julianday(c.kickoff)-julianday(u.kickoff)) < 7
    WHERE u.pair_count=1 AND u.home_team<>u.away_team
),
roster AS (
    SELECT CASE WHEN league='EPL' THEN provider_id ELSE league_id || '/' || provider_id END AS event_id,
           provider_id, league, sport,
           CASE WHEN league_id='br-serie-a' THEN substr(kickoff,1,4)
             ELSE strftime('%Y', kickoff,'-6 months') || '-' || substr(strftime('%Y', kickoff,'+6 months'),3) END AS season, home_team AS home, away_team AS away, kickoff AS kickoff_at,
           coalesce(reviewed_id,fixture_id) AS capture_id, observed_at AS revision_at,
           'pinnacle-slate:live-' || league_id || '-' || substr(kickoff,1,10) || ':' AS namespace,
           'provider_discovery_v1' AS schedule_version
    FROM matched
    WHERE calendars=0 OR (calendars=1 AND julianday(reviewed_kickoff)=julianday(kickoff))
),
slots AS (
    SELECT r.*, 'early' AS stage,
           'early-' || strftime('%Y-%m-%dT%H:%M:%S',kickoff_at,'-5 minutes') || '.000000Z' AS base_slot
    FROM roster r
    UNION ALL
    SELECT r.*, 't5', strftime('%Y-%m-%dT%H:%M:%S',kickoff_at,'-310 seconds') || '.000000Z'
    FROM roster r
),
-- Look up exact slot keys (including the collector's optional late-listed group
-- suffix) using the checkpoint index. Prices, clocks and digest come from one
-- original run plus its separately committed publication acknowledgement.
captures AS (
    SELECT s.*, p.id AS run_id, p.data->>'$.slot' AS slot,
           q.value AS quote, p.data->>'$.raw_sha256' AS sha,
           p.data->>'$.received_at' AS received, ack.data->>'$.available_at' AS available
    FROM slots s
    JOIN pilot_checkpoints p ON p.id >= s.namespace || 'run/' || s.base_slot
      AND p.id < s.namespace || 'run/' || s.base_slot || char(127)
    JOIN pilot_checkpoints ack ON ack.id=s.namespace || 'published/' || (p.data->>'$.slot')
    JOIN json_each(p.data,'$.rows') q ON q.value->>'$.provider_event_id'=s.provider_id
      AND q.value->>'$.fixture_id'=s.capture_id
    WHERE p.id=s.namespace || 'run/' || (p.data->>'$.slot')
      AND (p.data->>'$.slot'=s.base_slot OR p.data->>'$.slot' GLOB s.base_slot || '~*')
      AND p.data->>'$.schedule_version'=s.schedule_version
      AND p.data->>'$.request_started_at'>=s.revision_at
      AND p.data->>'$.provider'='the_odds_api' AND p.data->>'$.sport_key'=s.sport
      AND p.data->>'$.market_key'='h2h' AND p.data->>'$.parser_version'='pinnacle_h2h_v1'
      AND p.data->>'$.http_status'=200 AND json_type(p.data,'$.reason')='null'
      AND q.value->>'$.bookmaker'='pinnacle' AND json_type(q.value,'$.reason')='null'
      AND length(p.data->>'$.raw_sha256')=64 AND (p.data->>'$.raw_sha256') NOT GLOB '*[^0-9a-f]*'
),
quotes AS (
    SELECT c.*, quote->>'$.market_last_seen' AS source_at,
           cast(quote->>'$.prices.home' AS REAL) AS ph,
           cast(quote->>'$.prices.draw' AS REAL) AS pd,
           cast(quote->>'$.prices.away' AS REAL) AS pa,
           count(*) OVER (PARTITION BY run_id,event_id) AS matches
    FROM captures c
),
valid AS (
    SELECT q.* FROM quotes q
    WHERE matches=1 AND ph>1 AND ph<1000000 AND pd>1 AND pd<1000000 AND pa>1 AND pa<1000000
      AND source_at<=received AND received<=available
      AND ((stage='early'
            AND julianday(available) BETWEEN julianday(kickoff_at)-2 AND julianday(kickoff_at)-1)
        OR (stage='t5' AND EXISTS (
            SELECT 1 FROM pilot_checkpoints b, json_each(b.data,'$.rows') ref
            WHERE b.id=q.namespace || 'benchmark/' ||
                  strftime('%Y-%m-%dT%H:%M:%S',q.kickoff_at,'-5 minutes') || '.000000Z'
              AND b.data->>'$.policy.version'='odds_api_ucl_t5_v1'
              -- The legacy MW10 collector stored its freeze without the mode field.
              -- Accept that known version only with a contemporaneous stored freeze.
              AND (b.data->>'$.mode'='recorded' OR
                   (q.schedule_version='epl_2026_mw10_schedule_v1' AND json_type(b.data,'$.mode') IS NULL))
              AND julianday(b.data->>'$.evaluated_at') BETWEEN
                  julianday(q.kickoff_at,'-5 minutes') AND julianday(q.kickoff_at,'-285 seconds')
              AND ref.value->>'$.fixture_id'=q.capture_id AND ref.value->>'$.provider_event_id'=q.provider_id
              AND ref.value->>'$.bookmaker'='pinnacle' AND json_type(ref.value,'$.reason')='null'
              AND ref.value->>'$.slot'=q.slot AND ref.value->>'$.raw_sha256'=q.sha
              AND ref.value->>'$.available_at'=q.available AND ref.value->>'$.received_at'=q.received
              AND ref.value->>'$.market_last_seen'=q.source_at
        )))
)
SELECT event_id, league, season, home, away, kickoff_at,
       'fixture' AS stage, NULL AS observation_id, NULL AS raw_sha256, NULL AS mode,
       NULL AS available_at, NULL AS received_at, NULL AS source_at,
       NULL AS price_h, NULL AS price_d, NULL AS price_a, NULL AS book, NULL AS market
FROM roster
UNION ALL
SELECT event_id, league, season, home, away, kickoff_at, stage,
       run_id || '#' || capture_id || '#pinnacle', sha, 'recorded',
       available, received, source_at, ph, pd, pa, 'pinnacle', '1x2_regulation'
FROM valid
