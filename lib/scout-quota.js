export const DAILY_REQUEST_CAP = 12;
export const SCOUT_REQUEST_CAP = 8;
export const MAX_SCOUT_SPORTS_PER_RUN = 1;

// Keep the final four daily requests available for score/result collection.
// A low-remaining signal pauses new scans, but must not block result requests.
export function canScout(state = {}) {
  const calls = Number(state.daily?.calls || 0);
  return state.quotaStop !== true && calls < SCOUT_REQUEST_CAP;
}

export function canCollectResults(state = {}) {
  const calls = Number(state.daily?.calls || 0);
  return calls < DAILY_REQUEST_CAP;
}

// Provider account quotas can be exhausted independently of our local request counter.
export function isQuotaLimitError(error) {
  const message = String(error?.message || error || "");
  return /(?:\b429\b|quota|usage plan|rate[ -]?limit|too many requests)/i.test(message);
}
