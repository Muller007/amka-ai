import * as oidc from "openid-client";
import type { WebConfig } from "./config.ts";

function httpsEndpoint(value?: string) {
  if (!value) return null;
  const url = new URL(value);
  if (url.protocol !== "https:" || url.username || url.password || url.hash)
    throw new Error("Unsafe identity provider endpoint.");
  return url;
}
async function provider(c: WebConfig) {
  const configuration = await oidc.discovery(
    new URL(c.issuer),
    c.clientId,
    { client_secret: c.clientSecret },
    oidc.ClientSecretBasic(c.clientSecret),
    {
      [oidc.customFetch]: (url, options) =>
        fetch(url, {
          ...options,
          redirect: "error",
          signal: AbortSignal.timeout(10000),
        } as RequestInit),
    },
  );
  const metadata = configuration.serverMetadata();
  if (
    metadata.issuer !== c.issuer ||
    !httpsEndpoint(metadata.authorization_endpoint) ||
    !httpsEndpoint(metadata.token_endpoint) ||
    !httpsEndpoint(metadata.jwks_uri)
  )
    throw new Error("Incomplete OIDC metadata.");
  // Require signature validation for the ID token in addition to code-flow nonce checks.
  oidc.enableNonRepudiationChecks(configuration);
  return configuration;
}

export async function loginRequest(c: WebConfig) {
  const configuration = await provider(c);
  const verifier = oidc.randomPKCECodeVerifier();
  const state = oidc.randomState();
  const nonce = oidc.randomNonce();
  const challenge = await oidc.calculatePKCECodeChallenge(verifier);
  const url = oidc.buildAuthorizationUrl(configuration, {
    redirect_uri: c.origin + "/auth/callback",
    scope: "openid",
    [c.audienceParameter]: c.audience,
    code_challenge: challenge,
    code_challenge_method: "S256",
    response_type: "code",
    state,
    nonce,
    prompt: "login",
  });
  httpsEndpoint(url.href);
  return { url: url.href, login: { verifier, state, nonce } };
}

export async function exchangeCode(
  c: WebConfig,
  query: string,
  login: { verifier: string; state: string; nonce: string },
) {
  const configuration = await provider(c);
  const callback = new URL(c.origin + "/auth/callback");
  callback.search = query;
  const tokens = await oidc.authorizationCodeGrant(
    configuration,
    callback,
    {
      pkceCodeVerifier: login.verifier,
      expectedState: login.state,
      expectedNonce: login.nonce,
      idTokenExpected: true,
    },
    { [c.audienceParameter]: c.audience },
  );
  if (
    tokens.token_type?.toLowerCase() !== "bearer" ||
    !tokens.access_token ||
    !tokens.claims()
  )
    throw new Error("Invalid identity response.");
  // Do not retain the ID token or refresh token.
  return { accessToken: tokens.access_token, expiresIn: tokens.expires_in };
}

export async function providerLogoutUrl(c: WebConfig) {
  if (!c.providerLogout) return c.origin + "/?notice=signed-out";
  const configuration = await provider(c);
  const endpoint = httpsEndpoint(
    configuration.serverMetadata().end_session_endpoint,
  );
  if (!endpoint) return c.origin + "/?notice=provider-logout-unavailable";
  endpoint.searchParams.set("client_id", c.clientId);
  endpoint.searchParams.set("post_logout_redirect_uri", c.origin + "/");
  // No ID/access token in a browser URL. Provider may require a confirmation prompt.
  return endpoint.href;
}
