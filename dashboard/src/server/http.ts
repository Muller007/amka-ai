import type { WebConfig } from "./config.ts";

export const noStore = {
  "Cache-Control": "private, no-store, max-age=0",
  "Content-Type": "application/json",
  "X-Content-Type-Options": "nosniff",
};
export function failure(status: number, code: string, message: string) {
  return Response.json(
    { error: { code, message } },
    { status, headers: noStore },
  );
}

export async function readBounded(
  stream: ReadableStream<Uint8Array> | null,
  maxBytes: number,
): Promise<string> {
  if (!stream) return "";
  const reader = stream.getReader();
  let size = 0;
  const chunks: Uint8Array[] = [];
  try {
    while (true) {
      const next = await reader.read();
      if (next.done) break;
      size += next.value.byteLength;
      if (size > maxBytes) {
        await reader.cancel();
        throw new Error("Body exceeds safe limit.");
      }
      chunks.push(next.value);
    }
  } finally {
    reader.releaseLock();
  }
  return new TextDecoder("utf-8", { fatal: true }).decode(
    Buffer.concat(chunks),
  );
}

export async function backend(
  config: WebConfig,
  accessToken: string,
  path: string,
  options: {
    method?: string;
    body?: string;
    key?: string;
    download?: boolean;
  } = {},
) {
  const target = new URL(`/api/v1/${path}`, config.apiOrigin);
  if (
    target.origin !== config.apiOrigin ||
    !target.pathname.startsWith("/api/v1/")
  )
    throw new Error("Invalid backend target.");
  const headers: Record<string, string> = {
    Accept: options.download
      ? "text/csv, application/json"
      : "application/json",
    Authorization: `Bearer ${accessToken}`,
  };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (options.key) headers["Idempotency-Key"] = options.key;
  const response = await fetch(target, {
    method: options.method ?? "GET",
    headers,
    body: options.body,
    redirect: "error",
    cache: "no-store",
    signal: AbortSignal.timeout(12000),
  });
  if (options.download && response.ok) {
    if (
      response.status !== 200 ||
      response.headers
        .get("content-type")
        ?.split(";")[0]
        .trim()
        .toLowerCase() !== "text/csv"
    )
      throw new Error("Invalid download response.");
    return {
      status: 200,
      data: null,
      csv: await readBounded(response.body, 512 * 1024),
    };
  }
  if (
    !response.headers
      .get("content-type")
      ?.toLowerCase()
      .startsWith("application/json")
  )
    throw new Error("Invalid API response.");
  const data: unknown = JSON.parse(
    await readBounded(response.body, 1024 * 1024),
  );
  if (response.ok) return { status: response.status, data };
  // Keep only the documented, sanitized backend error fields; never surface transport diagnostics.
  const raw = (data as { error?: Record<string, unknown> } | null)?.error;
  const error = {
    code:
      typeof raw?.code === "string" && /^[a-z_]{1,64}$/.test(raw.code)
        ? raw.code
        : "request_failed",
    message:
      typeof raw?.message === "string" && raw.message.length <= 500
        ? raw.message
        : "Unable to complete the request.",
    ...(typeof raw?.request_id === "string" &&
    /^[0-9a-f-]{36}$/i.test(raw.request_id)
      ? { request_id: raw.request_id }
      : {}),
  };
  return {
    status:
      response.status >= 400 && response.status <= 599 ? response.status : 502,
    data: { error },
  };
}
