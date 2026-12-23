const SUPPORTED_SPORT_KEYS = new Set([
  "soccer_uefa_champs_league",
  "soccer_uefa_europa_league",
  "soccer_epl",
  "soccer_brazil_campeonato",
  "soccer_turkey_super_league",
]);

function zonedTime(value) {
  if (typeof value !== "string" || !/(?:Z|[+-]\\d{2}:?\\d{2})$/i.test(value.trim())) return null;
  const time = Date.parse(value);
  return Number.isFinite(time) ? time : null;
}

/**
 * Reuse fixture metadata and the newest captured price snapshot already stored
 * by Scout when The Odds API is paused. This performs no network/API calls.
 * Every discovered fixture is passed forward, including past fixtures and
 * competitions outside the frozen model's scope. The match registry records
 * all of them; only the separate forecast registrar applies model restrictions.
 */
export function buildCachedForecastInputs(candidates, now = new Date().toISOString()) {
  const nowMs = zonedTime(now);
  if (nowMs === null) throw new TypeError("Cache extraction time must include an explicit timezone");
  const events = new Map();
  const quoteRows = [];
  let unsupported = 0;
  let expired = 0;
  let malformed = 0;

  for (const candidate of Array.isArray(candidates) ? candidates : []) {
    if (!candidate || typeof candidate !== "object") { malformed++; continue; }
    const sportKey = String(candidate.sportKey || "");
    const eventId = String(candidate.eventId || "");
    const kickoffMs = zonedTime(candidate.commenceTime);
    if (!eventId || !sportKey || kickoffMs === null || !candidate.home || !candidate.away || candidate.home === candidate.away) {
      malformed++;
      continue;
    }
    const isSupportedCompetition = SUPPORTED_SPORT_KEYS.has(sportKey);
    if (!isSupportedCompetition) unsupported++;
    if (kickoffMs <= nowMs) expired++;

    const history = Array.isArray(candidate.quoteHistory) ? candidate.quoteHistory : [];
    const latest = history.length ? history[history.length - 1] : null;
    const quoteSet = latest?.quoteSet || candidate.quoteSet;
    const checkedAt = latest?.checkedAt || candidate.lastCheckedAt || candidate.checkedAt;
    const eventKey = `${sportKey}|${eventId}`;
    if (!events.has(eventKey)) {
      events.set(eventKey, {
        eventId,
        providerEventId: eventId,
        provider: "the-odds-api",
        providerSourceCheckedAt: candidate.providerSourceCheckedAt || checkedAt || null,
        firstObservedAt: candidate.firstObservedAt || candidate.firstCheckedAt || candidate.checkedAt || checkedAt || null,
        sportKey,
        sportTitle: candidate.sportTitle || candidate.sport || sportKey,
        home: candidate.home,
        away: candidate.away,
        commenceTime: candidate.commenceTime,
      });
    }
    if (isSupportedCompetition && kickoffMs > nowMs && Array.isArray(quoteSet) && quoteSet.length && zonedTime(checkedAt) !== null) {
      quoteRows.push({
        ...candidate,
        sportKey,
        eventId,
        checkedAt,
        quoteSet,
      });
    }
  }

  return {
    events: [...events.values()],
    quoteRows,
    diagnostics: {
      inputCandidates: Array.isArray(candidates) ? candidates.length : 0,
      uniqueEvents: events.size,
      uniqueSupportedFutureEvents: [...events.values()].filter(event => SUPPORTED_SPORT_KEYS.has(event.sportKey) && zonedTime(event.commenceTime) > nowMs).length,
      quoteRows: quoteRows.length,
      unsupportedCompetitionCandidates: unsupported,
      expiredEvents: expired,
      malformedCandidates: malformed,
      source: "cached Scout candidate records; no new API requests",
    },
  };
}

export const _test = Object.freeze({ SUPPORTED_SPORT_KEYS, zonedTime });
