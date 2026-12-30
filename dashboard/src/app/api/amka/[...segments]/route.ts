import { NextRequest, NextResponse } from "next/server";
import {
  configured,
  cookieOptions,
  sessionCookie,
  sameOrigin,
} from "@/server/config";
import { openSession } from "@/server/seal";
import { allowedRoute, validUuid } from "@/server/routes";
import { backend, failure, noStore, readBounded } from "@/server/http";

type Context = { params: Promise<{ segments: string[] }> };

async function handle(request: NextRequest, context: Context) {
  const c = configured();
  if (!c)
    return failure(503, "setup_required", "Secure identity is not configured.");
  if (request.method !== "GET" && !sameOrigin(request.headers.get("origin"), c))
    return failure(403, "forbidden", "Origin not permitted.");
  const session = await openSession(
    c,
    request.cookies.get(sessionCookie(c))?.value,
  );
  if (!session)
    return failure(401, "authentication_required", "Sign in to continue.");
  const match = allowedRoute(
    request.method,
    (await context.params).segments,
    request.nextUrl.searchParams,
  );
  if (!match) return failure(404, "not_found", "Resource not found.");
  const suppliedKey = request.headers.get("idempotency-key");
  if (match.idempotency && (!suppliedKey || !validUuid(suppliedKey)))
    return failure(422, "invalid_request", "A valid request key is required.");
  let body: string | undefined;
  if (match.body) {
    if (
      (request.headers.get("content-type") ?? "")
        .split(";", 1)[0]
        .trim()
        .toLowerCase() !== "application/json"
    )
      return failure(415, "invalid_request", "JSON is required.");
    try {
      const raw: unknown = JSON.parse(await readBounded(request.body, 16384));
      if (!raw || typeof raw !== "object" || Array.isArray(raw))
        throw new Error("Invalid JSON object.");
      body = JSON.stringify(raw);
    } catch {
      return failure(422, "invalid_request", "Invalid or oversized request.");
    }
  }
  try {
    const result = await backend(
      c,
      session.accessToken,
      match.path + (match.query ? "?" + match.query : ""),
      {
        method: request.method,
        body,
        download: match.download,
        key: match.idempotency ? suppliedKey! : undefined,
      },
    );
    if (match.download && typeof result.csv === "string") {
      const job = match.path.split("/").at(-2);
      if (!job || !validUuid(job))
        throw new Error("Invalid report identifier.");
      return new NextResponse(result.csv, {
        status: 200,
        headers: {
          ...noStore,
          "Content-Type": "text/csv; charset=utf-8",
          "Content-Disposition": `attachment; filename="amka-report-${job}.csv"`,
        },
      });
    }
    const response = NextResponse.json(result.data, {
      status: result.status,
      headers: noStore,
    });
    if (result.status === 401)
      response.cookies.set(sessionCookie(c), "", cookieOptions(c, new Date(0)));
    return response;
  } catch {
    return failure(
      503,
      "unavailable",
      "AMKA is temporarily unavailable. No outcome is assumed; check before retrying.",
    );
  }
}
export const GET = handle;
export const POST = handle;
export const PUT = handle;
