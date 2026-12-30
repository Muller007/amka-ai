import test from "node:test";
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { SignJWT } from "jose";
import {
  readConfig,
  sessionCookie,
  loginCookie,
  cookieOptions,
  sameOrigin,
} from "../src/server/config.ts";
import {
  sealLogin,
  openLogin,
  sealSession,
  openSession,
} from "../src/server/seal.ts";
import { allowedRoute } from "../src/server/routes.ts";
import { readBounded } from "../src/server/http.ts";
import {
  money,
  localDay,
  shiftDay,
  validAmount,
  safeWhatsApp,
  safeHttps,
} from "../src/shared/format.ts";

const id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const env = {
  NODE_ENV: "production",
  AMKA_WEB_ORIGIN: "https://app.example.test",
  AMKA_WEB_API_ORIGIN: "https://api.example.test",
  AMKA_WEB_OIDC_ISSUER: "https://id.example.test",
  AMKA_WEB_OIDC_CLIENT_ID: "synthetic",
  AMKA_WEB_OIDC_CLIENT_SECRET: "synthetic-only",
  AMKA_WEB_API_AUDIENCE: "https://api.example.test",
  AMKA_WEB_SESSION_KEY: randomBytes(32).toString("base64url"),
};
const c = readConfig(env);
test("configuration fails closed; production is HTTPS only", () => {
  assert.equal(readConfig({}), null);
  assert.throws(() => readConfig({ AMKA_WEB_ORIGIN: env.AMKA_WEB_ORIGIN }));
  assert.throws(() =>
    readConfig({ ...env, AMKA_WEB_API_ORIGIN: "http://127.0.0.1:9000" }),
  );
  assert.throws(() =>
    readConfig({ ...env, AMKA_WEB_ORIGIN: "https://example.test/path" }),
  );
  assert.throws(() =>
    readConfig({ ...env, AMKA_WEB_SESSION_KEY: "not-a-secret" }),
  );
  assert.throws(() =>
    readConfig({
      ...env,
      AMKA_WEB_OIDC_ISSUER: "http://localhost:3000",
      NODE_ENV: "development",
    }),
  );
  assert.equal(
    readConfig({
      ...env,
      AMKA_WEB_ORIGIN: "http://localhost:3000",
      NODE_ENV: "development",
    }).secure,
    false,
  );
});
test("cookies are host scoped and origin equality is exact", () => {
  assert.equal(sessionCookie(c), "__Host-amka-session");
  assert.equal(loginCookie(c), "__Host-amka-login");
  const opts = cookieOptions(c, new Date());
  assert.equal(opts.httpOnly, true);
  assert.equal(opts.secure, true);
  assert.equal(opts.sameSite, "lax");
  assert.equal(opts.path, "/");
  assert.equal(opts.domain, undefined);
  assert.ok(sameOrigin(c.origin, c));
  for (const bad of [
    null,
    "null",
    "https://evil.example.test",
    "https://app.example.test.evil.test",
  ])
    assert.equal(sameOrigin(bad, c), false);
});
test("transient OIDC login is encrypted, authenticated and purpose bound", async () => {
  const login = Object.fromEntries(
    ["state", "verifier", "nonce"].map((k) => [
      k,
      randomBytes(32).toString("base64url"),
    ]),
  );
  const sealed = await sealLogin(c, login);
  assert.deepEqual(await openLogin(c, sealed.value), login);
  assert.ok(!sealed.value.includes(login.verifier));
  assert.equal(await openSession(c, sealed.value), null);
  const mutated = sealed.value.split(".");
  mutated[3] = (mutated[3][0] === "A" ? "B" : "A") + mutated[3].slice(1);
  assert.equal(await openLogin(c, mutated.join(".")), null);
  assert.equal(
    await openLogin({ ...c, clientId: "other" }, sealed.value),
    null,
  );
});
test("session has capped expiry, confidential token and rejects tampering", async () => {
  const token = await new SignJWT({ sid: "synthetic" })
    .setProtectedHeader({ alg: "HS256" })
    .setExpirationTime("1h")
    .sign(randomBytes(32));
  const sealed = await sealSession(c, token, 3600);
  assert.ok(sealed.expiresAt <= Math.floor(Date.now() / 1000) + 900);
  assert.ok(!sealed.value.includes(token));
  assert.deepEqual(await openSession(c, sealed.value), {
    accessToken: token,
    expiresAt: sealed.expiresAt,
  });
  assert.equal(await openLogin(c, sealed.value), null);
  assert.equal(
    await openSession({ ...c, key: randomBytes(32) }, sealed.value),
    null,
  );
  assert.equal(await openSession(c, "x".repeat(4000)), null);
  await assert.rejects(sealSession(c, token, 0));
  await assert.rejects(sealSession(c, "not-a-jwt"));
});
test("proxy only forwards known operations, UUIDs and unique allowlisted queries", () => {
  const q = new URLSearchParams("period=month");
  assert.deepEqual(
    allowedRoute("GET", ["businesses", id, "reports", "overview"], q),
    {
      path: `businesses/${id}/reports/overview`,
      query: "period=month",
      body: false,
      idempotency: false,
    },
  );
  assert.ok(
    allowedRoute("POST", ["businesses", id, "proposals"], new URLSearchParams())
      .idempotency,
  );
  for (const [m, p, query] of [
    ["GET", ["..", "health"], ""],
    ["GET", ["businesses", "non-uuid", "transactions"], ""],
    [
      "GET",
      ["businesses", id, "reports", "overview"],
      "period=month&period=week",
    ],
    ["GET", ["me"], "token=test"],
    ["POST", ["me", "logout"], ""],
    ["GET", ["https://other.example"], ""],
    ["DELETE", ["businesses", id], ""],
  ])
    assert.equal(allowedRoute(m, p, new URLSearchParams(query)), null);
});
test("bounded reader rejects oversized and malformed UTF-8 input", async () => {
  assert.equal(
    await readBounded(new Response('{"ok":true}').body, 32),
    '{"ok":true}',
  );
  await assert.rejects(readBounded(new Response("x".repeat(50)).body, 10));
  await assert.rejects(
    readBounded(new Response(new Uint8Array([255])).body, 10),
  );
});
test("financial display stays exact and never converts empty activity into zero", () => {
  assert.equal(money("123456789012345.6789"), "R 123,456,789,012,345.6789");
  assert.equal(money("-12.3000"), "−R 12.30");
  assert.equal(money("0.0000"), "R 0.00");
  assert.equal(money(null), "—");
  assert.ok(validAmount("0.0001"));
  assert.equal(validAmount("0.0000"), false);
  assert.equal(validAmount("1e4"), false);
  assert.equal(localDay(new Date("2026-12-29T22:00:00Z")), "2026-12-30");
  assert.equal(shiftDay("2026-12-31", 1), "2027-01-01");
  assert.throws(() => shiftDay("2026-02-30", 1));
  assert.equal(safeWhatsApp("+27123456789"), "https://wa.me/27123456789");
  assert.equal(safeWhatsApp("https://evil.example"), null);
  assert.equal(safeHttps("javascript:alert(1)"), null);
});

test("Supabase profile has a dedicated HTTPS issuer and rejects administrative keys", async () => {
  const { supabasePassword, supabaseLogout } =
    await import("../src/server/supabase.ts");
  const issuer = "https://syntheticproject.supabase.co/auth/v1";
  const supa = {
    NODE_ENV: "production",
    AMKA_WEB_AUTH_PROFILE: "supabase",
    AMKA_WEB_ORIGIN: env.AMKA_WEB_ORIGIN,
    AMKA_WEB_API_ORIGIN: env.AMKA_WEB_API_ORIGIN,
    AMKA_WEB_SESSION_KEY: env.AMKA_WEB_SESSION_KEY,
    AMKA_WEB_SUPABASE_ISSUER: issuer,
    AMKA_WEB_SUPABASE_PUBLISHABLE_KEY: "sb_publishable_synthetic-only-test",
  };
  const cfg = readConfig(supa);
  assert.equal(cfg.audience, "authenticated");
  assert.equal(cfg.profile, "supabase");
  assert.throws(() =>
    readConfig({
      ...supa,
      AMKA_WEB_SUPABASE_PUBLISHABLE_KEY: "sb_secret_never-use",
    }),
  );
  assert.throws(() =>
    readConfig({
      ...supa,
      AMKA_WEB_SUPABASE_ISSUER: "https://evil.example.test/auth/v1",
    }),
  );
  assert.throws(() =>
    readConfig({ ...supa, AMKA_WEB_SUPABASE_ISSUER: issuer + "/" }),
  );
  const original = globalThis.fetch;
  let returned = {
    access_token: "synthetic-jwt",
    token_type: "bearer",
    expires_in: 900,
    refresh_token: "discarded",
    user: { email_confirmed_at: new Date().toISOString() },
  };
  try {
    globalThis.fetch = async (url, options) => {
      assert.equal(options.redirect, "error");
      assert.equal(options.cache, "no-store");
      assert.equal(
        options.headers.apikey,
        supa.AMKA_WEB_SUPABASE_PUBLISHABLE_KEY,
      );
      if (url.endsWith("/logout?scope=local")) {
        assert.equal(options.headers.Authorization, "Bearer synthetic-jwt");
        return new Response(null, { status: 204 });
      }
      assert.equal(url, issuer + "/token?grant_type=password");
      assert.deepEqual(JSON.parse(options.body), {
        email: "test@example.test",
        password: "synthetic-only",
      });
      return Response.json(returned);
    };
    const result = await supabasePassword(
      cfg,
      "test@example.test",
      "synthetic-only",
    );
    assert.deepEqual(result, {
      status: 200,
      token: { accessToken: "synthetic-jwt", expiresIn: 900 },
    });
    assert.ok(!JSON.stringify(result).includes("discarded"));
    await supabaseLogout(cfg, "synthetic-jwt");
    returned = { ...returned, expires_in: 3600 };
    await assert.rejects(
      supabasePassword(cfg, "test@example.test", "synthetic-only"),
    );
    returned = { ...returned, expires_in: 900, user: {} };
    await assert.rejects(
      supabasePassword(cfg, "test@example.test", "synthetic-only"),
    );
  } finally {
    globalThis.fetch = original;
  }
});
