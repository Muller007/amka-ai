export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public requestId?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}
type Options = {
  method?: "GET" | "POST" | "PUT";
  body?: object;
  key?: string;
  signal?: AbortSignal;
};
export async function api<T>(path: string, opts: Options = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (opts.body) headers["Content-Type"] = "application/json";
  if (opts.key) headers["Idempotency-Key"] = opts.key;
  const result = await fetch("/api/amka/" + path, {
    method: opts.method ?? "GET",
    headers,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
    credentials: "same-origin",
    cache: "no-store",
    signal: opts.signal,
  });
  let data;
  try {
    data = await result.json();
  } catch {
    throw new ApiError(
      result.status,
      "unavailable",
      "AMKA is temporarily unavailable.",
    );
  }
  if (result.status === 401) {
    // The server clears invalid/expired session cookies. Do not leave old financial data visible.
    if (typeof window !== "undefined")
      window.location.replace("/?notice=session-expired");
    throw new ApiError(
      401,
      "authentication_required",
      "Your session expired. Sign in again.",
    );
  }
  if (!result.ok)
    throw new ApiError(
      result.status,
      data?.error?.code ?? "request_failed",
      data?.error?.message ?? "Unable to complete the request.",
      data?.error?.request_id,
    );
  return data as T;
}
export function message(error: unknown) {
  return error instanceof ApiError
    ? error.message
    : "Could not reach AMKA. Check your connection and the current record before retrying.";
}
export function aborted(error: unknown) {
  return error instanceof DOMException && error.name === "AbortError";
}
