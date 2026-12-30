/** Only known application operations; NEVER a URL-forwarding proxy. */
const id =
  "[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}";
export const validUuid = (value: string) => new RegExp(`^${id}$`).test(value);
type Route = {
  method: "GET" | "POST" | "PUT";
  match: RegExp;
  query?: string[];
  idempotency?: boolean;
  body?: boolean;
  download?: boolean;
};
const route = (
  method: Route["method"],
  path: string,
  extras: Partial<Route> = {},
): Route => ({ method, match: new RegExp(`^${path}$`), ...extras });

const routes: Route[] = [
  route("GET", "me"),
  route("GET", "privacy/notice"),
  route("GET", "me/consents"),
  route("POST", "onboarding", { body: true }),
  route("POST", "me/consents", { body: true }),
  route("POST", "me/consents/(whatsapp|ai)", { body: true }),
  route("POST", `me/consents/${id}/withdraw`),
  route("GET", "businesses"),
  route("POST", "businesses", { body: true, idempotency: true }),
  route("PUT", `businesses/${id}`, { body: true }),
  route("GET", `businesses/${id}/reports/overview`, {
    query: ["period", "as_of"],
  }),
  route("GET", `businesses/${id}/exports`),
  route("POST", `businesses/${id}/exports`, { body: true, idempotency: true }),
  route("GET", `businesses/${id}/exports/${id}`),
  route("POST", `businesses/${id}/exports/${id}/cancel`),
  route("POST", `businesses/${id}/exports/${id}/download`, { download: true }),
  route("GET", `businesses/${id}/summary`, { query: ["start", "end"] }),
  route("GET", `businesses/${id}/transactions`, {
    query: ["start", "end", "limit", "offset"],
  }),
  route("POST", `businesses/${id}/proposals`, {
    body: true,
    idempotency: true,
  }),
  route("POST", `proposals/${id}/(confirm|reject)`),
  route("GET", `transactions/${id}/reconciliation`),
  route("GET", `transactions/${id}/adjustments`),
  route("POST", `transactions/${id}/adjustments`, {
    body: true,
    idempotency: true,
  }),
  route("GET", `businesses/${id}/capture/drafts`),
  route("GET", `businesses/${id}/capture/drafts/${id}`),
  route("PUT", `businesses/${id}/capture/drafts/${id}`, { body: true }),
  route(
    "POST",
    `businesses/${id}/capture/drafts/${id}/(answer|confirm|reject)`,
    { body: true },
  ),
  route("GET", "me/whatsapp/channels"),
  route("POST", "me/whatsapp/challenges", { body: true }),
  route("GET", `me/whatsapp/challenges/${id}`),
  route("PUT", `me/whatsapp/channels/${id}/business`, { body: true }),
  route("POST", `me/whatsapp/channels/${id}/unlink`),
  route("POST", "invitations/redeem", { body: true }),
  route("GET", `businesses/${id}/members`),
  route("POST", `businesses/${id}/invitations`, { body: true }),
  route("POST", `businesses/${id}/invitations/${id}/revoke`),
  route("PUT", `businesses/${id}/members/${id}/role`, { body: true }),
  route("POST", `businesses/${id}/members/${id}/disable`),
];

export function allowedRoute(
  method: string,
  segments: string[],
  query: URLSearchParams,
) {
  if (!segments.length || segments.some((s) => !/^[A-Za-z0-9_-]+$/.test(s)))
    return null;
  const path = segments.join("/");
  const found = routes.find((r) => method === r.method && r.match.test(path));
  if (!found) return null;
  const safeQuery = new URLSearchParams();
  for (const [key, val] of query) {
    if (!found.query?.includes(key) || safeQuery.has(key) || val.length > 32)
      return null;
    safeQuery.set(key, val);
  }
  return {
    path,
    query: safeQuery.toString(),
    body: !!found.body,
    idempotency: !!found.idempotency,
    ...(found.download ? { download: true } : {}),
  };
}
