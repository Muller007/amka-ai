import { NextRequest, NextResponse } from "next/server";
import {
  configured,
  cookieOptions,
  loginCookie,
  sameOrigin,
} from "@/server/config";
import { sealLogin } from "@/server/seal";
import { loginRequest } from "@/server/oidc";
import { failure, noStore } from "@/server/http";

export async function POST(request: NextRequest) {
  const c = configured();
  if (!c)
    return failure(503, "setup_required", "Secure identity is not configured.");
  if (c.profile === "supabase")
    return failure(404, "not_found", "Resource not found.");
  if (!sameOrigin(request.headers.get("origin"), c))
    return failure(403, "forbidden", "Origin not permitted.");
  try {
    const { url, login } = await loginRequest(c);
    const state = await sealLogin(c, login);
    const response = NextResponse.json({ url }, { headers: noStore });
    response.cookies.set(
      loginCookie(c),
      state.value,
      cookieOptions(c, new Date(state.expiresAt * 1000)),
    );
    return response;
  } catch {
    return failure(
      503,
      "identity_unavailable",
      "Sign-in is temporarily unavailable.",
    );
  }
}
