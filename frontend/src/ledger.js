export const CATEGORIES = {
  income: [
    "Sales",
    "Services",
    "Salary / wages",
    "Side hustle",
    "Other income",
  ],
  expense: [
    "Stock & supplies",
    "Transport",
    "Food & household",
    "Rent & utilities",
    "Airtime & data",
    "Other expense",
  ],
};
export const SOURCES = ["Market stall", "Freelance", "Employment", "Other"];
export const KEY = "amka-demo-v1";
export const today = () =>
  new Intl.DateTimeFormat("en-CA", {
    timeZone: "Africa/Johannesburg",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
export function shift(date, days) {
  const d = new Date(date + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}
export function cents(input) {
  const s = String(input).trim().replace(",", ".");
  if (!/^\d{1,8}(?:\.\d{1,2})?$/.test(s)) return null;
  const [r, c = ""] = s.split(".");
  const n = Number(r) * 100 + Number(c.padEnd(2, "0"));
  return n > 0 ? n : null;
}
export const money = (n) =>
  new Intl.NumberFormat("en-ZA", { style: "currency", currency: "ZAR" }).format(
    n / 100,
  );
export const shortDate = (d) =>
  new Intl.DateTimeFormat("en-ZA", {
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  }).format(new Date(d + "T00:00:00Z"));
export function validDate(s) {
  try {
    return (
      /^\d{4}-\d{2}-\d{2}$/.test(s) &&
      new Date(s + "T00:00:00Z").toISOString().slice(0, 10) === s
    );
  } catch {
    return false;
  }
}
export function createEntry(f, now = today()) {
  const n = cents(f.amount);
  if (
    !n ||
    !CATEGORIES[f.type]?.includes(f.category) ||
    !SOURCES.includes(f.source) ||
    !validDate(f.date) ||
    f.date > now
  )
    throw Error("Enter a valid amount, date, source and category.");
  return {
    id: f.id || crypto.randomUUID(),
    type: f.type,
    cents: n,
    category: f.category,
    source: f.source,
    date: f.date,
    note: f.note.trim().slice(0, 120),
  };
}
export function sample(now = today()) {
  return [
    ["income", 185000, "Sales", "Market stall", 0, "Weekend market sales"],
    ["income", 45000, "Services", "Freelance", 1, "Design assistance"],
    ["expense", 72000, "Stock & supplies", "Market stall", 0, "Stock refill"],
    ["expense", 12000, "Transport", "Market stall", 1, "Taxi and delivery"],
    ["income", 96000, "Sales", "Market stall", 2, "Produce sales"],
    ["expense", 6500, "Airtime & data", "Freelance", 2, "Data bundle"],
    ["income", 62000, "Side hustle", "Other", 3, "Event assistance"],
    ["expense", 28000, "Food & household", "Other", 3, "Household supplies"],
    ["income", 135000, "Sales", "Market stall", 4, "Market day"],
    [
      "expense",
      68000,
      "Stock & supplies",
      "Market stall",
      5,
      "Supplier purchase",
    ],
    ["income", 82000, "Sales", "Market stall", 6, "Morning sales"],
    ["expense", 14500, "Transport", "Market stall", 6, "Travel"],
  ].map(([type, cents, category, source, offset, note], i) => ({
    id: "sample-" + i,
    type,
    cents,
    category,
    source,
    date: shift(now, -offset),
    note,
  }));
}
export function selectPeriod(e, p, n = today()) {
  const start =
    p === "today"
      ? n
      : p === "week"
        ? shift(n, -6)
        : p === "month"
          ? n.slice(0, 7) + "-01"
          : "0000-01-01";
  return e.filter((x) => x.date >= start && x.date <= n);
}
export function totals(entries) {
  const income = entries
      .filter((e) => e.type === "income")
      .reduce((n, e) => n + e.cents, 0),
    expenses = entries
      .filter((e) => e.type === "expense")
      .reduce((n, e) => n + e.cents, 0);
  return { income, expenses, net: income - expenses };
}
export function daily(entries, n = today()) {
  return Array.from({ length: 7 }, (_, i) => {
    const date = shift(n, i - 6);
    const records = entries.filter((e) => e.date === date);
    return { date, count: records.length, ...totals(records) };
  });
}
export function breakdown(entries, type) {
  return CATEGORIES[type]
    .map((category) => ({
      category,
      cents: entries
        .filter((e) => e.type === type && e.category === category)
        .reduce((n, e) => n + e.cents, 0),
    }))
    .filter((e) => e.cents > 0)
    .sort((a, b) => b.cents - a.cents);
}
export function parseQuick(text, now = today()) {
  const s = text.trim(),
    inc = /^(received|earned|sold|income)\b/i.test(s),
    out = /^(spent|paid|expense|bought)\b/i.test(s),
    a = [...s.matchAll(/\bR\s*(\d{1,8}(?:[.,]\d{1,2})?)(?![\d.,])/gi)];
  if ((!inc && !out) || a.length !== 1) return null;
  const type = inc ? "income" : "expense";
  return {
    type,
    amount: a[0][1],
    date: /\byesterday\b/i.test(s) ? shift(now, -1) : now,
    category: CATEGORIES[type][0],
    source: SOURCES[0],
    note: s.slice(0, 120),
  };
}
function cell(v) {
  let s = String(v);
  if (/^[\s]*[=+@-]|^[\t\r\n]/.test(s)) s = "'" + s;
  return '"' + s.replaceAll('"', '""') + '"';
}
export function csv(entries) {
  return [
    "Date,Type,Amount ZAR,Category,Source,Note",
    ...entries.map((e) =>
      [e.date, e.type, (e.cents / 100).toFixed(2), e.category, e.source, e.note]
        .map(cell)
        .join(","),
    ),
  ].join("\r\n");
}
export function read(storage) {
  try {
    const raw = storage.getItem(KEY);
    if (raw === null) return sample();
    const a = JSON.parse(raw);
    if (
      !Array.isArray(a) ||
      !a.every(
        (e) =>
          e &&
          typeof e.id === "string" &&
          Number.isSafeInteger(e.cents) &&
          e.cents > 0 &&
          typeof e.note === "string" &&
          CATEGORIES[e.type]?.includes(e.category) &&
          SOURCES.includes(e.source) &&
          validDate(e.date),
      )
    )
      throw Error();
    return a;
  } catch {
    return sample();
  }
}
