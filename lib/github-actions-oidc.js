import { createPublicKey, verify as verifySignature } from "node:crypto";

export const GITHUB_OIDC_ISSUER = "https://token.actions.githubusercontent.com";
export const GITHUB_OIDC_AUDIENCE = "qba-forecast-export";
const GITHUB_OIDC_JWKS_URL = `${GITHUB_OIDC_ISSUER}/.well-known/jwks`;
const EXPECTED_REPOSITORY = "romawka8191-tech/vite-react-ts-6f4nyskj";
const EXPECTED_REPOSITORY_NAME = "vite-react-ts-6f4nyskj";
const EXPECTED_OWNER = "romawka8191-tech";
const EXPECTED_OWNER_ID = "352221102";
const EXPECTED_REPOSITORY_ID = "1474921899";
const EXPECTED_REF = "refs/heads/main";
const EXPECTED_WORKFLOWS = new Set([
  `${EXPECTED_REPOSITORY}/.github/workflows/python-runner.yml@${EXPECTED_REF}`,
  `${EXPECTED_REPOSITORY}/.github/workflows/prospective-ledger-evaluation.yml@${EXPECTED_REF}`,
  `${EXPECTED_REPOSITORY}/.github/workflows/qba-primary-backup.yml@${EXPECTED_REF}`,
  `${EXPECTED_REPOSITORY}/.github/workflows/historical-reconciliation.yml@${EXPECTED_REF}`,
]);
const ALLOWED_EVENTS = new Set(["push", "schedule", "workflow_dispatch"]);
const MAX_TOKEN_LENGTH = 16_384;
const JWKS_CACHE_MS = 5 * 60 * 1000;

let cachedJwks = null;
let cachedJwksExpiresAt = 0;

function decodeSegment(segment) {
  return JSON.parse(Buffer.from(segment, "base64url").toString("utf8"));
}

async function loadJwks(fetchImpl, nowMs) {
  if (cachedJwks && cachedJwksExpiresAt > nowMs) return cachedJwks;
  const response = await fetchImpl(GITHUB_OIDC_JWKS_URL, {
    headers: { Accept: "application/json", "Cache-Control": "no-cache" },
  });
  if (!response?.ok) throw new Error("GitHub OIDC signing keys are unavailable");
  const payload = await response.json();
  if (!Array.isArray(payload?.keys) || payload.keys.length === 0) {
    throw new Error("GitHub OIDC signing key set is invalid");
  }
  cachedJwks = payload.keys;
  cachedJwksExpiresAt = nowMs + JWKS_CACHE_MS;
  return cachedJwks;
}

export function clearGitHubOidcJwksCacheForTests() {
  cachedJwks = null;
  cachedJwksExpiresAt = 0;
}

export async function isAuthorizedGitHubActionsOidc(
  req,
  {
    fetchImpl = globalThis.fetch,
    nowSeconds = Math.floor(Date.now() / 1000),
    audience = GITHUB_OIDC_AUDIENCE,
  } = {},
) {
  try {
    const authorization = req?.headers?.authorization;
    if (typeof authorization !== "string" || !authorization.startsWith("Bearer ")) return false;
    const token = authorization.slice(7).trim();
    if (!token || token.length > MAX_TOKEN_LENGTH) return false;

    const segments = token.split(".");
    if (segments.length !== 3 || segments.some((part) => !part)) return false;
    const [encodedHeader, encodedClaims, encodedSignature] = segments;
    const header = decodeSegment(encodedHeader);
    const claims = decodeSegment(encodedClaims);

    if (header?.alg !== "RS256" || typeof header?.kid !== "string") return false;
    if (claims?.iss !== GITHUB_OIDC_ISSUER) return false;

    const tokenAudience = claims?.aud;
    if (!(tokenAudience === audience ||
      (Array.isArray(tokenAudience) && tokenAudience.includes(audience)))) return false;

    if (claims?.sub !== `repo:${EXPECTED_OWNER}@${EXPECTED_OWNER_ID}/${EXPECTED_REPOSITORY_NAME}@${EXPECTED_REPOSITORY_ID}:ref:${EXPECTED_REF}`) return false;
    if (claims?.repository !== EXPECTED_REPOSITORY) return false;
    if (claims?.repository_owner !== EXPECTED_OWNER) return false;
    if (String(claims?.repository_id) !== EXPECTED_REPOSITORY_ID) return false;
    if (String(claims?.repository_owner_id) !== EXPECTED_OWNER_ID) return false;
    if (claims?.ref !== EXPECTED_REF) return false;
    if (!EXPECTED_WORKFLOWS.has(claims?.workflow_ref)) return false;
    if (!ALLOWED_EVENTS.has(claims?.event_name)) return false;

    if (!Number.isFinite(claims?.exp) || claims.exp <= nowSeconds) return false;
    if (Number.isFinite(claims?.nbf) && claims.nbf > nowSeconds + 30) return false;
    if (Number.isFinite(claims?.iat) && claims.iat > nowSeconds + 60) return false;

    const keys = await loadJwks(fetchImpl, nowSeconds * 1000);
    const jwk = keys.find((key) =>
      key?.kid === header.kid && key?.kty === "RSA" && key?.use === "sig" &&
      (!key.alg || key.alg === "RS256"));
    if (!jwk) return false;

    const publicKey = createPublicKey({ key: jwk, format: "jwk" });
    const signedContent = Buffer.from(`${encodedHeader}.${encodedClaims}`, "ascii");
    const signature = Buffer.from(encodedSignature, "base64url");
    return verifySignature("RSA-SHA256", signedContent, publicKey, signature);
  } catch {
    // Fail closed. Never log or return the supplied bearer token.
    return false;
  }
}
