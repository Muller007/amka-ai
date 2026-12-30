import type { WebConfig } from "./config.ts";
import { readBounded } from "./http.ts";

function endpoint(
  config: WebConfig,
  path: "token?grant_type=password" | "logout?scope=local",
) {
  if (config.profile !== "supabase" || !config.supabaseKey)
    throw new Error("Supabase Auth is not configured.");
  return config.issuer + "/" + path;
}

export async function supabasePassword(
  config: WebConfig,
  email: string,
  password: string,
) {
  const response = await fetch(endpoint(config, "token?grant_type=password"), {
    method: "POST",
    redirect: "error",
    cache: "no-store",
    signal: AbortSignal.timeout(10000),
    headers: {
      "Content-Type": "application/json",
      apikey: config.supabaseKey!,
    },
    body: JSON.stringify({ email, password }),
  });
  if (!response.ok) {
    await response.body?.cancel();
    // Avoid account enumeration and arbitrary provider diagnostics.
    return {
      status:
        response.status === 429 ? 429 : response.status >= 500 ? 503 : 401,
      token: null,
    };
  }
  const token = JSON.parse(await readBounded(response.body, 65536));
  if (
    typeof token.user?.email_confirmed_at !== "string" ||
    !Number.isFinite(Date.parse(token.user.email_confirmed_at)) ||
    typeof token.access_token !== "string" ||
    token.token_type?.toLowerCase() !== "bearer" ||
    typeof token.expires_in !== "number" ||
    token.expires_in > 900 ||
    !Number.isInteger(token.expires_in) ||
    token.expires_in <= 5
  )
    throw new Error("Invalid Supabase access session.");
  // The response's refresh token and user object are deliberately discarded.
  return {
    status: 200,
    token: {
      accessToken: token.access_token as string,
      expiresIn: token.expires_in as number,
    },
  };
}

export async function supabaseLogout(config: WebConfig, token: string) {
  const response = await fetch(endpoint(config, "logout?scope=local"), {
    method: "POST",
    redirect: "error",
    cache: "no-store",
    signal: AbortSignal.timeout(10000),
    headers: { apikey: config.supabaseKey!, Authorization: `Bearer ${token}` },
  });
  await response.body?.cancel();
  if (!response.ok) throw new Error("Provider sign-out could not be verified.");
}
