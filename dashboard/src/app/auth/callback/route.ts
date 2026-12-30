import { NextRequest, NextResponse } from "next/server";
import {
  configured,
  cookieOptions,
  loginCookie,
  sessionCookie,
} from "@/server/config";
import { openLogin, sealSession } from "@/server/seal";
import { exchangeCode } from "@/server/oidc";
import { backend, failure } from "@/server/http";

export async function GET(request: NextRequest) {
  const c = configured();
  if (!c)
    return failure(503, "setup_required", "Secure identity is not configured.");
  if (c.profile === "supabase")
    return failure(404, "not_found", "Resource not found.");
  const unsuccessful = () => {
    const response = NextResponse.redirect(
      c.origin + "/?notice=login-failed",
      303,
    );
    response.cookies.set(loginCookie(c), "", cookieOptions(c, new Date(0)));
    // Clear only transient login state; preserve an existing session on failed authentication.
    response.headers.set("Cache-Control", "private, no-store");
    return response;
  };
  try {
    const login = await openLogin(
      c,
      request.cookies.get(loginCookie(c))?.value,
    );
    if (!login || request.nextUrl.search.length > 8192) return unsuccessful();
    const tokens = await exchangeCode(c, request.nextUrl.search, login);
    const session = await sealSession(c, tokens.accessToken, tokens.expiresIn);
    // FastAPI independently verifies access-token type, signature, issuer, audience and session.
    const me = await backend(c, tokens.accessToken, "me");
    const code = (me.data as { error?: { code?: string } })?.error?.code;
    if (
      me.status !== 200 &&
      !(
        me.status === 403 &&
        ["enrollment_required", "notice_required"].includes(code ?? "")
      )
    )
      return unsuccessful();
    const response = NextResponse.redirect(c.origin + "/", 303);
    response.cookies.set(loginCookie(c), "", cookieOptions(c, new Date(0)));
    response.cookies.set(
      sessionCookie(c),
      session.value,
      cookieOptions(c, new Date(session.expiresAt * 1000)),
    );
    response.headers.set("Cache-Control", "private, no-store");
    return response;
  } catch {
    return unsuccessful();
  }
}
