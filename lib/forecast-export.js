import { MODEL_VERSION } from "./forecast-journal.js";

const PAGE_LIMIT_DEFAULT = 1000;
const PAGE_LIMIT_MAX = 1000;
const PREFIXES = Object.freeze({
  forecasts: `forecast-ledger/v1/${MODEL_VERSION}/`,
  odds: "odds-snapshots/v1/",
  settlements: `forecast-settlements/v1/${MODEL_VERSION}/`,
});

function options() {
  const token = process.env.BLOB_READ_WRITE_TOKEN;
  return token ? { token } : {};
}

async function readJson(pathname, storage) {
  const token = process.env.BLOB_READ_WRITE_TOKEN;
  const result = await storage.get(pathname, token ? { access: "private", token } : { access: "private" });
  if (!result) return null;
  if (result.json && typeof result.json === "object") return result.json;
  if (result.data && typeof result.data === "object") return result.data;
  if (result.stream) return JSON.parse(await new Response(result.stream).text());
  if (result.content && typeof result.content === "string") return JSON.parse(result.content);
  throw new Error(`Blob ${pathname} did not return a readable JSON body`);
}

async function defaultStorage() {
  const sdk = await import("@vercel/blob");
  return { list: sdk.list, get: sdk.get };
}

export function isAuthorizedLedgerExport(req, secret) {
  return typeof secret === "string" && secret.length > 0 &&
    req?.headers?.authorization === `Bearer ${secret}`;
}

export async function exportLedgerPage({ kind, cursor, limit = PAGE_LIMIT_DEFAULT, storage: suppliedStorage } = {}) {
  if (!Object.hasOwn(PREFIXES, kind)) throw new TypeError("kind must be forecasts, odds, or settlements");
  const storage = suppliedStorage || await defaultStorage();
  const pageLimit = Math.max(1, Math.min(PAGE_LIMIT_MAX, Number(limit) || PAGE_LIMIT_DEFAULT));
  const page = await storage.list({ ...options(), prefix: PREFIXES[kind], limit: pageLimit, cursor: cursor || undefined, mode: "expanded" });
  const blobs = Array.isArray(page.blobs) ? page.blobs : [];
  const records = [];
  for (let offset = 0; offset < blobs.length; offset += 10) {
    const chunk = blobs.slice(offset, offset + 10);
    const loaded = await Promise.all(chunk.map(async (blob) => ({ pathname: blob.pathname, record: await readJson(blob.pathname, storage) })));
    for (const item of loaded) {
      if (!item.record) continue;
      if (kind === "odds" && item.record.recordType === "odds_snapshot_batch") {
        if (!Array.isArray(item.record.records)) {
          throw new Error(`Odds batch ${item.pathname} does not contain a records array`);
        }
        for (const quote of item.record.records) records.push(quote);
      } else {
        // Keep reading legacy one-blob-per-quote records during migration.
        records.push(item.record);
      }
    }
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

