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
 * Only the five competitions supported by the frozen QuantBet model are
 * passed to the registrar. The registrar independently enforces the T-26h
 * feature cutoff, five-match support, team mappings and immutable publication.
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
    if (!SUPPORTED_SPORT_KEYS.has(sportKey)) { unsupported++; continue; }
    if (!eventId || kickoffMs === null || !candidate.home || !candidate.away || candidate.home === candidate.away) {
      malformed++;
      continue;
    }
    if (kickoffMs <= nowMs) { expired++; continue; }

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
        providerSourceCheckedAt: checkedAt || null,
        sportKey,
        sportTitle: candidate.sportTitle || candidate.sport || sportKey,
        home: candidate.home,
        away: candidate.away,
        commenceTime: candidate.commenceTime,
      });
    }
    if (Array.isArray(quoteSet) && quoteSet.length && zonedTime(checkedAt) !== null) {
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
      uniqueSupportedFutureEvents: events.size,
      quoteRows: quoteRows.length,
      unsupportedCompetitionCandidates: unsupported,
      expiredEvents: expired,
      malformedCandidates: malformed,
      source: "cached Scout candidate records; no new API requests",
    },
  };
}

export const _test = Object.freeze({ SUPPORTED_SPORT_KEYS, zonedTime });
