import React, { useState, useEffect, useRef } from "react";
import {
  LayoutDashboard,
  List,
  ChartNoAxesCombined,
  BookOpen,
  Plus,
  ArrowDownLeft,
  ArrowUpRight,
  Wallet,
  CalendarDays,
  Download,
  Search,
  ChevronRight,
  Sprout,
  MessageCircle,
  X,
  Pencil,
  Trash2,
  Menu,
  Info,
  RefreshCw,
  Check,
  ArrowRight,
  Landmark,
} from "lucide-react";
import {
  CATEGORIES,
  SOURCES,
  KEY,
  today,
  createEntry,
  sample,
  selectPeriod,
  totals,
  daily,
  breakdown,
  parseQuick,
  csv,
  read,
  money,
  shortDate,
  shift,
} from "./ledger.js";
const nav = [
  ["Overview", LayoutDashboard],
  ["Transactions", List],
  ["Insights", ChartNoAxesCombined],
  ["Money basics", BookOpen],
];
const periods = [
  ["today", "Today"],
  ["week", "Last 7 days"],
  ["month", "This month"],
  ["all", "All time"],
];
const blank = (type = "income") => ({
  type,
  amount: "",
  category: CATEGORIES[type][0],
  source: SOURCES[0],
  date: today(),
  note: "",
});
export default function App() {
  const [entries, setEntries] = useState(() => {
      try {
        return read(localStorage);
      } catch {
        return sample();
      }
    }),
    [page, setPage] = useState("Overview"),
    [period, setPeriod] = useState("week"),
    [source, setSource] = useState("All sources"),
    [search, setSearch] = useState(""),
    [filter, setFilter] = useState("all"),
    [form, setForm] = useState(null),
    [error, setError] = useState(""),
    [quick, setQuick] = useState(""),
    [quickError, setQuickError] = useState(""),
    [toast, setToast] = useState(""),
    [mobile, setMobile] = useState(false),
    [storageError, setStorageError] = useState(false);
  const dialog = useRef(null);
  useEffect(() => {
    try {
      localStorage.setItem(KEY, JSON.stringify(entries));
      setStorageError(false);
    } catch {
      setStorageError(true);
    }
  }, [entries]);
  useEffect(() => {
    if (form && !dialog.current.open) dialog.current.showModal();
    else if (!form && dialog.current.open) dialog.current.close();
  }, [form]);
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(""), 3500);
    return () => clearTimeout(t);
  }, [toast]);
  const selected = selectPeriod(entries, period).filter(
      (e) => source === "All sources" || e.source === source,
    ),
    stats = totals(selected),
    records = [...selected].sort((a, b) => b.date.localeCompare(a.date));
  const filtered = records.filter(
    (e) =>
      (filter === "all" || e.type === filter) &&
      [e.note, e.category, e.source, e.date]
        .join(" ")
        .toLowerCase()
        .includes(search.toLowerCase()),
  );
  const open = (data = blank()) => {
      setError("");
      setForm(data);
    },
    close = () => {
      setForm(null);
      setError("");
    },
    jump = (p) => {
      setPage(p);
      setMobile(false);
      setSearch("");
      setFilter("all");
    };
  function save(e) {
    e.preventDefault();
    try {
      const entry = createEntry(form);
      setEntries((old) => [entry, ...old.filter((x) => x.id !== entry.id)]);
      setToast(form.id ? "Entry updated" : "Entry saved on this device");
      close();
    } catch (err) {
      setError(err.message);
    }
  }
  function remove(e) {
    if (confirm("Remove this demo entry?")) {
      setEntries((old) => old.filter((x) => x.id !== e.id));
      setToast("Entry removed");
    }
  }
  function reset() {
    if (confirm("Replace local entries with the original sample data?")) {
      setEntries(sample());
      setToast("Sample data restored");
    }
  }
  function download() {
    const url = URL.createObjectURL(
      new Blob([csv(filtered)], { type: "text/csv;charset=utf-8" }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = "amka-demo-ledger.csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    setToast("CSV downloaded");
  }
  function preview(e) {
    e.preventDefault();
    const p = parseQuick(quick);
    if (!p) {
      setQuickError(
        "Start with “Sold R450” or “Spent R150”. Enter one amount only.",
      );
      return;
    }
    setQuickError("");
    open(p);
    setQuick("");
  }
  function row(e) {
    const Icon = e.type === "income" ? ArrowDownLeft : ArrowUpRight;
    return (
      <div className="entry" key={e.id}>
        <div className={"entry-icon " + e.type}>
          <Icon size={19} />
        </div>
        <div className="entry-text">
          <strong>{e.note || e.category}</strong>
          <span>
            {e.category} · {e.source}
            <span className="mobile-date"> · {shortDate(e.date)}</span>
          </span>
        </div>
        <span className="entry-date">{shortDate(e.date)}</span>
        <strong className={"entry-amount " + e.type}>
          {e.type === "income" ? "+" : "−"}
          {money(e.cents)}
        </strong>
        {page === "Transactions" && (
          <div className="row-actions">
            <button
              className="icon-button"
              aria-label={"Edit " + (e.note || e.category)}
              onClick={() => open({ ...e, amount: (e.cents / 100).toFixed(2) })}
            >
              <Pencil size={17} />
            </button>
            <button
              className="icon-button danger"
              aria-label={"Remove " + (e.note || e.category)}
              onClick={() => remove(e)}
            >
              <Trash2 size={17} />
            </button>
          </div>
        )}
      </div>
    );
  }
  function summary() {
    const date = today();
    const periodLabel =
      period === "today"
        ? shortDate(date)
        : period === "week"
          ? shortDate(shift(date, -6)) + " – " + shortDate(date)
          : period === "month"
            ? shortDate(date.slice(0, 7) + "-01") + " – " + shortDate(date)
            : "All recorded dates";
    const noRecords = selected.length === 0;
    return (
      <>
        <div className="data-basis" role="note">
          <Info size={17} />
          <span>
            <strong>
              {periodLabel} · ZAR · {selected.length} confirmed demo{" "}
              {selected.length === 1 ? "entry" : "entries"}
            </strong>
            <br />
            Based only on recorded entries. Missing records mean unknown
            activity, not zero activity.
          </span>
        </div>
        <div className="stats-grid">
          <article className="stat total">
            <div className="stat-head">
              <span>Net recorded movement</span>
              <Wallet size={21} />
            </div>
            <strong>{noRecords ? "—" : money(stats.net)}</strong>
            <small>
              Recorded income less expenses · not a balance or profit
            </small>
          </article>
          {["income", "expense"].map((type) => (
            <article className="stat" key={type}>
              <div className="stat-head">
                <span>
                  {type === "income" ? "Recorded income" : "Recorded expenses"}
                </span>
                <span className={"entry-icon " + type}>
                  {type === "income" ? (
                    <ArrowDownLeft size={20} />
                  ) : (
                    <ArrowUpRight size={20} />
                  )}
                </span>
              </div>
              <strong>
                {noRecords
                  ? "—"
                  : money(type === "income" ? stats.income : stats.expenses)}
              </strong>
              <small>
                {selected.filter((e) => e.type === type).length} {type} entries
              </small>
            </article>
          ))}
        </div>
      </>
    );
  }
  function chart() {
    const days = daily(selected),
      peak = Math.max(1, ...days.flatMap((d) => [d.income, d.expenses]));
    return (
      <section className="card">
        <div className="card-heading">
          <div>
            <h2>Recorded activity</h2>
            <p>
              Last 7 days in the selected period · unrecorded activity is
              unknown
            </p>
          </div>
          <span className="chart-legend">
            <i /> In <i /> Out
          </span>
        </div>
        {!selected.length ? (
          <p className="empty">
            No confirmed demo entries in this period. Activity is unknown.
          </p>
        ) : (
          <div className="chart">
            <div className="chart-ticks">
              <span>{money(peak)}</span>
              <span>{money(peak / 2)}</span>
              <span>R 0</span>
            </div>
            <div className="chart-bars">
              {days.map((d) => (
                <div className="day" key={d.date}>
                  <div
                    className="bars"
                    aria-label={
                      shortDate(d.date) +
                      (d.count === 0
                        ? ": no records, activity unknown"
                        : ": recorded income " +
                          money(d.income) +
                          ", expenses " +
                          money(d.expenses))
                    }
                    title={
                      shortDate(d.date) +
                      (d.count === 0
                        ? " · No records (activity unknown)"
                        : " · " +
                          money(d.income) +
                          " in · " +
                          money(d.expenses) +
                          " out")
                    }
                  >
                    <i style={{ height: (100 * d.income) / peak + "%" }} />
                    <i style={{ height: (100 * d.expenses) / peak + "%" }} />
                  </div>
                  <span>{shortDate(d.date)}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>
    );
  }
  function categories(type) {
    const list = breakdown(selected, type),
      sum = type === "income" ? stats.income : stats.expenses;
    return (
      <section className="card">
        <div className="card-heading">
          <div>
            <h2>
              {type === "income" ? "Income breakdown" : "Spending breakdown"}
            </h2>
            <p>By category in selected period</p>
          </div>
        </div>
        {list.length ? (
          list.map((x) => (
            <div className="category" key={x.category}>
              <div>
                <span>{x.category}</span>
                <strong>{money(x.cents)}</strong>
              </div>
              <div className="progress">
                <span
                  className={type}
                  style={{ width: (x.cents / sum) * 100 + "%" }}
                />
              </div>
            </div>
          ))
        ) : (
          <p className="empty">
            No recorded entries in this period. Activity is unknown.
          </p>
        )}
      </section>
    );
  }
  return (
    <div className="shell">
      {mobile && (
        <button
          className="overlay"
          aria-label="Close navigation"
          onClick={() => setMobile(false)}
        />
      )}
      <aside className={"sidebar " + (mobile ? "open" : "")}>
        <a
          href="#"
          className="brand"
          onClick={(e) => {
            e.preventDefault();
            jump("Overview");
          }}
        >
          <span className="brand-mark">
            <Sprout size={26} />
          </span>
          <span>
            <b>
              amka<span>.</span>
            </b>
            <small>FINANCE</small>
          </span>
        </a>
        <div className="side-divider" />
        <small className="nav-label">WORKSPACE</small>
        <nav>
          {nav.map(([name, Icon]) => (
            <button
              key={name}
              onClick={() => jump(name)}
              className={page === name ? "active" : ""}
              aria-current={page === name ? "page" : undefined}
            >
              <Icon size={19} />
              {name}
              {page === name && (
                <ChevronRight size={16} className="nav-arrow" />
              )}
            </button>
          ))}
        </nav>
        <div className="side-bottom">
          <div className="side-note">
            <Info size={18} />
            <div>
              <strong>Demo workspace</strong>
              <p>
                Sample records stay on this browser. Don't enter real financial
                details.
              </p>
            </div>
          </div>
          <button onClick={reset}>
            <RefreshCw size={17} /> Reset sample data
          </button>
          <a
            href="https://asilitech-website.vercel.app/amka"
            target="_blank"
            rel="noreferrer"
          >
            An Asili Tech product <ArrowUpRight size={14} />
          </a>
        </div>
      </aside>
      <main>
        <header className="topbar">
          <div>
            <button
              className="icon-button mobile-menu"
              aria-label="Open navigation"
              onClick={() => setMobile(true)}
            >
              <Menu />
            </button>
            <span className="breadcrumb">
              My workspace <ChevronRight size={14} /> <b>{page}</b>
            </span>
          </div>
          <div className="top-right">
            <span className="demo-label">
              <i /> AMKA 2.0 demo
            </span>
            <span className="avatar" aria-label="Demo account">
              A
            </span>
          </div>
        </header>
        <div className="main-content">
          <div className="page-heading">
            <div>
              <p className="eyebrow">
                <CalendarDays size={15} />{" "}
                {new Intl.DateTimeFormat("en-ZA", {
                  dateStyle: "long",
                  timeZone: "Africa/Johannesburg",
                }).format(new Date())}
              </p>
              <h1>{page === "Overview" ? "Your money, in focus." : page}</h1>
              <p>
                {
                  {
                    Overview:
                      "Understand your confirmed recorded income and expenses.",
                    Transactions:
                      "Manage the records you have added to this device.",
                    Insights: "Understand patterns in your recorded cash flow.",
                    "Money basics":
                      "Build confidence with simple bookkeeping concepts.",
                  }[page]
                }
              </p>
            </div>
            <button className="primary" onClick={() => open()}>
              <Plus size={20} /> Add transaction
            </button>
          </div>
          {storageError && (
            <p className="alert" role="alert">
              Browser storage is unavailable. Changes may be lost on reload.
            </p>
          )}
          {page !== "Money basics" && (
            <div className="toolbar">
              <div className="segmented" aria-label="Date period">
                {periods.map(([key, label]) => (
                  <button
                    key={key}
                    aria-pressed={period === key}
                    className={period === key ? "selected" : ""}
                    onClick={() => setPeriod(key)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <label className="source-select">
                <span>Source</span>
                <select
                  value={source}
                  onChange={(e) => setSource(e.target.value)}
                >
                  {["All sources", ...SOURCES].map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </label>
            </div>
          )}
          {(page === "Overview" || page === "Insights") && summary()}
          {page === "Overview" && (
            <>
              <div className="dashboard-grid">
                {chart()}
                <section className="card quick-card">
                  <div className="quick-icon">
                    <MessageCircle size={25} />
                  </div>
                  <h2>Quick entry</h2>
                  <p>
                    Practice recording cash in plain language. Review the
                    details before saving.
                  </p>
                  <form onSubmit={preview}>
                    <label htmlFor="quick">What happened?</label>
                    <textarea
                      id="quick"
                      placeholder="e.g. Sold R450 today"
                      maxLength={120}
                      value={quick}
                      onChange={(e) => setQuick(e.target.value)}
                      required
                    />
                    <div className="suggestions">
                      {["Sold R450 today", "Spent R150 on stock"].map((s) => (
                        <button
                          type="button"
                          key={s}
                          onClick={() => {
                            setQuick(s);
                            setQuickError("");
                          }}
                        >
                          {s}
                        </button>
                      ))}
                    </div>
                    {quickError && <p className="alert">{quickError}</p>}
                    <button className="primary" type="submit">
                      Review entry <ArrowRight size={18} />
                    </button>
                  </form>
                  <small>
                    On-device text parser · Not connected to WhatsApp
                  </small>
                </section>
              </div>
              <section className="card">
                <div className="card-heading">
                  <div>
                    <h2>Recent transactions</h2>
                    <p>Your latest records in this period</p>
                  </div>
                  <button
                    className="text-button"
                    onClick={() => jump("Transactions")}
                  >
                    View all <ChevronRight size={17} />
                  </button>
                </div>
                {records.length ? (
                  records.slice(0, 5).map(row)
                ) : (
                  <p className="empty">
                    No transactions yet. Add a sample entry.
                  </p>
                )}
              </section>
            </>
          )}
          {page === "Transactions" && (
            <section className="card">
              <div className="card-heading">
                <div>
                  <h2>Ledger</h2>
                  <p>{filtered.length} records shown</p>
                </div>
                <button className="secondary" onClick={download}>
                  <Download size={17} /> Export CSV
                </button>
              </div>
              <div className="ledger-toolbar">
                <label className="search">
                  <Search size={18} />
                  <input
                    aria-label="Search transactions"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="Search transactions…"
                  />
                </label>
                <select
                  aria-label="Filter by transaction type"
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                >
                  <option value="all">All types</option>
                  <option value="income">Money in</option>
                  <option value="expense">Money out</option>
                </select>
              </div>
              {filtered.length ? (
                filtered.map(row)
              ) : (
                <p className="empty">No matching entries.</p>
              )}
            </section>
          )}
          {page === "Insights" && (
            <>
              <div className="dashboard-grid insights">
                {chart()}
                {categories("expense")}
              </div>
              <div className="dashboard-grid insights">
                {categories("income")}
                <section className="card insight-note">
                  <Landmark size={27} />
                  <h2>What is net recorded movement?</h2>
                  <p>
                    Money recorded coming in minus money recorded going out. It
                    is not your bank balance, accounting profit or credit score.
                    Missing entries mean unknown activity, not a measured zero.
                  </p>
                  <button
                    className="text-button"
                    onClick={() => jump("Money basics")}
                  >
                    Learn the basics <ArrowRight size={17} />
                  </button>
                </section>
              </div>
            </>
          )}
          {page === "Money basics" && (
            <div className="learning">
              {[
                [
                  "Income",
                  "Money received for work, sales, wages or other sources. Record it when it arrives.",
                ],
                [
                  "Expenses",
                  "Money paid out. Keep stock purchases, transport, household and other expenses in their own categories.",
                ],
                [
                  "Cash flow",
                  "Subtract recorded cash going out from cash coming in for the same period. This does not measure all business assets or liabilities.",
                ],
                [
                  "Record keeping",
                  "Use consistent dates and categories. Review your ledger against receipts and correct mistakes. AMKA does not verify your records.",
                ],
              ].map(([title, body], i) => (
                <section className="card" key={title}>
                  <span className="lesson-icon">
                    {
                      [
                        <ArrowDownLeft />,
                        <ArrowUpRight />,
                        <Wallet />,
                        <List />,
                      ][i]
                    }
                  </span>
                  <h2>{title}</h2>
                  <p>{body}</p>
                </section>
              ))}
            </div>
          )}
          <footer>
            AMKA Finance · Asili Tech{" "}
            <span>
              Local demonstration only — no bank connection, lending or
              financial advice.
            </span>
          </footer>
        </div>
      </main>
      <dialog
        ref={dialog}
        onClose={close}
        onCancel={close}
        className="modal"
        aria-labelledby="entry-title"
      >
        {form && (
          <form onSubmit={save}>
            <div className="card-heading">
              <div>
                <h2 id="entry-title">
                  {form.id ? "Edit demo entry" : "Review transaction proposal"}
                </h2>
                <p>
                  Use fictional details only. Review the amount, date and
                  direction before confirming. This demo is not an authoritative
                  ledger.
                </p>
              </div>
              <button
                type="button"
                className="icon-button"
                aria-label="Close form"
                onClick={close}
              >
                <X />
              </button>
            </div>
            <div className="segmented type-picker">
              {["income", "expense"].map((type) => (
                <button
                  type="button"
                  key={type}
                  aria-pressed={form.type === type}
                  className={form.type === type ? "selected" : ""}
                  onClick={() =>
                    setForm({ ...form, type, category: CATEGORIES[type][0] })
                  }
                >
                  {type === "income" ? "Money in" : "Money out"}
                </button>
              ))}
            </div>
            <label>
              Amount (ZAR)
              <input
                required
                inputMode="decimal"
                placeholder="0.00"
                value={form.amount}
                onChange={(e) => setForm({ ...form, amount: e.target.value })}
              />
            </label>
            <div className="form-grid">
              <label>
                Date
                <input
                  required
                  type="date"
                  max={today()}
                  value={form.date}
                  onChange={(e) => setForm({ ...form, date: e.target.value })}
                />
              </label>
              <label>
                Source
                <select
                  value={form.source}
                  onChange={(e) => setForm({ ...form, source: e.target.value })}
                >
                  {SOURCES.map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </label>
            </div>
            <label>
              Category
              <select
                value={form.category}
                onChange={(e) => setForm({ ...form, category: e.target.value })}
              >
                {CATEGORIES[form.type].map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>
            <label>
              Note (optional)
              <input
                maxLength={120}
                placeholder="e.g. Market sales"
                value={form.note}
                onChange={(e) => setForm({ ...form, note: e.target.value })}
              />
            </label>
            {error && (
              <p role="alert" className="alert">
                {error}
              </p>
            )}
            <div className="modal-actions">
              <button className="secondary" type="button" onClick={close}>
                Cancel
              </button>
              <button type="submit" className="primary">
                <Check size={18} />{" "}
                {form.id ? "Save demo correction" : "Confirm demo entry"}
              </button>
            </div>
          </form>
        )}
      </dialog>
      {toast && (
        <div className="toast" role="status">
          <Check size={18} />
          {toast}
        </div>
      )}
    </div>
  );
}
