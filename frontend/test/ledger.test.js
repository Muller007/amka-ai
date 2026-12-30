import test from "node:test";
import assert from "node:assert/strict";
import {
  cents,
  validDate,
  createEntry,
  selectPeriod,
  totals,
  sample,
  parseQuick,
  csv,
  read,
  KEY,
} from "../src/ledger.js";
const now = "2026-12-29";
test("money uses integer cents and rejects invalid input", () => {
  assert.equal(cents("135,25"), 13525);
  assert.equal(cents("0.01"), 1);
  for (const input of ["0", "-1", "1.001", "1e2", "NaN", ""])
    assert.equal(cents(input), null);
});
test("validates dates and ledger fields", () => {
  assert.equal(validDate("2026-02-30"), false);
  const f = {
    type: "income",
    amount: "20.15",
    date: now,
    source: "Market stall",
    category: "Sales",
    note: "Demo",
  };
  assert.equal(createEntry(f, now).cents, 2015);
  assert.throws(() => createEntry({ ...f, date: "2026-12-30" }, now));
  assert.throws(() => createEntry({ ...f, category: "Rent & utilities" }, now));
});
test("sample totals and filtering", () => {
  const e = sample(now);
  assert.deepEqual(totals(selectPeriod(e, "week", now)), {
    income: 605000,
    expenses: 201000,
    net: 404000,
  });
  assert.deepEqual(totals(selectPeriod(e, "today", now)), {
    income: 185000,
    expenses: 72000,
    net: 113000,
  });
});
test("quick entry requires one amount and explicit direction", () => {
  assert.equal(parseQuick("Spent R150 yesterday", now).date, "2026-12-28");
  assert.equal(parseQuick("Sold R450 today", now).type, "income");
  assert.equal(parseQuick("Sold R100 and R200", now), null);
  assert.equal(parseQuick("Maybe R50", now), null);
});
test("CSV escapes injection and quotes", () => {
  const s = csv([{ ...sample(now)[0], note: '=SUM(1,2) "x"' }]);
  assert.ok(s.includes('"\'=SUM(1,2) ""x"""'));
});
test("local data handles invalid storage and empty ledger", () => {
  assert.deepEqual(read({ getItem: (k) => (k === KEY ? "[]" : null) }), []);
  assert.equal(read({ getItem: () => "{broken" }).length, 12);
});

test("daily activity distinguishes days with no records from recorded activity", async () => {
  const { daily } = await import("../src/ledger.js");
  const days = daily([], "2026-12-30");
  assert.equal(days.length, 7);
  assert.ok(days.every((d) => d.count === 0));
  const entries = sample("2026-12-30");
  assert.ok(daily(entries, "2026-12-30").some((d) => d.count > 0));
});
