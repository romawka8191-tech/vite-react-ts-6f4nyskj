const uniqueCount = (items) => new Set(items.map((item) => item.eventId).filter(Boolean)).size;

export function buildResultCollectorWaitState({
  unresolved = [],
  future = [],
  scoreChecks = {},
  nowMs = Date.now(),
  graceMs = 3 * 60 * 60 * 1000,
  cooldownMs = 2 * 60 * 60 * 1000,
} = {}) {
  const valid = unresolved.filter((event) => Number.isFinite(Date.parse(event.commenceTime)));
  const recent = valid.filter((event) => nowMs - Date.parse(event.commenceTime) < graceMs);
  const ready = valid.filter((event) => nowMs - Date.parse(event.commenceTime) >= graceMs);
  const sports = [...new Set(ready.map((event) => event.sportKey).filter(Boolean))]
    .sort((a, b) => Date.parse(scoreChecks[a] || "1970-01-01") - Date.parse(scoreChecks[b] || "1970-01-01"));
  const dueSports = sports.filter((key) => !scoreChecks[key] || nowMs - Date.parse(scoreChecks[key]) >= cooldownMs);
  const nextKickoffMs = future.length
    ? Math.min(...future.map((event) => Date.parse(event.commenceTime)).filter(Number.isFinite))
    : NaN;
  const recentReadyAt = recent.length
    ? Math.min(...recent.map((event) => Date.parse(event.commenceTime) + graceMs))
    : NaN;
  const cooldownReadyAt = sports.length
    ? Math.min(...sports.map((key) => Date.parse(scoreChecks[key] || 0) + cooldownMs))
    : NaN;
  let status;
  let reasonCode;
  let reason;
  let nextCheckAt = null;
  if (sports.length && dueSports.length === 0) {
    status = "waiting_cooldown";
    reasonCode = "sport_cooldown";
    reason = "Матчи уже проверялись. Сборщик соблюдает интервал повторного запроса для этой лиги.";
    nextCheckAt = Number.isFinite(cooldownReadyAt) ? new Date(cooldownReadyAt).toISOString() : null;
  } else if (recent.length) {
    status = "waiting_completion_window";
    reasonCode = "completion_grace_period";
    reason = "Матчи уже начались, но защитное окно 3 часа ещё не прошло. Сборщик ждёт вероятного завершения.";
    nextCheckAt = Number.isFinite(recentReadyAt) ? new Date(recentReadyAt).toISOString() : null;
  } else {
    status = "waiting_events";
    reasonCode = "no_started_unsettled_events";
    reason = future.length
      ? "Нет начавшихся матчей, готовых к проверке. Сборщик ждёт ближайший старт."
      : "В реестре нет матчей, ожидающих итоговый результат.";
    nextCheckAt = Number.isFinite(nextKickoffMs) ? new Date(nextKickoffMs).toISOString() : null;
  }
  return {
    status,
    reasonCode,
    reason,
    pendingEvents: uniqueCount(valid),
    eligibleEvents: ready.length,
    recentlyStartedEvents: uniqueCount(recent),
    upcomingEvents: uniqueCount(future),
    nextKickoff: Number.isFinite(nextKickoffMs) ? new Date(nextKickoffMs).toISOString() : null,
    nextCheckAt,
    checkedAt: new Date(nowMs).toISOString(),
    gracePeriodHours: graceMs / 3600000,
    cooldownHours: cooldownMs / 3600000,
    sportCountReady: sports.length,
    dueSportCount: dueSports.length,
    sport: dueSports[0] || null,
  };
}
