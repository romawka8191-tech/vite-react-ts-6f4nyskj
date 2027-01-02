import { MODEL_VERSION } from "./forecast-journal.js";
import { createQbaForecastStorage } from "./qba-primary-storage.js";

const PAGE_LIMIT_DEFAULT = 1000;
const PAGE_LIMIT_MAX = 1000;
const PREFIXES = Object.freeze({
  forecasts: `forecast-ledger/v1/${MODEL_VERSION}/`,
  odds: "odds-snapshots/v1/",
  settlements: `forecast-settlements/v1/${MODEL_VERSION}/`,
  matches: "match-registry/v1/batches/",
});

async function readJson(pathname, storage) {
  const result = await storage.get(pathname);
  if (!result) return null;
  if (result.json && typeof result.json === "object") return result.json;
  if (result.data && typeof result.data === "object") return result.data;
  if (result.stream) return JSON.parse(await new Response(result.stream).text());
  if (result.content && typeof result.content === "string") return JSON.parse(result.content);
  throw new Error(`Blob ${pathname} did not return a readable JSON body`);
}

function defaultStorage() { return createQbaForecastStorage(); }

export function isAuthorizedLedgerExport(req, secret) {
  return typeof secret === "string" && secret.length > 0 &&
    req?.headers?.authorization === `Bearer ${secret}`;
}

export async function exportLedgerPage({ kind, cursor, limit = PAGE_LIMIT_DEFAULT, storage: suppliedStorage } = {}) {
  if (!Object.hasOwn(PREFIXES, kind)) throw new TypeError("kind must be forecasts, odds, settlements, or matches");
  const storage = suppliedStorage || await defaultStorage();
  const pageLimit = Math.max(1, Math.min(PAGE_LIMIT_MAX, Number(limit) || PAGE_LIMIT_DEFAULT));
  const page = await storage.list({ prefix: PREFIXES[kind], limit: pageLimit, cursor: cursor || 0, mode: "expanded" });
  const blobs = Array.isArray(page.blobs) ? page.blobs : [];
  const records = [];
  // Keep Supabase PostgREST payload reads bounded: concurrent 500KB odds batches
  // previously triggered statement timeouts and 502s on the primary database.
  for (let offset = 0; offset < blobs.length; offset += 2) {
    const chunk = blobs.slice(offset, offset + 2);
    const loaded = await Promise.all(chunk.map(async (blob) => ({ pathname: blob.pathname, record: await readJson(blob.pathname, storage) })));
    for (const item of loaded) {
      if (!item.record) continue;
      if ((kind === "odds" && item.record.recordType === "odds_snapshot_batch") ||
          (kind === "matches" && item.record.recordType === "match_fixture_batch")) {
        if (!Array.isArray(item.record.records)) {
          throw new Error(`Batch ${item.pathname} does not contain a records array`);
        }
        for (const entry of item.record.records) records.push(entry);
      } else {
        // Keep reading legacy one-blob-per-quote records during migration.
        records.push(item.record);
      }
    }
  }
  if (kind === "matches") {
    records.sort((a, b) => String(a.kickoffUtc || "").localeCompare(String(b.kickoffUtc || "")) ||
      String(a.canonicalEventId || "").localeCompare(String(b.canonicalEventId || "")));
  }
  return {
    schemaVersion: 1,
    kind,
    modelVersion: MODEL_VERSION,
    records,
    count: records.length,
    hasMore: Boolean(page.hasMore),
    cursor: page.hasMore ? page.cursor || null : null,
    immutablePrefix: PREFIXES[kind],
  };
}

