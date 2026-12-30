import { NextRequest, NextResponse } from "next/server";
import {
  configured,
  cookieOptions,
  sameOrigin,
  sessionCookie,
} from "@/server/config";
import { backend, failure, noStore, readBounded } from "@/server/http";
import { sealSession } from "@/server/seal";
import { supabasePassword, supabaseLogout } from "@/server/supabase";

export async function POST(request: NextRequest) {
  const c = configured();
  if (!c || c.profile !== "supabase")
    return failure(503, "setup_required", "Secure sign-in is not configured.");
  if (!sameOrigin(request.headers.get("origin"), c))
    return failure(403, "forbidden", "Origin not permitted.");
  if (
    request.headers.get("content-type")?.split(";")[0].trim() !==
    "application/json"
  )
    return failure(415, "invalid_request", "JSON is required.");
  let email: string, password: string;
  try {
    const body = JSON.parse(await readBounded(request.body, 8192));
    if (
      Object.keys(body).sort().join(",") !== "email,password" ||
      typeof body.email !== "string" ||
      body.email.trim() !== body.email ||
      body.email.length > 254 ||
      !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(body.email) ||
      typeof body.password !== "string" ||
      body.password.length < 1 ||
      body.password.length > 256
    )
      throw new Error();
    ({ email, password } = body);
  } catch {
    return failure(422, "invalid_request", "Enter a valid email and password.");
  }
  let issued: string | null = null;
  try {
    const outcome = await supabasePassword(c, email, password);
    if (!outcome.token)
      return failure(
        outcome.status,
        "sign_in_failed",
        outcome.status === 429
          ? "Too many attempts. Wait and try again."
          : outcome.status === 503
            ? "Sign-in is unavailable."
            : "Email or password could not be verified.",
      );
    issued = outcome.token.accessToken;
    const me = await backend(c, issued, "me");
    const code = (me.data as { error?: { code?: string } })?.error?.code;
    if (
      me.status !== 200 &&
      !(
        me.status === 403 &&
        ["enrollment_required", "notice_required"].includes(code ?? "")
      )
    )
      throw new Error("Backend did not accept the session.");
    const sealed = await sealSession(c, issued, outcome.token.expiresIn);
    const response = NextResponse.json(
      { url: c.origin + "/" },
      { headers: noStore },
    );
    response.cookies.set(
      sessionCookie(c),
      sealed.value,
      cookieOptions(c, new Date(sealed.expiresAt * 1000)),
    );
    return response;
  } catch {
    if (issued) {
      try {
        await supabaseLogout(c, issued);
      } catch {
        /* no cookie was issued */
      }
    }
    return failure(
      503,
      "identity_unavailable",
      "Sign-in is temporarily unavailable.",
    );
  }
}
