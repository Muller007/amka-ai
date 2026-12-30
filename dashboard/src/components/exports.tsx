"use client";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Download, RefreshCw, ShieldCheck } from "lucide-react";
import type { Business } from "@/shared/contracts";
import { api, ApiError, message } from "@/shared/api";
import { formatDay, localDateTime, localDay, shiftDay } from "@/shared/format";
import { Card, Empty, ErrorBox, Loading, SuccessBox } from "./common";

type Job = {
  id: string;
  start: string;
  end: string;
  state: "pending" | "ready" | "failed" | "cancelled" | "expired";
  created_at: string;
  expires_at: string;
  generated_at: string | null;
  failure_code: string | null;
};

export default function ExportsPage({ business }: { business: Business }) {
  const today = localDay();
  const base = `businesses/${business.id}/exports`;
  const [start, setStart] = useState(today.slice(0, 8) + "01");
  const [through, setThrough] = useState(today);
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [available, setAvailable] = useState(false);
  const [busy, setBusy] = useState(false);
  const [revision, refresh] = useState(0);
  const key = useRef<{ fingerprint: string; key: string } | null>(null);
  const operation = useRef<AbortController | null>(null);

  useEffect(() => () => operation.current?.abort(), []);
  useEffect(() => {
    const controller = new AbortController();
    let next: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const rows = await api<Job[]>(base, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setJobs(rows);
        setAvailable(true);
        // Poll pending jobs and ready jobs so expiry is reflected without a stale download.
        if (rows.some((j) => j.state === "pending" || j.state === "ready"))
          next = setTimeout(load, 10000);
      } catch (e) {
        if (controller.signal.aborted) return;
        setJobs(null);
        setAvailable(false);
        setError(message(e));
      }
    }
    void load();
    return () => {
      controller.abort();
      clearTimeout(next);
    };
  }, [base, revision]);

  function run(fn: (signal: AbortSignal) => Promise<void>) {
    if (busy || !available) return;
    const controller = new AbortController();
    operation.current = controller;
    setBusy(true);
    setError("");
    setNotice("");
    void fn(controller.signal)
      .catch((e) => {
        if (!controller.signal.aborted) setError(message(e));
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setBusy(false);
          refresh((n) => n + 1);
        }
      });
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    run(async (signal) => {
      let end: string;
      try {
        end = shiftDay(through, 1);
        if (
          start < "1900-01-01" ||
          start > through ||
          through > today ||
          shiftDay(start, 366) < end
        )
          throw new Error();
      } catch {
        throw new ApiError(
          422,
          "invalid_request",
          "Choose 1–366 days, ending today or earlier.",
        );
      }
      const fingerprint = start + ":" + end;
      if (key.current?.fingerprint !== fingerprint)
        key.current = { fingerprint, key: crypto.randomUUID() };
      await api<Job>(base, {
        method: "POST",
        body: { start, end },
        key: key.current.key,
        signal,
      });
      if (signal.aborted) return;
      key.current = null;
      setNotice(
        "Request saved. Refresh to check whether your report is ready.",
      );
    });
  }

  function download(job: Job) {
    run(async (signal) => {
      const response = await fetch(`/api/amka/${base}/${job.id}/download`, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        signal,
        headers: { Accept: "text/csv, application/json" },
      });
      if (response.status === 401) {
        window.location.replace("/?notice=session-expired");
        return;
      }
      if (!response.ok) {
        const result = await response.json().catch(() => null);
        throw new ApiError(
          response.status,
          "download_failed",
          result?.error?.message ??
            "Report unavailable. Refresh the list and try again.",
        );
      }
      if (
        response.headers.get("content-type")?.split(";")[0].trim() !==
        "text/csv"
      )
        throw new ApiError(502, "download_failed", "Invalid report response.");
      const blob = await response.blob();
      if (signal.aborted) return;
      if (!blob.size || blob.size > 512 * 1024)
        throw new ApiError(
          502,
          "download_failed",
          "Report exceeds the allowed size.",
        );
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `amka-report-${job.id}.csv`;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setNotice(
        "Download started. Keep your exported file in a private location.",
      );
    });
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Financial exports</h1>
          <p>Download confirmed business records and their summary as CSV.</p>
        </div>
      </div>
      <Card
        title="Request a private report"
        sub="Dates follow Africa/Johannesburg. Only the requesting owner can download the file."
      >
        <form className="stack-form" onSubmit={submit}>
          <div className="form-grid">
            <label>
              From
              <input
                type="date"
                required
                min="1900-01-01"
                max={today}
                value={start}
                onChange={(e) => setStart(e.target.value)}
              />
            </label>
            <label>
              Through
              <input
                type="date"
                required
                min={start}
                max={today}
                value={through}
                onChange={(e) => setThrough(e.target.value)}
              />
            </label>
          </div>
          <p>
            Choose up to 366 days. Reports include at most 2,000 records and 512
            KiB; use a shorter period for larger datasets.
          </p>
          <button
            className="btn primary"
            disabled={busy || !available || !start || !through}
          >
            <Download size={18} /> Request CSV
          </button>
        </form>
        <div className="secure-note">
          <ShieldCheck size={18} />
          <span>
            Files expire one hour after request. A downloaded copy cannot be
            revoked. Import financial amounts as text for full decimal
            precision.
          </span>
        </div>
      </Card>
      <Card
        title="Your recent requests"
        action={
          <button
            className="btn secondary small"
            onClick={() => {
              setError("");
              refresh((n) => n + 1);
            }}
            disabled={busy}
          >
            <RefreshCw size={16} /> Refresh
          </button>
        }
      >
        <ErrorBox error={error} />
        <SuccessBox message={notice} />
        {!jobs && !error && <Loading label="Checking export availability…" />}
        {jobs?.length === 0 && (
          <Empty
            title="No export requests"
            description="Choose a period to request your first report."
          />
        )}
        {!!jobs?.length && (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Period</th>
                  <th>State</th>
                  <th>Expires</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((job) => (
                  <tr key={job.id}>
                    <td>
                      {formatDay(job.start, true)} –{" "}
                      {formatDay(shiftDay(job.end, -1), true)}
                      <p className="muted">
                        Requested {localDateTime(job.created_at)}
                      </p>
                      {job.generated_at && (
                        <p className="muted">
                          Generated {localDateTime(job.generated_at)}
                        </p>
                      )}
                    </td>
                    <td>
                      <span
                        className={`badge ${job.state === "ready" ? "good" : job.state === "failed" ? "danger" : "warn"}`}
                      >
                        {job.state}
                      </span>
                      {job.failure_code === "too_large" && (
                        <p>Shorten the date range.</p>
                      )}
                      {job.failure_code === "scope_changed" && (
                        <p>Access changed. Request a new report.</p>
                      )}
                    </td>
                    <td>{localDateTime(job.expires_at)}</td>
                    <td>
                      {job.state === "ready" && (
                        <button
                          type="button"
                          className="btn primary small"
                          disabled={busy || !available}
                          onClick={() => download(job)}
                        >
                          Download CSV
                        </button>
                      )}{" "}
                      {(job.state === "pending" || job.state === "ready") && (
                        <button
                          className="btn secondary small"
                          type="button"
                          disabled={busy || !available}
                          onClick={() =>
                            run(async (signal) => {
                              await api(`${base}/${job.id}/cancel`, {
                                method: "POST",
                                signal,
                              });
                              if (!signal.aborted)
                                setNotice(
                                  "Request cancelled. The server copy is unavailable.",
                                );
                            })
                          }
                        >
                          Cancel
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}
