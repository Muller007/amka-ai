/** Exact money remains decimal strings; Number is used only for chart geometry. */
export function money(value: string | null | undefined): string {
  if (value == null || !/^-?\d+(?:\.\d{1,4})?$/.test(value)) return "—";
  const negative = value.startsWith("-");
  const [integer, fraction = ""] = value.replace(/^-/, "").split(".");
  const decimals = fraction.padEnd(4, "0");
  const shown = decimals.endsWith("00") ? decimals.slice(0, 2) : decimals;
  return `${negative ? "−" : ""}R ${integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}.${shown}`;
}

export function localDay(now = new Date()) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Africa/Johannesburg",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(now);
  return ["year", "month", "day"]
    .map((key) => parts.find((p) => p.type === key)?.value)
    .join("-");
}
export function shiftDay(day: string, delta: number) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) throw new Error("Choose a valid date.");
  const date = new Date(day + "T12:00:00Z");
  if (
    !Number.isFinite(date.getTime()) ||
    date.toISOString().slice(0, 10) !== day
  )
    throw new Error("Choose a valid date.");
  date.setUTCDate(date.getUTCDate() + delta);
  return date.toISOString().slice(0, 10);
}
export function formatDay(day: string, year = false) {
  const d = new Date(day + "T12:00:00Z");
  if (!Number.isFinite(d.getTime())) return "—";
  return new Intl.DateTimeFormat("en-ZA", {
    timeZone: "UTC",
    day: "numeric",
    month: "short",
    ...(year ? { year: "numeric" } : {}),
  }).format(d);
}
export function localDateTime(iso: string, dateOnly = false) {
  const d = new Date(iso);
  if (!Number.isFinite(d.getTime())) return "—";
  return new Intl.DateTimeFormat("en-ZA", {
    timeZone: "Africa/Johannesburg",
    day: "numeric",
    month: "short",
    year: "numeric",
    ...(dateOnly
      ? {}
      : { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }),
  }).format(d);
}
export function validAmount(value: string) {
  return /^\d{1,15}(?:\.\d{1,4})?$/.test(value) && /[1-9]/.test(value);
}
export function safeHttps(value: string) {
  try {
    const u = new URL(value);
    return u.protocol === "https:" && !u.username && !u.password
      ? u.href
      : null;
  } catch {
    return null;
  }
}
export function safeWhatsApp(receiver: string) {
  return /^\+[1-9][0-9]{6,14}$/.test(receiver)
    ? `https://wa.me/${receiver.slice(1)}`
    : null;
}
