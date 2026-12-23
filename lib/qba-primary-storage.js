const endpoint = () => {
  const base = process.env.QBA_SUPABASE_URL;
  const anon = process.env.QBA_SUPABASE_ANON_KEY;
  const secret = process.env.CRON_SECRET;
  if (!base || !anon || !secret) throw new Error("QBA_PRIMARY_DATABASE_NOT_CONFIGURED");
  return { url: base.replace(/\/$/, "") + "/functions/v1/qba-store", anon, secret };
};

async function call(method, query = "", body) {
  const cfg = endpoint();
  const response = await fetch(cfg.url + query, {
    method,
    headers: {
      Authorization: "Bearer " + cfg.anon,
      apikey: cfg.anon,
      "x-qba-auth": cfg.secret,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    cache: "no-store",
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error("QBA_PRIMARY_DATABASE_HTTP_" + response.status + ": " + String(payload.error || "request failed"));
  return payload;
}

export async function readQbaAgentState() {
  return call("GET", "?key=main");
}

export async function writeQbaAgentState(state, revision = 0) {
  return call("POST", "", { operation: "state_write", state, revision });
}

export function createQbaForecastStorage() {
  return {
    async get(path) {
      const result = await call("GET", "?path=" + encodeURIComponent(path));
      return result.json === null ? null : { json: result.json };
    },
    async put(path, body) {
      const payload = typeof body === "string" ? JSON.parse(body) : body;
      const result = await call("POST", "", { operation: "storage_put", path, payload });
      if (!result.inserted) throw new Error("QBA_IMMUTABLE_RECORD_ALREADY_EXISTS");
      return result;
    },
    async list(args = {}) {
      const result = await call("POST", "", {
        operation: "storage_list",
        prefix: args.prefix || "",
        limit: args.limit || 1000,
        offset: args.cursor || 0,
      });
      return result;
    },
  };
}

export async function readQbaCacheText(path) {
  const result = await call("GET", "?path=" + encodeURIComponent(path));
  if (typeof result.text === "string") return result.text;
  return result.json === null || result.json === undefined ? null : JSON.stringify(result.json);
}

export async function readQbaCacheJson(path) {
  const raw = await readQbaCacheText(path);
  if (raw === null) return null;
  try { return JSON.parse(raw); } catch { return null; }
}

export async function writeQbaCache(path, content) {
  const value = typeof content === "string" ? content : JSON.stringify(content);
  return call("POST", "", { operation: "cache_put", path, payload: value });
}

export async function readQbaCachePage(limit = 2, offset = 0) {
  const safeLimit = Math.min(2, Math.max(1, Number(limit) || 2));
  const safeOffset = Math.max(0, Number(offset) || 0);
  const result = await call("POST", "", { operation: "cache_list", limit: safeLimit, offset: safeOffset });
  return {
    items: Array.isArray(result.items) ? result.items : [],
    hasMore: result.hasMore === true,
    nextOffset: result.nextOffset ?? null,
  };
}
