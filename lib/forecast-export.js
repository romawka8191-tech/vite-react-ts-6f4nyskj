import { MODEL_VERSION } from "./forecast-journal.js";

const PAGE_LIMIT_DEFAULT = 20;
const PAGE_LIMIT_MAX = 50;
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
    for (const item of loaded) if (item.record) records.push(item.record);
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

export default async function handler(req, res) {
  res.setHeader("Cache-Control", "no-store");
  res.setHeader("X-Content-Type-Options", "nosniff");
  if (req.method !== "GET") {
    res.setHeader("Allow", "GET");
    return res.status(405).json({ ok: false, error: "Method not allowed" });
  }
  const secret = process.env.CRON_SECRET;
  if (!secret || req.headers.authorization !== `Bearer ${secret}`) {
    return res.status(401).json({ ok: false, error: "Unauthorized" });
  }
  try {
    const result = await exportLedgerPage({
      kind: String(req.query?.kind || ""),
      cursor: typeof req.query?.cursor === "string" ? req.query.cursor : undefined,
      limit: req.query?.limit,
    });
    return res.status(200).json({ ok: true, ...result });
  } catch (error) {
    const message = String(error?.message || error);
    const clientError = error instanceof TypeError;
    return res.status(clientError ? 400 : 503).json({ ok: false, error: message });
  }
}
