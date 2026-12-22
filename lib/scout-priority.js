export const QUANTBET_PRIORITY_SPORT_KEYS = Object.freeze([
  "soccer_epl",
  "soccer_uefa_champs_league",
  "soccer_uefa_europa_league",
  "soccer_brazil_campeonato",
  "soccer_turkey_super_league",
]);

const PRIORITY_BURST = 3;

/**
 * Balance The Odds API's small daily request budget:
 * - prioritize the five competitions supported by the frozen QuantBet model;
 * - after three priority scans, rotate one non-priority sport;
 * - continue rotating all other active sports rather than dropping them.
 *
 * State is persisted by the existing coordinator, so rotation survives
 * scheduled invocations and UTC-day resets.
 */
export function chooseScoutSport(sports, state = {}) {
  const catalog = Array.isArray(sports) ? sports.filter((item) => item && item.key) : [];
  if (!catalog.length) return { sport: null, state: { ...state } };

  const priority = QUANTBET_PRIORITY_SPORT_KEYS
    .map((key) => catalog.find((item) => item.key === key))
    .filter(Boolean);
  const priorityKeys = new Set(QUANTBET_PRIORITY_SPORT_KEYS);
  const general = catalog.filter((item) => !priorityKeys.has(item.key));

  let cursor = Number.isInteger(state.cursor) && state.cursor >= 0 ? state.cursor : 0;
  let priorityCursor = Number.isInteger(state.priorityCursor) && state.priorityCursor >= 0 ? state.priorityCursor : 0;
  let priorityBurst = Number.isInteger(state.priorityBurst) && state.priorityBurst >= 0 ? state.priorityBurst : 0;
  let sport;

  if (priority.length && (!general.length || priorityBurst < PRIORITY_BURST)) {
    sport = priority[priorityCursor % priority.length];
    priorityCursor = (priorityCursor + 1) % priority.length;
    priorityBurst = Math.min(PRIORITY_BURST, priorityBurst + 1);
  } else if (general.length) {
    sport = general[cursor % general.length];
    cursor += 1;
    priorityBurst = 0;
  } else {
    sport = catalog[cursor % catalog.length];
    cursor += 1;
  }

  return {
    sport,
    state: { ...state, cursor, priorityCursor, priorityBurst },
  };
}
