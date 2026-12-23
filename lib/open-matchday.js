import { createHash } from "node:crypto";

export const OPEN_MATCHDAY_REPOSITORY = "oladeeayo/open-matchday";
export const OPEN_MATCHDAY_SOURCE_URL = "https://github.com/oladeeayo/open-matchday";
export const OPEN_MATCHDAY_UPDATE_POLICY = "daily_00_00_utc";
export const OPEN_MATCHDAY_USAGE = "personal research and non-commercial use with attribution";

export const LEAGUE_SOURCES = Object.freeze([
  { sportKey: "soccer_epl", sportTitle: "Premier League", folder: "ENG_1_premier-league" },
  { sportKey: "soccer_uefa_champs_league", sportTitle: "UEFA Champions League", folder: "UEFA_1_champions-league" },
  { sportKey: "soccer_uefa_europa_league", sportTitle: "UEFA Europa League", folder: "UEFA_1_europa-league" },
  { sportKey: "soccer_brazil_campeonato", sportTitle: "Brasileirão Série A", folder: "BRA_1_serie-a" },
  { sportKey: "soccer_turkey_super_league", sportTitle: "Süper Lig", folder: "TUR_1_super-lig" },
]);

const SEASON = "2627";
const FIXED_OFFSET = "+01:00";
const hash = (value) => createHash("sha256").update(value).digest("hex");

export function parseCsv(text) {
  const input = String(text || "").replace(/^\uFEFF/, "");
  const rows = [];
  let row = [], field = "", quoted = false;
  for (let i = 0; i < input.length; i++) {
    const ch = input[i];
    if (ch === '"') {
      if (quoted && input[i + 1] === '"') { field += '"'; i++; }
      else quoted = !quoted;
    } else if (ch === "," && !quoted) {
      row.push(field); field = "";
    } else if ((ch === "\n" || ch === "\r") && !quoted) {
      if (ch === "\r" && input[i + 1] === "\n") i++;
      row.push(field);
      if (row.some((value) => value !== "")) rows.push(row);
      row = []; field = "";
    } else {
      field += ch;
    }
  }
  if (field !== "" || row.length) { row.push(field); rows.push(row); }
  if (!rows.length) return [];
  const headers = rows.shift().map((value) => value.trim());
  return rows.map((values) => Object.fromEntries(headers.map((name, index) => [name, values[index] ?? ""])));
}

export function parseOpenMatchdayKickoff(date, time) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(date || "")) || !/^\d{2}:\d{2}$/.test(String(time || ""))) return null;
  const milliseconds = Date.parse(`${date}T${time}:00${FIXED_OFFSET}`);
  return Number.isFinite(milliseconds) ? new Date(milliseconds).toISOString() : null;
}

export function normalizeSourceTeam(value) {
  const normalized = String(value || "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/ı/g, "i")
    .replace(/ß/g, "ss")
    .replace(/&/g, " and ")
    .replace(/\b(afc|fc|cf|sc|club|football club)\b/g, " ")
    .replace(/[^a-z0-9]+/g, " ")
    .trim()
    .replace(/\s+/g, " ");
  const aliases = {
    "man city": "manchester city",
    "man utd": "manchester united",
    "spurs": "tottenham",
    "atleti": "atletico madrid",
    "b dortmund": "borussia dortmund",
    "nott m forest": "nottingham forest",
    "slavia prague": "slavia praha",
    "s bratislava": "slovan bratislava",
    "istanbul basaksehir": "basaksehir",
    "caykur rizespor": "rizespor",
    "genclerbirligi": "genclerbirligi",
  };
  return aliases[normalized] || normalized;
}

function stableFixtureId(sportKey, kickoffUtc, home, away) {
  const key = [sportKey, kickoffUtc, normalizeSourceTeam(home), normalizeSourceTeam(away)].join("|");
  return `omd-${hash(key).slice(0, 32)}`;
}

function validScore(value) {
  return value !== "" && Number.isInteger(Number(value)) && Number(value) >= 0;
}

export function buildOpenMatchdaySnapshot({ commitSha, commitAt, fetchedAt, files, now = fetchedAt || commitAt } = {}) {
  if (!/^[0-9a-f]{40}$/i.test(String(commitSha || ""))) throw new TypeError("Invalid open-matchday source commit SHA");
  const commitTime = Date.parse(commitAt || "");
  const nowTime = Date.parse(now || "");
  if (!Number.isFinite(commitTime) || !Number.isFinite(nowTime) || commitTime > nowTime) throw new TypeError("Invalid open-matchday commit/publication time");

  const eventsById = new Map();
  const historicalResults = {};
  const fileHashes = {};
  const diagnostics = { competitions: {}, fixtureRows: 0, resultRows: 0, invalidRows: 0, duplicateFixtures: 0 };

  for (const league of LEAGUE_SOURCES) {
    const fixtureText = files?.[league.folder]?.fixtures;
    const resultText = files?.[league.folder]?.results;
    if (typeof fixtureText !== "string" || typeof resultText !== "string") throw new Error(`Missing open-matchday CSV for ${league.folder}`);

    fileHashes[`${league.folder}/fixtures_${SEASON}.csv`] = hash(fixtureText);
    fileHashes[`${league.folder}/results_${SEASON}.csv`] = hash(resultText);

    const fixtures = parseCsv(fixtureText);
    const results = parseCsv(resultText);
    let validFixtures = 0, validResults = 0;

    for (const row of fixtures) {
      const kickoffUtc = parseOpenMatchdayKickoff(row.date, row.time);
      if (!kickoffUtc || Date.parse(kickoffUtc) <= nowTime || !row.home?.trim() || !row.away?.trim()) {
        diagnostics.invalidRows++;
        continue;
      }
      const eventId = stableFixtureId(league.sportKey, kickoffUtc, row.home, row.away);
      if (eventsById.has(eventId)) { diagnostics.duplicateFixtures++; continue; }
      eventsById.set(eventId, {
        eventId,
        providerEventId: eventId,
        provider: "open-matchday",
        providerSourceCommit: commitSha,
        providerSourceCheckedAt: new Date(commitTime).toISOString(),
        sportKey: league.sportKey,
        sportTitle: league.sportTitle,
        home: row.home.trim(),
        away: row.away.trim(),
        commenceTime: kickoffUtc,
        source: OPEN_MATCHDAY_REPOSITORY,
      });
      validFixtures++;
    }

    for (const row of results) {
      const kickoffUtc = parseOpenMatchdayKickoff(row.date, row.time);
      if (!kickoffUtc || Date.parse(kickoffUtc) > commitTime || !row.home?.trim() || !row.away?.trim() ||
          !validScore(row.ft_home) || !validScore(row.ft_away)) {
        diagnostics.invalidRows++;
        continue;
      }
      const eventId = stableFixtureId(league.sportKey, kickoffUtc, row.home, row.away);
      historicalResults[eventId] = {
        eventId,
        sportKey: league.sportKey,
        home: row.home.trim(),
        away: row.away.trim(),
        commenceTime: kickoffUtc,
        completed: true,
        scores: [
          { name: row.home.trim(), score: String(Number(row.ft_home)) },
          { name: row.away.trim(), score: String(Number(row.ft_away)) },
        ],
        checkedAt: new Date(commitTime).toISOString(),
        source: `${OPEN_MATCHDAY_REPOSITORY}@${commitSha}`,
        sourceCommit: commitSha,
      };
      validResults++;
    }
    diagnostics.fixtureRows += validFixtures;
    diagnostics.resultRows += validResults;
    diagnostics.competitions[league.sportKey] = { fixtureRows: validFixtures, resultRows: validResults };
  }

  return {
    schemaVersion: 1,
    provider: OPEN_MATCHDAY_REPOSITORY,
    sourceUrl: OPEN_MATCHDAY_SOURCE_URL,
    sourceCommit: commitSha,
    sourceCommitAt: new Date(commitTime).toISOString(),
    fetchedAt: new Date(Date.parse(fetchedAt || now)).toISOString(),
    kickoffTimeConvention: "fixed UTC+01:00 as specified by open-matchday DATA_DICTIONARY.md",
    usage: OPEN_MATCHDAY_USAGE,
    attribution: "open-matchday contributors — https://github.com/oladeeayo/open-matchday",
    season: SEASON,
    fileSha256: fileHashes,
    events: [...eventsById.values()].sort((a, b) => Date.parse(a.commenceTime) - Date.parse(b.commenceTime)),
    historicalResults,
    diagnostics,
    modelInputsDoNotIncludeBookmakerOdds: true,
  };
}

async function fetchText(url) {
  const response = await fetch(url, {
    headers: {
      "User-Agent": "Quantum-Betting-Analytics/1.0 (research; non-commercial)",
      "Accept": "text/plain, application/json",
      "Cache-Control": "no-cache",
    },
    signal: AbortSignal.timeout(15_000),
  });
  if (!response.ok) throw new Error(`open-matchday source HTTP ${response.status} for ${url}`);
  return response.text();
}

export async function fetchLatestOpenMatchdaySnapshot({ now = new Date().toISOString() } = {}) {
  const metadata = JSON.parse(await fetchText(`https://api.github.com/repos/${OPEN_MATCHDAY_REPOSITORY}/commits/master`));
  const commitSha = metadata.sha;
  const commitAt = metadata.commit?.committer?.date || metadata.commit?.author?.date;
  if (!commitAt) throw new Error("open-matchday Git commit has no publication timestamp");

  const files = {};
  const requests = LEAGUE_SOURCES.flatMap((league) => [
    { league, kind: "fixtures", filename: `fixtures_${SEASON}.csv` },
    { league, kind: "results", filename: `results_${SEASON}.csv` },
  ]);
  const contents = await Promise.all(requests.map((item) => fetchText(
    `https://raw.githubusercontent.com/${OPEN_MATCHDAY_REPOSITORY}/${commitSha}/data/${item.league.folder}/${item.filename}`
  )));
  requests.forEach((item, index) => {
    files[item.league.folder] ||= {};
    files[item.league.folder][item.kind] = contents[index];
  });

  return buildOpenMatchdaySnapshot({
    commitSha,
    commitAt,
    fetchedAt: now,
    now,
    files,
  });
}

export const _test = Object.freeze({ stableFixtureId, validScore });


/**
 * Link a previously timestamped The Odds API quote snapshot to the pinned
 * open-matchday fixture ID only when competition, UTC kickoff and both team
 * identities match exactly after safe alias normalization. The quote remains
 * separate from model features and retains its original capture/update times.
 */
function forecastFixtureKey(event) {
  const kickoff = Date.parse(event?.commenceTime || "");
  const home = normalizeSourceTeam(event?.home);
  const away = normalizeSourceTeam(event?.away);
  if (!event?.sportKey || !Number.isFinite(kickoff) || !home || !away) return null;
  return [event.sportKey, kickoff, home, away].join("|");
}

/**
 * Merge independently pinned OpenMatchday fixtures with supported live Scout
 * fixtures. Identity is sport + UTC kickoff + normalized home/away names.
 * OpenMatchday wins exact collisions; unmatched Scout fixtures remain
 * explicitly sourced from The Odds API.
 */
export function mergeForecastEvents(openEvents = [], scoutEvents = []) {
  const events = new Map();
  const openKeys = new Set();
  let invalidOpen = 0;
  let invalidScout = 0;
  let exactScoutMatches = 0;
  let addedScoutEvents = 0;
  let duplicateScoutEvents = 0;

  for (const event of openEvents || []) {
    const key = forecastFixtureKey(event);
    if (!key || !event?.eventId) { invalidOpen++; continue; }
    if (!events.has(key)) {
      events.set(key, {
        ...event,
        provider: event.provider || "open-matchday",
        providerEventId: event.providerEventId || event.eventId,
      });
      openKeys.add(key);
    }
  }

  for (const event of scoutEvents || []) {
    const key = forecastFixtureKey(event);
    if (!key || !event?.eventId) { invalidScout++; continue; }
    if (openKeys.has(key)) { exactScoutMatches++; continue; }
    if (events.has(key)) { duplicateScoutEvents++; continue; }
    events.set(key, {
      ...event,
      provider: "the-odds-api",
      providerEventId: event.providerEventId || event.eventId,
      providerSourceCheckedAt: event.providerSourceCheckedAt || event.lastCheckedAt || event.checkedAt || null,
    });
    addedScoutEvents++;
  }

  return {
    events: [...events.values()].sort((a, b) => Date.parse(a.commenceTime) - Date.parse(b.commenceTime)),
    diagnostics: {
      openMatchdayEvents: events.size - addedScoutEvents,
      scoutEvents: (scoutEvents || []).length,
      exactScoutMatches,
      addedScoutEvents,
      duplicateScoutEvents,
      invalidOpenMatchdayEvents: invalidOpen,
      invalidScoutEvents: invalidScout,
    },
  };
}

export function linkCachedQuotesToForecastEvents(quoteRows, events, defaultProvider = "open-matchday") {
  const byFixture = new Map();
  for (const event of events || []) {
    const kickoff = Date.parse(event.commenceTime || "");
    if (!event?.eventId || !event.sportKey || !Number.isFinite(kickoff)) continue;
    const key = [event.sportKey, kickoff, normalizeSourceTeam(event.home), normalizeSourceTeam(event.away)].join("|");
    byFixture.set(key, event);
  }

  const rows = [];
  let matched = 0, unmatched = 0;
  for (const row of quoteRows || []) {
    const kickoff = Date.parse(row.commenceTime || "");
    const key = [row.sportKey, kickoff, normalizeSourceTeam(row.home), normalizeSourceTeam(row.away)].join("|");
    const event = byFixture.get(key);
    if (!event) { unmatched++; continue; }

    const selection = normalizeSourceTeam(row.selection);
    const selectionLabel = selection === normalizeSourceTeam(row.home) ? event.home :
      selection === normalizeSourceTeam(row.away) ? event.away :
      ["draw", "tie", "the draw"].includes(selection) ? "draw" : row.selection;

    rows.push({
      ...row,
      provider: event.provider || defaultProvider,
      eventId: event.eventId,
      providerEventId: event.providerEventId || event.eventId,
      providerSourceCommit: event.providerSourceCommit || null,
      providerSourceCheckedAt: event.providerSourceCheckedAt || null,
      home: event.home,
      away: event.away,
      commenceTime: event.commenceTime,
      selection: selectionLabel,
      linkedFixtureSourceCommit: event.providerSourceCommit,
    });
    matched++;
  }
  return { rows, diagnostics: { inputQuoteRows: (quoteRows || []).length, linkedQuoteRows: matched, unmatchedQuoteRows: unmatched } };
}

export function linkCachedQuotesToOpenMatchdayEvents(quoteRows, events) {
  return linkCachedQuotesToForecastEvents(quoteRows, events, "open-matchday");
}
