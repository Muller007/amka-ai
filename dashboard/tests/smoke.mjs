/** All services here are disposable loopback fixtures, never a live identity, DB or recipient. */
import assert from "node:assert/strict";
import { createServer as httpsServer } from "node:https";
import { createServer as httpServer, request as httpRequest } from "node:http";
import { createHash, randomBytes, randomUUID } from "node:crypto";
import { execFileSync, spawn } from "node:child_process";
import { mkdtemp, readFile, rm, mkdir } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { chromium } from "playwright";
import { generateKeyPair, exportJWK, SignJWT, jwtVerify } from "jose";

const dir = await mkdtemp(join(tmpdir(), "amka-web-test-"));
let fixture,
  edge,
  child,
  browser,
  logs = "";
const listen = async (server) => {
  await new Promise((r, reject) =>
    server.listen(0, "127.0.0.1", r).once("error", reject),
  );
  return server.address().port;
};
const json = (res, status, body) => {
  res.writeHead(status, {
    "Content-Type": "application/json",
    "Cache-Control": "no-store",
  });
  res.end(JSON.stringify(body));
};
const fail = (res, status, code) =>
  json(res, status, { error: { code, message: "Synthetic " + code } });
const read = async (req) => {
  let s = "";
  for await (const chunk of req) s += chunk;
  return s;
};
const hash = (s) => createHash("sha256").update(s).digest("base64url");
const today = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Africa/Johannesburg",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
}).format(new Date());
const tomorrow = new Date(today + "T12:00:00Z");
tomorrow.setUTCDate(tomorrow.getUTCDate() + 1);
const next = tomorrow.toISOString().slice(0, 10),
  start = today.slice(0, 8) + "01";
let exportJob = null;
const csvFixture = "amount\r\n1250.7500\r\n";
const owner = {
  id: "11111111-1111-4111-8111-111111111111",
  display_name: "Lerato Market",
  business_type: "Retail",
  currency: "ZAR",
  timezone: "Africa/Johannesburg",
  role: "owner",
};
const viewer = {
  ...owner,
  id: "22222222-2222-4222-8222-222222222222",
  display_name: "Read-only workshop",
  role: "viewer",
};
const user = {
  id: "33333333-3333-4333-8333-333333333333",
  status: "active",
  preferred_locale: "en-ZA",
};
const record = {
  id: "44444444-4444-4444-8444-444444444444",
  direction: "income",
  amount: "1250.7500",
  currency: "ZAR",
  occurred_at: today + "T08:00:00+02:00",
  time_precision: "timestamp",
  source: "web",
  description: "Morning sales",
};
const records = [
  record,
  {
    ...record,
    id: "55555555-5555-4555-8555-555555555555",
    direction: "expense",
    amount: "350.2500",
    description: "Fresh stock",
    source: "whatsapp",
  },
];
const notice = {
  notice_version: "fixture-1",
  notice_url: "https://example.test/privacy",
  enrollment_enabled: false,
  whatsapp_opt_in_enabled: false,
  ai_opt_in_enabled: false,
};
const consent = {
  id: "66666666-6666-4666-8666-666666666666",
  purpose: "service_notice",
  notice_version: notice.notice_version,
  captured_at: new Date().toISOString(),
  withdrawn_at: null,
};
const codes = new Map(),
  proposals = new Map(),
  revoked = new Set();
let appOrigin,
  issuer,
  accessToken,
  confirmCount = 0,
  badState = false;
try {
  execFileSync(
    "openssl",
    [
      "req",
      "-x509",
      "-newkey",
      "rsa:2048",
      "-sha256",
      "-days",
      "1",
      "-nodes",
      "-keyout",
      join(dir, "key.pem"),
      "-out",
      join(dir, "cert.pem"),
      "-subj",
      "/CN=127.0.0.1",
      "-addext",
      "subjectAltName=IP:127.0.0.1",
    ],
    { stdio: "ignore" },
  );
  const tls = {
    key: await readFile(join(dir, "key.pem")),
    cert: await readFile(join(dir, "cert.pem")),
  };
  const { privateKey, publicKey } = await generateKeyPair("RS256", {
    extractable: true,
  });
  const jwk = {
    ...(await exportJWK(publicKey)),
    kid: "fixture-key",
    alg: "RS256",
    use: "sig",
  };
  const clientId = "amka-test-client",
    secret = "test-only-not-a-real-secret",
    audience = "https://api.amka.example.test";
  fixture = httpsServer(tls, async (req, res) => {
    try {
      const u = new URL(req.url, issuer),
        p = u.pathname;
      if (p === "/.well-known/openid-configuration")
        return json(res, 200, {
          issuer,
          authorization_endpoint: issuer + "/authorize",
          token_endpoint: issuer + "/token",
          jwks_uri: issuer + "/jwks",
          response_types_supported: ["code"],
          subject_types_supported: ["public"],
          id_token_signing_alg_values_supported: ["RS256"],
          token_endpoint_auth_methods_supported: ["client_secret_basic"],
          code_challenge_methods_supported: ["S256"],
          grant_types_supported: ["authorization_code"],
        });
      if (p === "/jwks") return json(res, 200, { keys: [jwk] });
      if (p === "/authorize") {
        const q = u.searchParams,
          redirect = q.get("redirect_uri");
        assert.equal(redirect, appOrigin + "/auth/callback");
        assert.equal(q.get("client_id"), clientId);
        assert.equal(q.get("resource"), audience);
        assert.equal(q.get("code_challenge_method"), "S256");
        assert.equal(q.get("scope"), "openid");
        const code = randomUUID();
        codes.set(code, {
          nonce: q.get("nonce"),
          challenge: q.get("code_challenge"),
        });
        const target = new URL(redirect);
        target.searchParams.set("code", code);
        target.searchParams.set(
          "state",
          badState ? "invalid-state" : q.get("state"),
        );
        res.writeHead(302, { Location: target.href });
        return res.end();
      }
      if (p === "/token") {
        const q = new URLSearchParams(await read(req)),
          code = codes.get(q.get("code"));
        const credentials = Buffer.from(
          req.headers.authorization.replace(/^Basic /, ""),
          "base64",
        )
          .toString()
          .split(":")
          .map(decodeURIComponent);
        assert.deepEqual(credentials, [clientId, secret]);
        assert.ok(code);
        codes.delete(q.get("code"));
        assert.equal(hash(q.get("code_verifier")), code.challenge);
        assert.equal(q.get("redirect_uri"), appOrigin + "/auth/callback");
        assert.equal(q.get("resource"), audience);
        const sign = (claims, aud, typ) =>
          new SignJWT(claims)
            .setProtectedHeader({
              alg: "RS256",
              kid: jwk.kid,
              ...(typ ? { typ } : {}),
            })
            .setIssuer(issuer)
            .setAudience(aud)
            .setSubject(user.id)
            .setIssuedAt()
            .setExpirationTime("10m")
            .sign(privateKey);
        accessToken = await sign({ sid: randomUUID() }, audience, "at+jwt");
        return json(res, 200, {
          access_token: accessToken,
          id_token: await sign({ nonce: code.nonce }, clientId),
          token_type: "Bearer",
          expires_in: 600,
        });
      }
      if (!p.startsWith("/api/v1/")) return fail(res, 404, "not_found");
      const token = req.headers.authorization?.replace(/^Bearer /, "");
      let payload;
      try {
        payload = (
          await jwtVerify(token, publicKey, { issuer, audience, typ: "at+jwt" })
        ).payload;
      } catch {
        return fail(res, 401, "authentication_required");
      }
      if (revoked.has(payload.sid))
        return fail(res, 401, "authentication_required");
      const path = p.slice(8);
      if (path === "me") return json(res, 200, user);
      if (path === "me/logout") {
        revoked.add(payload.sid);
        return json(res, 200, { status: "revoked" });
      }
      if (path === "privacy/notice") return json(res, 200, notice);
      if (path === "businesses") return json(res, 200, [owner, viewer]);
      if (path === "me/consents") return json(res, 200, [consent]);
      if (path === "me/whatsapp/channels") return json(res, 200, []);
      if (path === `businesses/${owner.id}/members`)
        return json(res, 200, [
          { user_id: user.id, role: "owner", status: "active" },
        ]);
      const business = path.startsWith("businesses/" + owner.id + "/")
        ? owner
        : path.startsWith("businesses/" + viewer.id + "/")
          ? viewer
          : null;
      if (business) {
        if (business === viewer && req.method !== "GET")
          return fail(res, 403, "forbidden");
        if (path.includes("/exports")) {
          if (business !== owner) return fail(res, 403, "forbidden");
          if (path.endsWith("/exports") && req.method === "POST") {
            assert.match(req.headers["idempotency-key"], /^[0-9a-f-]{36}$/);
            const input = JSON.parse(await read(req));
            exportJob = {
              id: randomUUID(),
              ...input,
              state: "ready",
              created_at: new Date().toISOString(),
              generated_at: new Date().toISOString(),
              expires_at: new Date(Date.now() + 3600000).toISOString(),
              failure_code: null,
            };
            return json(res, 202, {
              ...exportJob,
              state: "pending",
              generated_at: null,
            });
          }
          if (path.endsWith("/exports") && req.method === "GET")
            return json(res, 200, exportJob ? [exportJob] : []);
          if (
            exportJob &&
            path.endsWith("/" + exportJob.id + "/download") &&
            req.method === "POST"
          ) {
            res.writeHead(200, {
              "Content-Type": "text/csv",
              "Content-Disposition": "attachment; filename=untrusted.csv",
            });
            return res.end(csvFixture);
          }
          if (
            exportJob &&
            path.endsWith("/" + exportJob.id + "/cancel") &&
            req.method === "POST"
          ) {
            exportJob.state = "cancelled";
            return json(res, 200, exportJob);
          }
          return fail(res, 404, "not_found");
        }
        const rows = business === owner ? records : [];
        if (path.endsWith("/reports/overview")) {
          const income = rows.reduce(
              (a, r) => a + (r.direction === "income" ? Number(r.amount) : 0),
              0,
            ),
            expenses = rows.reduce(
              (a, r) => a + (r.direction === "expense" ? Number(r.amount) : 0),
              0,
            );
          const amounts = {
            has_records: rows.length > 0,
            confirmed_count: rows.length,
            recorded_income: rows.length ? income.toFixed(4) : null,
            recorded_expenses: rows.length ? expenses.toFixed(4) : null,
            net_recorded_movement: rows.length
              ? (income - expenses).toFixed(4)
              : null,
          };
          return json(res, 200, {
            period: u.searchParams.get("period"),
            as_of: today,
            summary: {
              ...amounts,
              period_start: start,
              period_end_exclusive: next,
              timezone: "Africa/Johannesburg",
              currency: "ZAR",
              caveat: "fixture",
            },
            daily: [{ day: today, ...amounts }],
          });
        }
        if (path.endsWith("/transactions")) return json(res, 200, rows);
        if (path.endsWith("/capture/drafts")) return json(res, 200, []);
        if (path.endsWith("/proposals") && req.method === "POST") {
          assert.match(req.headers["idempotency-key"], /^[0-9a-f-]{36}$/);
          const input = JSON.parse(await read(req));
          const proposal = {
            ...input,
            id: randomUUID(),
            business_id: owner.id,
            state: "pending",
            time_precision: "timestamp",
            expires_at: new Date(Date.now() + 600000).toISOString(),
          };
          proposals.set(proposal.id, proposal);
          return json(res, 200, proposal);
        }
      }
      const confirm = /^proposals\/([^/]+)\/confirm$/.exec(path);
      if (confirm && proposals.has(confirm[1]) && req.method === "POST") {
        const prop = proposals.get(confirm[1]);
        assert.equal(prop.state, "pending");
        prop.state = "confirmed";
        confirmCount++;
        const entry = { ...prop, id: randomUUID(), source: "web" };
        records.unshift(entry);
        return json(res, 200, entry);
      }
      if (path === `transactions/${record.id}/reconciliation`)
        return json(res, 200, {
          original: record,
          effective: record,
          state: "original",
          revision: 0,
          adjustments: [],
        });
      return fail(res, 404, "not_found");
    } catch (error) {
      console.error("Fixture failure", error.message);
      return fail(res, 500, "fixture_error");
    }
  });
  issuer = "https://127.0.0.1:" + (await listen(fixture));
  // An HTTPS edge in front of Next's loopback listener exercises Secure cookies and production CSP.
  const reserve = httpServer();
  const internal = await listen(reserve);
  await new Promise((r) => reserve.close(r));
  edge = httpsServer(tls, (req, res) => {
    const proxy = httpRequest(
      {
        hostname: "127.0.0.1",
        port: internal,
        path: req.url,
        method: req.method,
        headers: {
          ...req.headers,
          "x-forwarded-proto": "https",
          "x-forwarded-host": req.headers.host,
        },
      },
      (up) => {
        res.writeHead(up.statusCode, up.headers);
        up.pipe(res);
      },
    );
    proxy.on("error", () => {
      res.statusCode = 503;
      res.end("Starting");
    });
    req.pipe(proxy);
  });
  appOrigin = "https://127.0.0.1:" + (await listen(edge));
  child = spawn(
    process.execPath,
    [
      "node_modules/next/dist/bin/next",
      "start",
      "--hostname",
      "127.0.0.1",
      "--port",
      String(internal),
    ],
    {
      cwd: process.cwd(),
      env: {
        ...process.env,
        NODE_ENV: "production",
        NEXT_TELEMETRY_DISABLED: "1",
        NODE_EXTRA_CA_CERTS: join(dir, "cert.pem"),
        AMKA_WEB_ORIGIN: appOrigin,
        AMKA_WEB_API_ORIGIN: issuer,
        AMKA_WEB_OIDC_ISSUER: issuer,
        AMKA_WEB_OIDC_CLIENT_ID: clientId,
        AMKA_WEB_OIDC_CLIENT_SECRET: secret,
        AMKA_WEB_API_AUDIENCE: audience,
        AMKA_WEB_SESSION_KEY: randomBytes(32).toString("base64url"),
        AMKA_WEB_OIDC_AUDIENCE_PARAMETER: "resource",
        AMKA_WEB_PROVIDER_LOGOUT: "false",
      },
      stdio: ["ignore", "pipe", "pipe"],
    },
  );
  child.stdout.on("data", (c) => (logs += c));
  child.stderr.on("data", (c) => (logs += c));
  browser = await chromium.launch({
    headless: true,
    ...(process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE
      ? { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE }
      : {}),
  });
  const ctx = await browser.newContext({
      ignoreHTTPSErrors: true,
      viewport: { width: 1440, height: 1000 },
    }),
    page = await ctx.newPage(),
    errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => {
    if (
      m.type() === "error" &&
      /Content Security Policy|Refused to execute/.test(m.text())
    )
      errors.push(m.text());
  });
  const wait = async (locator) =>
    locator.waitFor({ state: "visible", timeout: 20000 });
  let response;
  for (let i = 0; i < 40; i++) {
    response = await page.goto(appOrigin + "/");
    if (response.status() === 200) break;
    await new Promise((r) => setTimeout(r, 300));
  }
  assert.equal(response.status(), 200);
  assert.match(response.headers()["content-security-policy"], /nonce-/);
  assert.match(response.headers()["cache-control"], /no-store/);
  await wait(page.getByRole("button", { name: "Continue securely" }));
  assert.equal(
    (await ctx.request.get(appOrigin + "/api/amka/me")).status(),
    401,
  );
  await mkdir("test-results", { recursive: true });
  await page.screenshot({ path: "test-results/login.png", fullPage: true });
  badState = true;
  await page.getByRole("button", { name: "Continue securely" }).click();
  await wait(page.getByText("We couldn’t complete sign-in.", { exact: false }));
  assert.equal(
    (await ctx.request.get(appOrigin + "/api/amka/me")).status(),
    401,
  );
  badState = false;
  await page.getByRole("button", { name: "Continue securely" }).click();
  await wait(page.getByRole("heading", { name: owner.display_name }));
  await wait(page.getByText("R 1,250.75", { exact: true }).first());
  const session = (await ctx.cookies()).find(
    (c) => c.name === "__Host-amka-session",
  );
  assert.ok(session?.httpOnly && session.secure && session.sameSite === "Lax");
  assert.ok(!session.value.includes(accessToken));
  assert.ok(
    !(await page.evaluate(() => document.cookie)).includes("amka-session"),
  );
  assert.ok(!(await page.content()).includes(accessToken));
  assert.equal(
    (await ctx.request.get(appOrigin + "/api/amka/health")).status(),
    404,
  );
  assert.equal(
    (
      await ctx.request.post(appOrigin + "/api/amka/businesses", {
        headers: { Origin: "https://wrong.example.test" },
        data: {},
      })
    ).status(),
    403,
  );
  await page.screenshot({ path: "test-results/desktop.png", fullPage: true });
  await page.getByRole("button", { name: "Financial exports" }).click();
  await wait(page.getByText("No export requests"));
  await page.getByRole("button", { name: "Request CSV" }).click();
  await wait(page.getByRole("button", { name: "Download CSV" }));
  const downloadPath =
    appOrigin +
    `/api/amka/businesses/${owner.id}/exports/${exportJob.id}/download`;
  assert.equal((await ctx.request.get(downloadPath)).status(), 404);
  assert.equal(
    (
      await ctx.request.post(downloadPath, {
        headers: { Origin: "https://wrong.example.test" },
      })
    ).status(),
    403,
  );
  const [downloaded] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Download CSV" }).click(),
  ]);
  assert.equal(
    downloaded.suggestedFilename(),
    `amka-report-${exportJob.id}.csv`,
  );
  assert.equal(await readFile(await downloaded.path(), "utf8"), csvFixture);
  await wait(page.getByText("Download started.", { exact: false }));
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await wait(page.getByText("cancelled", { exact: true }));
  await page.getByLabel("Select business").selectOption(viewer.id);
  await wait(page.getByRole("heading", { name: viewer.display_name }));
  await wait(page.getByText("No recorded activity yet"));
  assert.equal(
    await page.getByRole("button", { name: "Record transaction" }).count(),
    0,
  );
  assert.equal(
    await page.getByRole("button", { name: "Pending reviews" }).count(),
    0,
  );
  assert.equal(await page.getByText("Morning sales").count(), 0);
  assert.equal(
    await page.getByRole("button", { name: "Financial exports" }).count(),
    0,
  );
  assert.equal(
    (
      await ctx.request.post(
        appOrigin + `/api/amka/businesses/${viewer.id}/proposals`,
        {
          headers: { Origin: appOrigin, "Idempotency-Key": randomUUID() },
          data: {},
        },
      )
    ).status(),
    403,
  );
  await page.getByLabel("Select business").selectOption(owner.id);
  await wait(page.getByRole("heading", { name: owner.display_name }));
  await page
    .getByRole("button", { name: "Record transaction" })
    .first()
    .click();
  await wait(page.getByRole("heading", { name: "Record a transaction" }));
  await page.getByLabel("Amount (ZAR)").fill("89.50");
  await page.getByLabel("Description", { exact: true }).fill("Fixture sale");
  await page.getByLabel("Local time (SAST)").fill("09:15:00");
  await page.getByRole("button", { name: "Review transaction" }).click();
  await wait(page.getByRole("heading", { name: "Review transaction" }));
  assert.equal(confirmCount, 0);
  await page
    .getByRole("button", { name: "Confirm transaction", exact: true })
    .click();
  await wait(
    page.getByText("Transaction confirmed. Your ledger has been updated."),
  );
  assert.equal(confirmCount, 1);
  await page
    .getByRole("button", { name: "Morning sales", exact: true })
    .click();
  await wait(page.getByRole("heading", { name: "Transaction reconciliation" }));
  await wait(page.getByRole("heading", { name: "Original record" }));
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await wait(page.getByRole("heading", { name: "Privacy & consent" }));
  await wait(
    page.getByText("Not available in the current deployment.").first(),
  );
  await page.getByRole("button", { name: "Overview", exact: true }).click();
  await wait(page.getByText("R 1,340.25", { exact: true }));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForFunction(
    () => document.querySelector(".sidebar").getBoundingClientRect().right <= 0,
  );
  await page.screenshot({ path: "test-results/mobile.png", fullPage: true });
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth + 1,
    ),
  );
  await page.getByRole("button", { name: "Open navigation" }).click();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await wait(page.getByRole("button", { name: "Continue securely" }));
  assert.equal(
    (await ctx.request.get(appOrigin + "/api/amka/me")).status(),
    401,
  );
  assert.ok(
    !(await ctx.cookies()).some((c) => c.name === "__Host-amka-session"),
  );
  assert.equal(revoked.size, 1);
  assert.deepEqual(errors, []);
  console.log(
    "PASS: production HTTPS login, invalid state, secure session, tenant/role boundaries, explicit confirmation, reconciliation, private CSV download and cancellation, privacy controls, responsive UI and server revocation.",
  );
} finally {
  if (browser) await browser.close();
  if (child) {
    child.kill();
    await new Promise((r) => {
      if (child.exitCode !== null || child.signalCode !== null) r();
      else child.once("exit", r);
    });
  }
  fixture?.closeAllConnections();
  edge?.closeAllConnections();
  fixture?.close();
  edge?.close();
  await rm(dir, { recursive: true, force: true });
  if (logs) console.log(logs.trim());
}
