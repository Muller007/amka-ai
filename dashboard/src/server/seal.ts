import { EncryptJWT, jwtDecrypt, decodeJwt } from "jose";
import type { WebConfig } from "./config.ts";

type Login = { state: string; nonce: string; verifier: string };
type Session = { accessToken: string; expiresAt: number };
const MAX_COOKIE = 3750;
const now = () => Math.floor(Date.now() / 1000);

async function encrypt(
  config: WebConfig,
  kind: "login" | "session",
  data: object,
  exp: number,
) {
  const token = await new EncryptJWT({ ...data })
    .setProtectedHeader({ alg: "dir", enc: "A256GCM", typ: "JWT" })
    .setIssuer(config.origin)
    .setAudience(`amka:${config.clientId}:${kind}`)
    .setIssuedAt()
    .setExpirationTime(exp)
    .encrypt(config.key);
  if (token.length > MAX_COOKIE)
    throw new Error("Session exceeds safe cookie limit.");
  return token;
}

async function decrypt(
  config: WebConfig,
  kind: "login" | "session",
  value?: string,
) {
  if (!value || value.length > MAX_COOKIE) return null;
  try {
    const { payload } = await jwtDecrypt(value, config.key, {
      issuer: config.origin,
      audience: `amka:${config.clientId}:${kind}`,
      keyManagementAlgorithms: ["dir"],
      contentEncryptionAlgorithms: ["A256GCM"],
      requiredClaims: ["iat", "exp"],
      maxTokenAge: kind === "login" ? "5 minutes" : "15 minutes",
    });
    return payload;
  } catch {
    return null;
  }
}

export async function sealLogin(config: WebConfig, login: Login) {
  const expiresAt = now() + 300;
  return { value: await encrypt(config, "login", login, expiresAt), expiresAt };
}
export async function openLogin(
  config: WebConfig,
  value?: string,
): Promise<Login | null> {
  const p = await decrypt(config, "login", value);
  if (
    !p ||
    ![p.state, p.nonce, p.verifier].every(
      (v) => typeof v === "string" && /^[A-Za-z0-9_-]{43,128}$/.test(v),
    )
  )
    return null;
  return {
    state: p.state as string,
    nonce: p.nonce as string,
    verifier: p.verifier as string,
  };
}

export async function sealSession(
  config: WebConfig,
  accessToken: string,
  expiresIn?: number,
) {
  // JWT is decoded ONLY for an expiry bound. The FastAPI verifier independently authenticates it.
  if (
    !accessToken ||
    accessToken.length > 8192 ||
    !/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(accessToken)
  )
    throw new Error("Invalid access token shape.");
  const claims = decodeJwt(accessToken);
  if (!Number.isInteger(claims.exp))
    throw new Error("Access token expiry required.");
  const limit =
    typeof expiresIn === "number" && Number.isFinite(expiresIn)
      ? Math.floor(expiresIn)
      : 900;
  const expiresAt = Math.min(claims.exp!, now() + 900, now() + limit);
  if (expiresAt <= now() + 5) throw new Error("Access token expired.");
  return {
    value: await encrypt(config, "session", { accessToken }, expiresAt),
    expiresAt,
  };
}

export async function openSession(
  config: WebConfig,
  value?: string,
): Promise<Session | null> {
  const p = await decrypt(config, "session", value);
  if (
    !p ||
    typeof p.accessToken !== "string" ||
    !p.accessToken ||
    typeof p.exp !== "number" ||
    p.exp <= now()
  )
    return null;
  return { accessToken: p.accessToken, expiresAt: p.exp };
}
