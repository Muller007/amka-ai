"use client";
import { useEffect, useState, type FormEvent } from "react";
import {
  ClipboardCheck,
  MessageCircle,
  Clock3,
  Check,
  X,
  Pencil,
  RefreshCw,
  AlertTriangle,
  ChevronRight,
} from "lucide-react";
import type { Business, Draft, Direction } from "@/shared/contracts";
import { api, ApiError, aborted, message } from "@/shared/api";
import { money, localDateTime, localDay, validAmount } from "@/shared/format";
import { Card, Empty, ErrorBox, Loading, SuccessBox } from "./common";

function DraftReview({
  business,
  draft,
  onUpdate,
}: {
  business: Business;
  draft: Draft;
  onUpdate: (d: Draft) => void;
}) {
  const [answer, setAnswer] = useState(""),
    [edit, setEdit] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [confirming, setConfirming] = useState<"confirm" | "reject" | null>(null);
  const [direction, setDirection] = useState<Direction | "">(
      draft.fields.direction ?? "",
    ),
    [amount, setAmount] = useState(draft.fields.amount ?? ""),
    [day, setDay] = useState(draft.fields.date ?? ""),
    [description, setDescription] = useState(draft.fields.description ?? "");
  const base = `businesses/${business.id}/capture/drafts/${draft.id}`;
  const active =
    (draft.state === "pending" || draft.state === "clarification") &&
    new Date(draft.expires_at).getTime() > Date.now();
  async function action(kind: "answer" | "confirm" | "reject" | "edit") {
    if (busy || !active || (kind === "edit" && !direction)) return;
    setBusy(true);
    setError("");
    const body = {
      review_ref: draft.review_ref,
      ...(kind === "answer"
        ? { answer: answer.trim() }
        : kind === "edit"
          ? {
              fields: {
                direction,
                amount: amount.trim(),
                occurred_on: day,
                description: description.trim(),
                currency: "ZAR",
              },
            }
          : {}),
    };
    try {
      const updated = await api<Draft>(
        kind === "edit" ? base : base + "/" + kind,
        { method: kind === "edit" ? "PUT" : "POST", body },
      );
      onUpdate(updated);
      setEdit(false);
      setConfirming(null);
      setAnswer("");
    } catch (e) {
      setError(message(e));
      if (e instanceof ApiError && e.status === 409) {
        setConfirming(null);
        setEdit(false);
        try {
          const latest = await api<Draft>(base);
          if (latest.review_ref === draft.review_ref)
            setError("Review changed. Refresh before retrying.");
          else {
            onUpdate(latest);
          }
        } catch {}
      }
    } finally {
      setBusy(false);
    }
  }
  const field = draft.fields;
  return (
    <Card
      className="draft-card"
      title={
        draft.state === "clarification"
          ? "Clarification needed"
          : draft.state === "pending"
            ? "Review transaction"
            : draft.state === "confirmed"
              ? "Confirmed transaction"
              : draft.state === "rejected"
                ? "Rejected draft"
                : "Expired draft"
      }
      sub="WhatsApp capture"
      action={
        <span
          className={`badge ${draft.state === "confirmed" ? "good" : active ? "warn" : ""}`}
        >
          {active
            ? draft.state
            : draft.state === "pending" || draft.state === "clarification"
              ? "expired"
              : draft.state}
        </span>
      }
    >
      <div className="draft-detail">
        <span className="draft-icon">
          <MessageCircle size={23} />
        </span>
        <div>
          <h3>
            {field.description ??
              (active ? "Unspecified description" : "Draft closed")}
          </h3>
          <p>
            {field.direction ?? "Type unknown"} · {field.date ?? "Date unknown"}
          </p>
        </div>
        <strong className="money">{money(field.amount)}</strong>
      </div>
      {active && (
        <div className="expires">
          <Clock3 size={16} /> Expires {localDateTime(draft.expires_at)}
        </div>
      )}
      <ErrorBox error={error} />
      {active && draft.state === "clarification" && !edit && !confirming && (
        <form
          className="stack-form clarification"
          onSubmit={(e) => {
            e.preventDefault();
            action("answer");
          }}
        >
          <label>
            {draft.question ?? "Clarify the missing field."}
            <input
              required
              maxLength={240}
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
              placeholder="Your answer"
            />
          </label>
          <button
            className="btn primary small"
            disabled={busy || !answer.trim()}
          >
            Submit answer <ChevronRight size={16} />
          </button>
        </form>
      )}
      {active && edit && (
        <form
          className="stack-form adjust-form"
          onSubmit={(e) => {
            e.preventDefault();
            action("edit");
          }}
        >
          <label>
            Type
            <select
              value={direction}
              onChange={(e) => setDirection(e.target.value as Direction | "")}
              required
            >
              <option value="">Choose type</option>
              <option value="income">Income</option>
              <option value="expense">Expense</option>
            </select>
          </label>
          <label>
            Amount (ZAR)
            <input
              inputMode="decimal"
              value={amount}
              maxLength={20}
              onChange={(e) => setAmount(e.target.value)}
              required
            />
          </label>
          <label>
            Date
            <input
              type="date"
              max={localDay()}
              value={day}
              onChange={(e) => setDay(e.target.value)}
              required
            />
          </label>
          <label>
            Description
            <input
              maxLength={240}
              required
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          <div className="button-row">
            <button
              className="btn primary"
              disabled={
                busy ||
                !direction ||
                !validAmount(amount.trim()) ||
                !day ||
                !description.trim()
              }
            >
              Save revised draft
            </button>
            <button
              type="button"
              className="btn secondary"
              disabled={busy}
              onClick={() => setEdit(false)}
            >
              Cancel
            </button>
          </div>
        </form>
      )}
      {active && confirming && (
        <div className="notice-panel confirm-box">
          <AlertTriangle size={21} />
          <div>
            <b>
              {confirming === "confirm"
                ? "Post this exact reviewed transaction?"
                : "Reject this unposted draft?"}
            </b>
            <p>
              {confirming === "confirm"
                ? "Only this explicit confirmation creates the ledger entry."
                : "The draft will not be posted."}
            </p>
            <div className="button-row">
              <button
                className={`btn ${confirming === "confirm" ? "primary" : "danger"} small`}
                disabled={busy}
                onClick={() => action(confirming)}
              >
                {busy
                  ? "Working…"
                  : confirming === "confirm"
                    ? "Confirm transaction"
                    : "Reject draft"}
              </button>
              <button
                className="btn secondary small"
                disabled={busy}
                onClick={() => setConfirming(null)}
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}
      {active && !edit && !confirming && (
        <div className="button-row draft-actions">
          {draft.state === "pending" && (
            <button
              className="btn primary"
              onClick={() => setConfirming("confirm")}
              disabled={busy}
            >
              <Check size={17} /> Confirm record
            </button>
          )}
          <button
            className="btn secondary"
            onClick={() => setEdit(true)}
            disabled={busy}
          >
            <Pencil size={16} /> Edit draft
          </button>
          <button
            className="btn danger-outline"
            onClick={() => setConfirming("reject")}
            disabled={busy}
          >
            <X size={17} /> Reject
          </button>
        </div>
      )}
      {!active && (
        <small className="muted">
          {draft.state === "confirmed"
            ? "Posted to the confirmed ledger."
            : draft.state === "rejected"
              ? "Not posted."
              : "Not available for confirmation."}
        </small>
      )}
    </Card>
  );
}

export default function DraftsPage({ business }: { business: Business }) {
  const [drafts, setDrafts] = useState<Draft[]>([]),
    [loading, setLoading] = useState(true),
    [error, setError] = useState(""),
    [refresh, setRefresh] = useState(0),
    [showClosed, setShowClosed] = useState(false),
    [success, setSuccess] = useState("");
  useEffect(() => {
    let disposed = false;
    const controller = new AbortController();
    setLoading(true);
    setDrafts([]);
    setError("");
    api<Draft[]>(`businesses/${business.id}/capture/drafts`, {
      signal: controller.signal,
    })
      .then((result) => {
        if (!disposed) setDrafts(result);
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
  }, [business.id, refresh]);
  const pending = drafts.filter(
    (d) =>
      ["pending", "clarification"].includes(d.state) &&
      new Date(d.expires_at).getTime() > Date.now(),
  );
  const items = showClosed ? drafts : pending;
  function updated(draft: Draft) {
    setDrafts((prev) => prev.map((d) => (d.id === draft.id ? draft : d)));
    setSuccess(
      draft.state === "confirmed"
        ? "Transaction confirmed in the ledger."
        : draft.state === "rejected"
          ? "Draft rejected."
          : "Current review updated.",
    );
  }
  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">
            <span className="status-dot" /> TRANSACTION CAPTURE
          </span>
          <h1>Pending reviews</h1>
          <p>
            Review what AMKA extracted before it enters your financial ledger.
          </p>
        </div>
        <button
          className="btn secondary"
          onClick={() => setRefresh((v) => v + 1)}
          disabled={loading}
        >
          <RefreshCw size={17} /> Refresh
        </button>
      </div>
      <div className="review-banner">
        <ClipboardCheck size={29} />
        <div>
          <strong>{pending.length} waiting for review</strong>
          <span>
            Drafts never count toward income, expenses or financial reports
            until confirmed.
          </span>
        </div>
      </div>
      <div className="filter-row">
        <label className="check-line">
          <input
            type="checkbox"
            checked={showClosed}
            onChange={(e) => setShowClosed(e.target.checked)}
          />{" "}
          Include completed and expired drafts
        </label>
      </div>
      <ErrorBox error={error} />
      <SuccessBox message={success} />
      {loading ? (
        <Loading label="Loading reviews…" />
      ) : (
        !error &&
        (items.length ? (
          <div className="draft-grid">
            {items.map((d) => (
              <DraftReview
                key={d.id + ":" + d.review_ref + ":" + d.state}
                business={business}
                draft={d}
                onUpdate={updated}
              />
            ))}
          </div>
        ) : (
          <Card>
            <Empty
              title="You're all caught up"
              description="Matching WhatsApp drafts will appear here after capture. You can also record a transaction directly in the ledger."
            />
          </Card>
        ))
      )}
    </>
  );
}
