import { NextRequest, NextResponse } from "next/server";
import {
  configured,
  cookieOptions,
  loginCookie,
  sessionCookie,
  sameOrigin,
} from "@/server/config";
import { openSession } from "@/server/seal";
import { backend, failure, noStore } from "@/server/http";
import { supabaseLogout } from "@/server/supabase";
import { providerLogoutUrl } from "@/server/oidc";

export async function POST(request: NextRequest) {
  const c = configured();
  if (!c)
    return failure(503, "setup_required", "Secure identity is not configured.");
  if (!sameOrigin(request.headers.get("origin"), c))
    return failure(403, "forbidden", "Origin not permitted.");
  let url = c.origin + "/?notice=signed-out";
  const session = await openSession(
    c,
    request.cookies.get(sessionCookie(c))?.value,
  );
  if (session) {
    try {
      const result = await backend(c, session.accessToken, "me/logout", {
        method: "POST",
      });
      const code = (result.data as { error?: { code?: string } })?.error?.code;
      if (
        result.status !== 200 &&
        result.status !== 401 &&
        !(result.status === 403 && code === "enrollment_required")
      )
        throw new Error("Revocation unverified.");
      if (c.profile === "supabase")
        await supabaseLogout(c, session.accessToken);
      else url = await providerLogoutUrl(c);
    } catch {
      url = c.origin + "/?notice=logout-unverified";
    }
  } else {
    // Expired local token cannot authorize revocation. Provider sign-out can still be attempted.
    try {
      url =
        c.profile === "supabase"
          ? c.origin + "/?notice=provider-logout-unavailable"
          : await providerLogoutUrl(c);
    } catch {
      url = c.origin + "/?notice=provider-logout-unavailable";
    }
  }
  const response = NextResponse.json({ url }, { headers: noStore });
  response.cookies.set(sessionCookie(c), "", cookieOptions(c, new Date(0)));
  response.cookies.set(loginCookie(c), "", cookieOptions(c, new Date(0)));
  return response;
}
