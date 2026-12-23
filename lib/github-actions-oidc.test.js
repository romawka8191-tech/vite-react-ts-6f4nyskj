import assert from "node:assert/strict";
import { generateKeyPairSync, sign as signData } from "node:crypto";
import { test } from "node:test";
import {
  clearGitHubOidcJwksCacheForTests,
  GITHUB_OIDC_AUDIENCE,
  GITHUB_OIDC_ISSUER,
  isAuthorizedGitHubActionsOidc,
} from "./github-actions-oidc.js";

const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
const jwk = {
  ...publicKey.export({ format: "jwk" }),
  kid: "qba-test-key",
  alg: "RS256",
  use: "sig",
};

const now = 1_800_000_000;
const validClaims = {
  iss: GITHUB_OIDC_ISSUER,
  aud: GITHUB_OIDC_AUDIENCE,
  sub: "repo:romawka8191-tech@352221102/vite-react-ts-6f4nyskj@1474921899:ref:refs/heads/main",
  repository: "romawka8191-tech/vite-react-ts-6f4nyskj",
  repository_owner: "romawka8191-tech",
  repository_id: "1474921899",
  repository_owner_id: "352221102",
  ref: "refs/heads/main",
  workflow_ref: "romawka8191-tech/vite-react-ts-6f4nyskj/.github/workflows/python-runner.yml@refs/heads/main",
  event_name: "push",
  iat: now - 30,
  nbf: now - 30,
  exp: now + 240,
};

function encode(value) {
  return Buffer.from(JSON.stringify(value)).toString("base64url");
}

function createToken(claimOverrides = {}) {
  const header = encode({ alg: "RS256", kid: "qba-test-key", typ: "JWT" });
  const claims = encode({ ...validClaims, ...claimOverrides });
  const input = `${header}.${claims}`;
  const signature = signData("RSA-SHA256", Buffer.from(input), privateKey).toString("base64url");
  return `${input}.${signature}`;
}

function mockFetch() {
  return async (url) => {
    assert.equal(url, "https://token.actions.githubusercontent.com/.well-known/jwks");
    return { ok: true, json: async () => ({ keys: [jwk] }) };
  };
}

function request(token) {
  return { headers: { authorization: `Bearer ${token}` } };
}

test("accepts a valid token for the exact QBA main-branch workflow", async () => {
  clearGitHubOidcJwksCacheForTests();
  const accepted = await isAuthorizedGitHubActionsOidc(request(createToken()), {
    fetchImpl: mockFetch(),
    nowSeconds: now,
  });
  assert.equal(accepted, true);
});

test("accepts the dedicated prospective-ledger evaluator workflow on main", async () => {
  clearGitHubOidcJwksCacheForTests();
  const accepted = await isAuthorizedGitHubActionsOidc(request(createToken({
    workflow_ref: "romawka8191-tech/vite-react-ts-6f4nyskj/.github/workflows/prospective-ledger-evaluation.yml@refs/heads/main",
  })), { fetchImpl: mockFetch(), nowSeconds: now });
  assert.equal(accepted, true);
});

test("rejects a token from another repository", async () => {
  clearGitHubOidcJwksCacheForTests();
  const accepted = await isAuthorizedGitHubActionsOidc(request(createToken({
    repository: "attacker/other-repo",
  })), { fetchImpl: mockFetch(), nowSeconds: now });
  assert.equal(accepted, false);
});

test("rejects a token with mutable name-only subject claims", async () => {
  clearGitHubOidcJwksCacheForTests();
  const accepted = await isAuthorizedGitHubActionsOidc(request(createToken({
    sub: "repo:romawka8191-tech/vite-react-ts-6f4nyskj:ref:refs/heads/main",
  })), { fetchImpl: mockFetch(), nowSeconds: now });
  assert.equal(accepted, false);
});

test("rejects a token with the wrong audience", async () => {
  clearGitHubOidcJwksCacheForTests();
  const accepted = await isAuthorizedGitHubActionsOidc(request(createToken({
    aud: "another-service",
  })), { fetchImpl: mockFetch(), nowSeconds: now });
  assert.equal(accepted, false);
});

test("rejects a token from a non-main ref or another workflow", async () => {
  clearGitHubOidcJwksCacheForTests();
  const accepted = await isAuthorizedGitHubActionsOidc(request(createToken({
    ref: "refs/heads/feature",
  })), { fetchImpl: mockFetch(), nowSeconds: now });
  assert.equal(accepted, false);
});

test("rejects expired tokens and invalid signatures", async () => {
  clearGitHubOidcJwksCacheForTests();
  const expired = await isAuthorizedGitHubActionsOidc(request(createToken({
    exp: now - 1,
  })), { fetchImpl: mockFetch(), nowSeconds: now });
  assert.equal(expired, false);

  const token = createToken();
  const [header, claims] = token.split(".");
  const invalidSignature = Buffer.alloc(256, 0).toString("base64url");
  const tampered = `${header}.${claims}.${invalidSignature}`;
  clearGitHubOidcJwksCacheForTests();
  const signatureRejected = await isAuthorizedGitHubActionsOidc(request(tampered), {
    fetchImpl: mockFetch(),
    nowSeconds: now,
  });
  assert.equal(signatureRejected, false);
});

test("fails closed when the bearer token or signing keys are malformed", async () => {
  clearGitHubOidcJwksCacheForTests();
  assert.equal(await isAuthorizedGitHubActionsOidc({ headers: {} }), false);
  assert.equal(await isAuthorizedGitHubActionsOidc(request("not-a-jwt"), {
    fetchImpl: mockFetch(),
    nowSeconds: now,
  }), false);
  assert.equal(await isAuthorizedGitHubActionsOidc(request(createToken()), {
    fetchImpl: async () => ({ ok: false }),
    nowSeconds: now,
  }), false);
});
