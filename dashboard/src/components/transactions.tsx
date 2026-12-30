"use client";
import { useEffect, useState, useRef, type FormEvent } from "react";
import {
  ArrowDownLeft,
  ArrowUpRight,
  Plus,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  Search,
  ArrowLeft,
  History,
  Check,
  Trash2,
  Pencil,
  AlertTriangle,
  X,
  RefreshCw,
} from "lucide-react";
import type {
  Business,
  Direction,
  Entry,
  Proposal,
  Reconciliation,
} from "@/shared/contracts";
import { api, ApiError, aborted, message } from "@/shared/api";
import {
  localDay,
  shiftDay,
  money,
  validAmount,
  localDateTime,
} from "@/shared/format";
import { Card, Empty, ErrorBox, Loading, SuccessBox } from "./common";
import { Source } from "./overview";

type Input = {
  direction: Direction;
  amount: string;
  day: string;
  time: string;
  description: string;
};
const blank = (): Input => ({
  direction: "income",
  amount: "",
  day: localDay(),
  time: "",
  description: "",
});
const payload = (input: Input) => ({
  direction: input.direction,
  amount: input.amount.trim(),
  currency: "ZAR",
  occurred_at: `${input.day}T${input.time.length === 5 ? input.time + ":00" : input.time}+02:00`,
  description: input.description.trim(),
});
function valid(input: Input) {
  return (
    validAmount(input.amount.trim()) &&
    /^\d{4}-\d{2}-\d{2}$/.test(input.day) &&
    /^\d{2}:\d{2}(?::\d{2})?$/.test(input.time) &&
    !!input.description.trim() &&
    input.day <= localDay()
  );
}
function entryInput(entry: Entry): Input {
  const dt = new Date(entry.occurred_at);
  const locale = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Johannesburg",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }).format(dt);
  return {
    direction: entry.direction,
    amount: entry.amount,
    day: localDay(dt),
    time: entry.time_precision === "date" ? "" : locale,
    description: entry.description,
  };
}
function Fields({
  value,
  onChange,
  disabled = false,
}: {
  value: Input;
  onChange: (i: Input) => void;
  disabled?: boolean;
}) {
  return (
    <fieldset className="field-set" disabled={disabled}>
      <legend className="sr-only">Transaction fields</legend>
      <div
        className="direction-picker"
        role="group"
        aria-label="Transaction type"
      >
        <button
          type="button"
          aria-pressed={value.direction === "income"}
          className={value.direction === "income" ? "selected income" : ""}
          onClick={() => onChange({ ...value, direction: "income" })}
        >
          <ArrowDownLeft size={20} /> Income
        </button>
        <button
          type="button"
          aria-pressed={value.direction === "expense"}
          className={value.direction === "expense" ? "selected expense" : ""}
          onClick={() => onChange({ ...value, direction: "expense" })}
        >
          <ArrowUpRight size={20} /> Expense
        </button>
      </div>
      <label>
        Amount (ZAR)
        <div className="currency-input">
          <span>R</span>
          <input
            required
            inputMode="decimal"
            value={value.amount}
            onChange={(e) => onChange({ ...value, amount: e.target.value })}
            placeholder="0.00"
            maxLength={20}
          />
        </div>
      </label>
      <label>
        Description
        <input
          required
          maxLength={240}
          value={value.description}
          onChange={(e) => onChange({ ...value, description: e.target.value })}
          placeholder="e.g. Bread sales"
        />
      </label>
      <div className="form-grid">
        <label>
          Transaction date
          <input
            required
            type="date"
            value={value.day}
            max={localDay()}
            onChange={(e) => onChange({ ...value, day: e.target.value })}
          />
        </label>
        <label>
          Local time (SAST)
          <input
            required
            type="time"
            step={1}
            value={value.time}
            onChange={(e) => onChange({ ...value, time: e.target.value })}
          />
        </label>
      </div>
    </fieldset>
  );
}
function EntryFacts({
  entry,
}: {
  entry: Pick<
    Entry,
    "direction" | "amount" | "description" | "occurred_at" | "time_precision"
  >;
}) {
  return (
    <dl className="facts">
      <div>
        <dt>Type</dt>
        <dd>{entry.direction === "income" ? "Income" : "Expense"}</dd>
      </div>
      <div>
        <dt>Amount</dt>
        <dd className="money">{money(entry.amount)}</dd>
      </div>
      <div>
        <dt>Description</dt>
        <dd>{entry.description}</dd>
      </div>
      <div>
        <dt>Date</dt>
        <dd>
          {localDateTime(entry.occurred_at, entry.time_precision === "date")}
        </dd>
      </div>
    </dl>
  );
}
function RecordPanel({
  business,
  onClose,
  onSaved,
}: {
  business: Business;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [input, setInput] = useState<Input>(blank),
    [proposal, setProposal] = useState<Proposal | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const request = useRef<{ fingerprint: string; key: string } | null>(null);
  async function prepare(e: FormEvent) {
    e.preventDefault();
    if (busy || !valid(input)) return;
    setBusy(true);
    setError("");
    const body = payload(input);
    const fingerprint = JSON.stringify(body);
    if (request.current?.fingerprint !== fingerprint)
      request.current = { fingerprint, key: crypto.randomUUID() };
    try {
      const result = await api<Proposal>(
        `businesses/${business.id}/proposals`,
        { method: "POST", body, key: request.current.key },
      );
      setProposal(result);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  async function finish(action: "confirm" | "reject") {
    if (!proposal || busy) return;
    setBusy(true);
    setError("");
    try {
      await api(`proposals/${proposal.id}/${action}`, { method: "POST" });
      if (action === "confirm") onSaved();
      else onClose();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card
      title={proposal ? "Review transaction" : "Record a transaction"}
      sub={
        proposal
          ? "This is not yet a financial record. Confirm only when every detail is correct."
          : "Enter a single completed business transaction."
      }
      action={
        <button
          className="icon-btn"
          disabled={busy}
          onClick={onClose}
          aria-label="Close record form"
        >
          <X size={20} />
        </button>
      }
      className="record-card"
    >
      <ErrorBox error={error} />
      {proposal ? (
        <>
          <EntryFacts entry={proposal} />
          <div className="notice-panel">
            <AlertTriangle size={19} />
            <span>
              Confirmation posts one immutable ledger record. Use rejection to
              discard this draft.
            </span>
          </div>
          <div className="button-row">
            <button
              className="btn primary"
              disabled={busy || proposal.state !== "pending"}
              onClick={() => finish("confirm")}
            >
              <Check size={17} />
              {busy ? "Working…" : "Confirm transaction"}
            </button>
            <button
              className="btn secondary"
              disabled={busy}
              onClick={() => finish("reject")}
            >
              Reject proposal
            </button>
          </div>
        </>
      ) : (
        <form className="stack-form" onSubmit={prepare}>
          <Fields value={input} onChange={setInput} disabled={busy} />
          <button className="btn primary" disabled={!valid(input) || busy}>
            {busy ? "Preparing…" : "Review transaction"}
            <ChevronRight size={17} />
          </button>
        </form>
      )}
    </Card>
  );
}
function ReconcilePanel({
  entry,
  business,
  onBack,
  onChanged,
}: {
  entry: Entry;
  business: Business;
  onBack: () => void;
  onChanged: () => void;
}) {
  const [record, setRecord] = useState<Reconciliation | null>(null),
    [error, setError] = useState(""),
    [success, setSuccess] = useState(""),
    [loading, setLoading] = useState(true),
    [refresh, setRefresh] = useState(0);
  const [kind, setKind] = useState<"correct" | "void" | null>(null),
    [input, setInput] = useState<Input>(blank),
    [reason, setReason] = useState(""),
    [review, setReview] = useState(false),
    [busy, setBusy] = useState(false);
  const request = useRef<{ fingerprint: string; key: string } | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    let disposed = false;
    setLoading(true);
    setError("");
    setRecord(null);
    api<Reconciliation>(`transactions/${entry.id}/reconciliation`, {
      signal: controller.signal,
    })
      .then((result) => {
        if (!disposed) setRecord(result);
      })
      .catch((e) => {
        if (!disposed && !aborted(e)) setError(message(e));
      })
      .finally(() => {
        if (!disposed) setLoading(false);
      });
    return () => {
      disposed = true;
      controller.abort();
    };
  }, [entry.id, refresh]);
  function start(action: "correct" | "void") {
    if (!record?.effective) return;
    setKind(action);
    setInput(entryInput(record.effective));
    setReason("");
    setReview(false);
    setError("");
    setSuccess("");
    request.current = null;
  }
  async function submit() {
    if (!record || !kind || !reason.trim() || busy || !review) return;
    setBusy(true);
    setError("");
    const body = {
      kind,
      reason: reason.trim(),
      expected_revision: record.revision,
      ...(kind === "correct" ? { replacement: payload(input) } : {}),
    };
    const fingerprint = JSON.stringify(body);
    if (request.current?.fingerprint !== fingerprint)
      request.current = { fingerprint, key: crypto.randomUUID() };
    try {
      await api(`transactions/${entry.id}/adjustments`, {
        method: "POST",
        body,
        key: request.current.key,
      });
      setKind(null);
      setReview(false);
      setSuccess(
        kind === "void"
          ? "Transaction voided. The original remains in history."
          : "Correction recorded; the original remains in history.",
      );
      setRefresh((v) => v + 1);
      onChanged();
    } catch (e) {
      setError(message(e));
      if (e instanceof ApiError && e.status === 409) {
        setReview(false);
        setKind(null);
        setRefresh((v) => v + 1);
      }
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <button className="text-link back-link" onClick={onBack}>
        <ArrowLeft size={18} /> Back to transactions
      </button>
      <Card
        title="Transaction reconciliation"
        sub="Review the original, current effective record and adjustment history."
        action={
          <button
            className="btn secondary small"
            onClick={() => setRefresh((v) => v + 1)}
            disabled={loading || busy}
          >
            <RefreshCw size={15} /> Refresh
          </button>
        }
      >
        <ErrorBox error={error} />
        <SuccessBox message={success} />
        {loading ? (
          <Loading />
        ) : (
          record && (
            <>
              <div className="revision-row">
                <span
                  className={`badge ${record.state === "voided" ? "danger" : "good"}`}
                >
                  {record.state}
                </span>
                <span>Revision {record.revision}</span>
              </div>
              <div className="reconcile-grid">
                <section>
                  <h3>Original record</h3>
                  <EntryFacts entry={record.original} />
                </section>
                <section>
                  <h3>Current effective record</h3>
                  {record.effective ? (
                    <EntryFacts entry={record.effective} />
                  ) : (
                    <div className="notice-panel">
                      Voided — excluded from financial totals.
                    </div>
                  )}
                </section>
              </div>
              {record.effective && business.role !== "viewer" && !kind && (
                <div className="button-row">
                  <button
                    className="btn secondary"
                    onClick={() => start("correct")}
                  >
                    <Pencil size={17} /> Correct transaction
                  </button>
                  <button
                    className="btn danger-outline"
                    onClick={() => start("void")}
                  >
                    <Trash2 size={17} /> Void transaction
                  </button>
                </div>
              )}
              {kind && (
                <section className="adjust-form">
                  <h3>
                    {review
                      ? "Review adjustment"
                      : kind === "correct"
                        ? "Correct transaction"
                        : "Void transaction"}
                  </h3>
                  {review ? (
                    <>
                      <div className="notice-panel">
                        <AlertTriangle size={19} />
                        <span>
                          {kind === "void"
                            ? "This will exclude the transaction from reports but retain its history."
                            : "This creates an append-only correction using the values below."}
                        </span>
                      </div>
                      {kind === "correct" && (
                        <EntryFacts
                          entry={{
                            ...payload(input),
                            time_precision: "timestamp",
                          }}
                        />
                      )}
                      <p>
                        <b>Reason:</b> {reason}
                      </p>
                      <div className="button-row">
                        <button
                          className={`btn ${kind === "void" ? "danger" : "primary"}`}
                          onClick={submit}
                          disabled={busy}
                        >
                          {busy
                            ? "Submitting…"
                            : kind === "void"
                              ? "Confirm void"
                              : "Confirm correction"}
                        </button>
                        <button
                          className="btn secondary"
                          disabled={busy}
                          onClick={() => setReview(false)}
                        >
                          Back to edit
                        </button>
                      </div>
                    </>
                  ) : (
                    <form
                      className="stack-form"
                      onSubmit={(e) => {
                        e.preventDefault();
                        setReview(true);
                      }}
                    >
                      {kind === "correct" && (
                        <Fields value={input} onChange={setInput} />
                      )}
                      <label>
                        Reason for adjustment
                        <textarea
                          required
                          maxLength={240}
                          value={reason}
                          onChange={(e) => setReason(e.target.value)}
                          placeholder="Explain the correction or void."
                        />
                      </label>
                      <div className="button-row">
                        <button
                          className="btn primary"
                          disabled={
                            !reason.trim() ||
                            (kind === "correct" && !valid(input))
                          }
                        >
                          Review adjustment
                        </button>
                        <button
                          type="button"
                          className="btn secondary"
                          onClick={() => setKind(null)}
                        >
                          Cancel
                        </button>
                      </div>
                    </form>
                  )}
                </section>
              )}
              <h3 className="history-heading">
                <History size={18} /> Adjustment history
              </h3>
              {record.adjustments.length ? (
                <div className="history-list">
                  {record.adjustments.map((a) => (
                    <article key={a.id}>
                      <span className="badge">
                        #{a.sequence} · {a.kind}
                      </span>
                      <div>
                        <strong>{a.reason}</strong>
                        <small>
                          {localDateTime(a.recorded_at)}
                          {a.amount ? ` · ${money(a.amount)}` : ""}
                        </small>
                      </div>
                    </article>
                  ))}
                </div>
              ) : (
                <p className="muted">
                  No adjustments. The original record is unchanged.
                </p>
              )}
            </>
          )
        )}
      </Card>
    </>
  );
}
export default function TransactionsPage({
  business,
  openRecord,
  onRecordClosed,
}: {
  business: Business;
  openRecord: boolean;
  onRecordClosed: () => void;
}) {
  const today = localDay();
  const [start, setStart] = useState(today.slice(0, 8) + "01"),
    [through, setThrough] = useState(today),
    [range, setRange] = useState({
      start: today.slice(0, 8) + "01",
      end: shiftDay(today, 1),
    }),
    [offset, setOffset] = useState(0),
    [entries, setEntries] = useState<Entry[]>([]),
    [loading, setLoading] = useState(true),
    [error, setError] = useState(""),
    [success, setSuccess] = useState(""),
    [refresh, setRefresh] = useState(0),
    [showRecord, setShowRecord] = useState(openRecord),
    [selected, setSelected] = useState<Entry | null>(null),
    [query, setQuery] = useState(""),
    [direction, setDirection] = useState("all");
  useEffect(() => {
    if (openRecord) {
      setSelected(null);
      setShowRecord(true);
    }
  }, [openRecord]);
  useEffect(() => {
    let disposed = false;
    const controller = new AbortController();
    setEntries([]);
    setError("");
    setLoading(true);
    api<Entry[]>(
      `businesses/${business.id}/transactions?start=${range.start}&end=${range.end}&limit=50&offset=${offset}`,
      { signal: controller.signal },
    )
      .then((data) => {
        if (!disposed) setEntries(data);
      })
      .catch((e) => {
        if (!disposed && !aborted(e)) setError(message(e));
      })
      .finally(() => {
        if (!disposed) setLoading(false);
      });
    return () => {
      disposed = true;
      controller.abort();
    };
  }, [business.id, range, offset, refresh]);
  const filtered = entries.filter(
    (e) =>
      (direction === "all" || e.direction === direction) &&
      e.description.toLowerCase().includes(query.toLowerCase()),
  );
  const saved = () => {
    setShowRecord(false);
    onRecordClosed();
    setSuccess("Transaction confirmed. Your ledger has been updated.");
    setRefresh((v) => v + 1);
  };
  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">
            <span className="status-dot" /> CONFIRMED LEDGER
          </span>
          <h1>Transactions</h1>
          <p>
            Review records, filter activity and keep a clear adjustment history.
          </p>
        </div>
        {business.role !== "viewer" && (
          <button
            className="btn primary"
            onClick={() => {
              setSelected(null);
              setShowRecord(true);
            }}
          >
            <Plus size={18} /> Record transaction
          </button>
        )}
      </div>
      <SuccessBox message={success} />
      {showRecord && business.role !== "viewer" && (
        <RecordPanel
          business={business}
          onClose={() => {
            setShowRecord(false);
            onRecordClosed();
          }}
          onSaved={saved}
        />
      )}
      {selected ? (
        <ReconcilePanel
          key={selected.id}
          entry={selected}
          business={business}
          onBack={() => setSelected(null)}
          onChanged={() => setRefresh((v) => v + 1)}
        />
      ) : (
        <Card
          title="Transaction history"
          sub="Confirmed, non-voided effective records only."
        >
          <form
            className="filter-bar"
            onSubmit={(e) => {
              e.preventDefault();
              setError("");
              try {
                const end = shiftDay(through, 1);
                if (
                  start >= end ||
                  (new Date(end).getTime() - new Date(start).getTime()) /
                    86400000 >
                    366
                )
                  throw new Error("Choose a range of 1 to 366 days.");
                setRange({ start, end });
                setOffset(0);
              } catch (e) {
                setError(e instanceof Error ? e.message : "Invalid dates.");
              }
            }}
          >
            <label>
              From
              <input
                type="date"
                value={start}
                required
                max={through}
                onChange={(e) => setStart(e.target.value)}
              />
            </label>
            <label>
              Through
              <input
                type="date"
                value={through}
                min={start}
                max={today}
                required
                onChange={(e) => setThrough(e.target.value)}
              />
            </label>
            <button className="btn secondary">
              <CalendarDays size={16} /> Apply dates
            </button>
          </form>
          <div className="filter-bar search-row">
            <label className="search-box">
              <Search size={19} />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search this page"
                aria-label="Search this page"
              />
            </label>
            <select
              aria-label="Filter this page by type"
              value={direction}
              onChange={(e) => setDirection(e.target.value)}
            >
              <option value="all">All types</option>
              <option value="income">Income</option>
              <option value="expense">Expenses</option>
            </select>
            <button
              className="btn secondary small"
              disabled={loading}
              onClick={() => setRefresh((v) => v + 1)}
            >
              <RefreshCw size={16} />
            </button>
          </div>
          <ErrorBox error={error} />
          {loading ? (
            <Loading label="Loading ledger…" />
          ) : (
            !error &&
            (filtered.length ? (
              <div className="table-scroll">
                <table className="data-table ledger-table">
                  <thead>
                    <tr>
                      <th>Description</th>
                      <th>Date</th>
                      <th>Channel</th>
                      <th>Type</th>
                      <th className="align-right">Amount</th>
                      <th>
                        <span className="sr-only">View</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map((entry) => (
                      <tr key={entry.id}>
                        <td>
                          <button
                            className="table-entry"
                            onClick={() => {
                              setSelected(entry);
                              setShowRecord(false);
                            }}
                          >
                            <span className={`entry-icon ${entry.direction}`}>
                              {entry.direction === "income" ? (
                                <ArrowDownLeft size={18} />
                              ) : (
                                <ArrowUpRight size={18} />
                              )}
                            </span>
                            <b>{entry.description}</b>
                          </button>
                        </td>
                        <td>
                          {localDateTime(
                            entry.occurred_at,
                            entry.time_precision === "date",
                          )}
                        </td>
                        <td>
                          <Source source={entry.source} />
                        </td>
                        <td>
                          <span
                            className={`badge ${entry.direction === "income" ? "good" : "warn"}`}
                          >
                            {entry.direction}
                          </span>
                        </td>
                        <td className={`align-right money ${entry.direction}`}>
                          {entry.direction === "income" ? "+" : "−"}
                          {money(entry.amount)}
                        </td>
                        <td>
                          <button
                            className="icon-btn"
                            aria-label={`Reconcile ${entry.description}`}
                            onClick={() => {
                              setSelected(entry);
                              setShowRecord(false);
                            }}
                          >
                            <ChevronRight size={18} />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty
                title={
                  entries.length
                    ? "No matches on this page"
                    : "No confirmed transactions"
                }
                description={
                  entries.length
                    ? "Change your search or type filter."
                    : "This period has no confirmed entries. Missing activity is unknown."
                }
              />
            ))
          )}
          <div className="pagination">
            <small>
              Page {Math.floor(offset / 50) + 1} · {filtered.length} of{" "}
              {entries.length} loaded records
            </small>
            <div className="button-row">
              <button
                className="btn secondary small"
                disabled={!offset || loading}
                onClick={() => setOffset((v) => Math.max(0, v - 50))}
              >
                <ChevronLeft size={16} /> Previous
              </button>
              <button
                className="btn secondary small"
                disabled={entries.length < 50 || loading || offset >= 10000}
                onClick={() => setOffset((v) => v + 50)}
              >
                Next <ChevronRight size={16} />
              </button>
            </div>
          </div>
        </Card>
      )}
    </>
  );
}
