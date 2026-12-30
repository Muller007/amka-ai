export type WebConfig = {
  profile?: "oidc" | "supabase";
  supabaseKey?: string;
  origin: string;
  apiOrigin: string;
  issuer: string;
  clientId: string;
  clientSecret: string;
  audience: string;
  audienceParameter: "resource" | "audience";
  key: Uint8Array;
  secure: boolean;
  providerLogout: boolean;
};

const local = (url: URL) =>
  ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
function urlSetting(
  value: string,
  originOnly: boolean,
  allowLoopbackHttp: boolean,
): URL {
  const url = new URL(value);
  if (
    (url.protocol !== "https:" &&
      !(allowLoopbackHttp && url.protocol === "http:" && local(url))) ||
    !url.hostname ||
    url.username ||
    url.password ||
    url.search ||
    url.hash ||
    (originOnly && url.pathname !== "/")
  )
    throw new Error("Invalid dashboard URL configuration.");
  return url;
}

export function readConfig(
  env: NodeJS.ProcessEnv = process.env,
): WebConfig | null {
  const profile = env.AMKA_WEB_AUTH_PROFILE ?? "oidc";
  if (profile === "supabase") {
    const origin = env.AMKA_WEB_ORIGIN,
      apiOrigin = env.AMKA_WEB_API_ORIGIN;
    const rawIssuer = env.AMKA_WEB_SUPABASE_ISSUER,
      publishable = env.AMKA_WEB_SUPABASE_PUBLISHABLE_KEY;
    const key = env.AMKA_WEB_SESSION_KEY;
    if (!origin || !apiOrigin || !rawIssuer || !publishable || !key)
      throw new Error("Incomplete Supabase dashboard configuration.");
    const allowHttp = env.NODE_ENV !== "production";
    const app = urlSetting(origin, true, allowHttp),
      api = urlSetting(apiOrigin, true, allowHttp);
    const issuer = urlSetting(rawIssuer, false, false);
    if (
      !/^[a-z0-9]+\.supabase\.co$/.test(issuer.hostname) ||
      issuer.pathname !== "/auth/v1" ||
      issuer.port ||
      issuer.href !== rawIssuer ||
      !/^sb_publishable_[A-Za-z0-9_-]{15,200}$/.test(publishable) ||
      !/^[A-Za-z0-9_-]{43}$/.test(key) ||
      Buffer.from(key, "base64url").toString("base64url") !== key
    )
      throw new Error("Invalid Supabase dashboard security configuration.");
    return {
      profile,
      origin: app.origin,
      apiOrigin: api.origin,
      issuer: issuer.href,
      clientId: issuer.hostname,
      clientSecret: "",
      audience: "authenticated",
      audienceParameter: "resource",
      key: new Uint8Array(Buffer.from(key, "base64url")),
      secure: app.protocol === "https:",
      providerLogout: true,
      supabaseKey: publishable,
    };
  }
  if (profile !== "oidc") throw new Error("Unsupported identity profile.");
  const required = [
    "ORIGIN",
    "API_ORIGIN",
    "OIDC_ISSUER",
    "OIDC_CLIENT_ID",
    "OIDC_CLIENT_SECRET",
    "API_AUDIENCE",
    "SESSION_KEY",
  ] as const;
  const values = required.map((name) => env[`AMKA_WEB_${name}`]);
  if (!values.some(Boolean)) return null;
  if (values.some((value) => !value))
    throw new Error("Incomplete dashboard configuration.");
  const [origin, apiOrigin, issuer, clientId, clientSecret, audience, key] =
    values as string[];
  const allowHttp = env.NODE_ENV !== "production";
  const app = urlSetting(origin, true, allowHttp);
  const api = urlSetting(apiOrigin, true, allowHttp);
  const idp = urlSetting(issuer, false, false);
  const param = env.AMKA_WEB_OIDC_AUDIENCE_PARAMETER ?? "resource";
  const logout = env.AMKA_WEB_PROVIDER_LOGOUT ?? "false";
  if (
    !/^[A-Za-z0-9_-]{43}$/.test(key) ||
    Buffer.from(key, "base64url").length !== 32 ||
    Buffer.from(key, "base64url").toString("base64url") !== key ||
    !["resource", "audience"].includes(param) ||
    !["true", "false"].includes(logout) ||
    !clientId.trim() ||
    !clientSecret.trim() ||
    !audience.trim() ||
    clientId.length > 255 ||
    clientSecret.length > 4096 ||
    audience.length > 512
  )
    throw new Error("Invalid dashboard security configuration.");
  return {
    origin: app.origin,
    apiOrigin: api.origin,
    issuer: idp.href.replace(/\/$/, issuer.endsWith("/") ? "/" : ""),
    clientId,
    clientSecret,
    audience,
    audienceParameter: param as WebConfig["audienceParameter"],
    key: new Uint8Array(Buffer.from(key, "base64url")),
    secure: app.protocol === "https:",
    providerLogout: logout === "true",
  };
}

export function configured(): WebConfig | null {
  try {
    return readConfig();
  } catch {
    return null;
  }
}

export function sessionCookie(c: WebConfig) {
  return c.secure ? "__Host-amka-session" : "amka-loopback-session";
}
export function loginCookie(c: WebConfig) {
  return c.secure ? "__Host-amka-login" : "amka-loopback-login";
}
export function sameOrigin(origin: string | null, c: WebConfig) {
  return origin === c.origin;
}
export const cookieOptions = (c: WebConfig, expires: Date) => ({
  httpOnly: true,
  secure: c.secure,
  sameSite: "lax" as const,
  path: "/",
  expires,
});
