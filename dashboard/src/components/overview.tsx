"use client";
import { useEffect, useState } from "react";
import {
  ArrowDownLeft,
  ArrowUpRight,
  Activity,
  CalendarDays,
  ChevronRight,
  Clock3,
  Wallet,
  Plus,
  Info,
  RefreshCw,
  List,
  MessageCircle,
} from "lucide-react";
import type { Business, Entry, Overview, Period } from "@/shared/contracts";
import { api, aborted, message } from "@/shared/api";
import { money, formatDay, shiftDay, localDateTime } from "@/shared/format";
import { Card, Empty, ErrorBox, Loading } from "./common";

const periods = [
  ["today", "Today"],
  ["yesterday", "Yesterday"],
  ["week", "This week"],
  ["month", "This month"],
] as const;

export function Source({ source }: { source: "whatsapp" | "web" }) {
  return (
    <span className={`source ${source === "whatsapp" ? "source-wa" : ""}`}>
      {source === "whatsapp" ? (
        <MessageCircle size={13} />
      ) : (
        <Wallet size={13} />
      )}{" "}
      {source === "whatsapp" ? "WhatsApp" : "Web"}
    </span>
  );
}
export function EntryLine({
  entry,
  onClick,
}: {
  entry: Entry;
  onClick?: () => void;
}) {
  const icon =
    entry.direction === "income" ? (
      <ArrowDownLeft size={20} />
    ) : (
      <ArrowUpRight size={20} />
    );
  return (
    <button
      className="entry-line"
      disabled={!onClick}
      onClick={onClick}
      type="button"
    >
      <span className={`entry-icon ${entry.direction}`}>{icon}</span>
      <div className="entry-main">
        <strong>{entry.description}</strong>
        <small>
          {localDateTime(entry.occurred_at, entry.time_precision === "date")}{" "}
          <span>·</span> <Source source={entry.source} />
        </small>
      </div>
      <span className={`entry-value ${entry.direction}`}>
        {entry.direction === "income" ? "+" : "−"}
        {money(entry.amount)}
      </span>
      {onClick && <ChevronRight size={17} className="entry-arrow" />}
    </button>
  );
}

export default function OverviewPage({
  business,
  onTransactions,
  onRecord,
}: {
  business: Business;
  onTransactions: () => void;
  onRecord: () => void;
}) {
  const [period, setPeriod] = useState<Period>("month"),
    [data, setData] = useState<Overview | null>(null),
    [entries, setEntries] = useState<Entry[]>([]),
    [entryError, setEntryError] = useState(""),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(true),
    [loadingEntries, setLoadingEntries] = useState(false),
    [refresh, setRefresh] = useState(0),
    [daily, setDaily] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let disposed = false;
    setLoading(true);
    setData(null);
    setEntries([]);
    setError("");
    setEntryError("");
    setLoadingEntries(true);
    (async () => {
      try {
        const report = await api<Overview>(
          `businesses/${business.id}/reports/overview?period=${period}`,
          { signal: controller.signal },
        );
        if (disposed) return;
        setData(report);
        setLoading(false);
        try {
          const recent = await api<Entry[]>(
            `businesses/${business.id}/transactions?start=${report.summary.period_start}&end=${report.summary.period_end_exclusive}&limit=6&offset=0`,
            { signal: controller.signal },
          );
          if (!disposed) setEntries(recent);
        } catch (e) {
          if (!disposed && !aborted(e)) setEntryError(message(e));
        }
      } catch (e) {
        if (!disposed && !aborted(e)) setError(message(e));
      } finally {
        if (!disposed) {
          setLoading(false);
          setLoadingEntries(false);
        }
      }
    })();
    return () => {
      disposed = true;
      controller.abort();
    };
  }, [business.id, period, refresh]);
  const summary = data?.summary;
  const range = summary
    ? `${formatDay(summary.period_start, true)} – ${formatDay(shiftDay(summary.period_end_exclusive, -1), true)}`
    : "";
  const metrics = [
    {
      name: "Recorded income",
      value: summary?.recorded_income,
      icon: ArrowDownLeft,
      className: "income",
      note: "Confirmed inflows",
    },
    {
      name: "Recorded expenses",
      value: summary?.recorded_expenses,
      icon: ArrowUpRight,
      className: "expense",
      note: "Confirmed outflows",
    },
    {
      name: "Net recorded movement",
      value: summary?.net_recorded_movement,
      icon: Activity,
      className: "net",
      note: "Income minus expenses",
    },
  ];
  const maximum = data
    ? Math.max(
        1,
        ...data.daily.flatMap((d) => [
          Number(d.recorded_income ?? 0),
          Number(d.recorded_expenses ?? 0),
        ]),
      )
    : 1;
  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">
            <span className="status-dot" /> FINANCIAL OVERVIEW
          </span>
          <h1>{business.display_name}</h1>
          <p>Understand your confirmed business activity.</p>
        </div>
        <button
          className="btn secondary"
          onClick={() => setRefresh((v) => v + 1)}
          disabled={loading}
        >
          <RefreshCw size={17} className={loading ? "spin" : ""} /> Refresh
        </button>
      </div>
      <div className="period-row">
        <div className="period-tabs" role="group" aria-label="Report period">
          {periods.map(([value, label]) => (
            <button
              key={value}
              aria-pressed={period === value}
              className={period === value ? "selected" : ""}
              onClick={() => setPeriod(value)}
              disabled={loading && period === value}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="date-range">
          <CalendarDays size={16} />
          {range || "Johannesburg calendar"}
        </div>
      </div>
      <ErrorBox error={error} />
      {loading ? (
        <Loading label="Loading your confirmed activity…" />
      ) : (
        data && (
          <>
            <div className="metrics">
              {metrics.map((metric) => (
                <article
                  className={`metric ${metric.className}`}
                  key={metric.name}
                >
                  <div className="metric-top">
                    <span>{metric.name}</span>
                    <span className="metric-icon">
                      <metric.icon size={22} />
                    </span>
                  </div>
                  <strong className="metric-value" title={money(metric.value)}>
                    {money(metric.value)}
                  </strong>
                  <small>
                    {summary!.has_records
                      ? metric.note
                      : "No confirmed records"}
                  </small>
                </article>
              ))}
            </div>
            <div className="overview-grid">
              <Card
                title="Recorded activity"
                sub={`${summary!.confirmed_count} confirmed ${summary!.confirmed_count === 1 ? "entry" : "entries"} in this period`}
                action={
                  <button
                    className="btn secondary small"
                    aria-pressed={daily}
                    onClick={() => setDaily((v) => !v)}
                  >
                    <List size={16} />
                    {daily ? "Chart" : "Daily totals"}
                  </button>
                }
                className="chart-card"
              >
                {!summary!.has_records ? (
                  <Empty
                    title="No recorded activity yet"
                    description="There are no confirmed transactions in this period. That does not mean your business had no activity."
                  >
                    {business.role !== "viewer" && (
                      <button className="btn primary" onClick={onRecord}>
                        <Plus size={16} /> Record transaction
                      </button>
                    )}
                  </Empty>
                ) : daily ? (
                  <div className="daily-table-wrap">
                    <table className="data-table daily-table">
                      <thead>
                        <tr>
                          <th>Day</th>
                          <th>Income</th>
                          <th>Expenses</th>
                          <th>Net</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.daily.map((d) => (
                          <tr key={d.day}>
                            <td>{formatDay(d.day)}</td>
                            <td>{money(d.recorded_income)}</td>
                            <td>{money(d.recorded_expenses)}</td>
                            <td>{money(d.net_recorded_movement)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <div className="chart-wrap">
                    <div className="legend">
                      <span>
                        <i className="income-dot" /> Income
                      </span>
                      <span>
                        <i className="expense-dot" /> Expenses
                      </span>
                      <span>
                        <i className="unknown-dot" /> No records
                      </span>
                    </div>
                    <div
                      className="chart"
                      aria-label="Daily confirmed income and expenses"
                    >
                      <div className="chart-y">
                        <small>{money(String(Math.round(maximum)))}</small>
                        <small>{money(String(Math.round(maximum / 2)))}</small>
                        <small>R 0</small>
                      </div>
                      <div className="chart-plot">
                        <div className="chart-gridlines" />
                        {data.daily.map((d, i) => (
                          <div
                            className="chart-col"
                            key={d.day}
                            title={`${formatDay(d.day)}: ${d.has_records ? `Income ${money(d.recorded_income)}, expenses ${money(d.recorded_expenses)}` : "No confirmed records"}`}
                          >
                            <div className="chart-pair">
                              {d.has_records ? (
                                <>
                                  <span
                                    className="bar income-bar"
                                    style={{
                                      height: `${(Number(d.recorded_income) / maximum) * 100}%`,
                                    }}
                                  />
                                  <span
                                    className="bar expense-bar"
                                    style={{
                                      height: `${(Number(d.recorded_expenses) / maximum) * 100}%`,
                                    }}
                                  />
                                </>
                              ) : (
                                <span className="unknown-bar" />
                              )}
                            </div>
                            <small>
                              {data.daily.length <= 14 ||
                              i % 5 === 0 ||
                              i === data.daily.length - 1
                                ? Number(d.day.slice(-2))
                                : ""}
                            </small>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>
                )}
                <div className="chart-foot">
                  <Info size={16} />
                  <span>
                    Based on confirmed, non-voided entries. Days without records
                    represent unknown activity.
                  </span>
                </div>
              </Card>
              <Card
                title="Period snapshot"
                sub={range}
                className="snapshot-card"
              >
                <div className="snapshot-stat">
                  <span className="snapshot-icon">
                    <Clock3 size={22} />
                  </span>
                  <div>
                    <span>Confirmed transactions</span>
                    <strong>{summary!.confirmed_count}</strong>
                  </div>
                </div>
                <div className="thin-line" />
                <div className="snapshot-detail">
                  <span>Currency</span>
                  <b>ZAR · South African rand</b>
                </div>
                <div className="snapshot-detail">
                  <span>Timezone</span>
                  <b>Africa/Johannesburg</b>
                </div>
                <div className="snapshot-detail">
                  <span>Period</span>
                  <b>{periods.find((p) => p[0] === period)?.[1]}</b>
                </div>
                <div className="notice-panel">
                  <Info size={19} />
                  <span>
                    Net recorded movement is not your bank balance, accounting
                    profit or taxable profit.
                  </span>
                </div>
              </Card>
            </div>
            <Card
              title="Recent confirmed transactions"
              sub="Latest entries within the selected report period"
              action={
                <button className="text-link" onClick={onTransactions}>
                  View transactions <ChevronRight size={17} />
                </button>
              }
            >
              <ErrorBox error={entryError} />
              {loadingEntries ? (
                <Loading label="Loading transactions…" />
              ) : entries.length ? (
                <div className="entry-list">
                  {entries.map((entry) => (
                    <EntryLine
                      key={entry.id}
                      entry={entry}
                      onClick={onTransactions}
                    />
                  ))}
                </div>
              ) : (
                !entryError && (
                  <Empty
                    title="No confirmed transactions"
                    description="When you confirm a transaction, it appears here."
                  />
                )
              )}
            </Card>
          </>
        )
      )}
    </>
  );
}
