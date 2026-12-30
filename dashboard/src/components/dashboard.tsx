"use client";

import { useEffect, useState, useRef, type FormEvent } from "react";
import {
  LayoutDashboard,
  List,
  ClipboardCheck,
  FileDown,
  Settings,
  Plus,
  Building2,
  ChevronDown,
  ShieldCheck,
  Menu,
  X,
  ArrowRight,
  Users,
  RefreshCw,
  Check,
} from "lucide-react";
import type { Business, User, Notice } from "@/shared/contracts";
import { api, ApiError, message, aborted } from "@/shared/api";
import { safeHttps } from "@/shared/format";
import {
  AuthAction,
  Brand,
  Card,
  Empty,
  ErrorBox,
  Loading,
  SuccessBox,
} from "./common";
import OverviewPage from "./overview";
import TransactionsPage from "./transactions";
import DraftsPage from "./drafts";
import ExportsPage from "./exports";
import SettingsPage, { RevocationSettings } from "./settings";

type Nav = "overview" | "transactions" | "reviews" | "exports" | "settings";
const NAV = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "transactions", label: "Transactions", icon: List },
  { id: "reviews", label: "Pending reviews", icon: ClipboardCheck },
  { id: "exports", label: "Financial exports", icon: FileDown },
  { id: "settings", label: "Settings", icon: Settings },
] as const;

function BusinessForm({
  onSaved,
  existing,
}: {
  onSaved: (b: Business) => void;
  existing?: Business;
}) {
  const [name, setName] = useState(existing?.display_name ?? ""),
    [type, setType] = useState(existing?.business_type ?? ""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const key = useRef<{ fingerprint: string; key: string } | null>(null);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    const body = { display_name: name.trim(), business_type: type.trim() };
    const fingerprint = JSON.stringify(body);
    if (key.current?.fingerprint !== fingerprint)
      key.current = { fingerprint, key: crypto.randomUUID() };
    try {
      const result = await api<Business>(
        existing ? `businesses/${existing.id}` : "businesses",
        {
          method: existing ? "PUT" : "POST",
          body,
          key: existing ? undefined : key.current.key,
        },
      );
      onSaved(result);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="stack-form" onSubmit={submit}>
      <label>
        Business name
        <input
          required
          maxLength={120}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="e.g. My local shop"
        />
      </label>
      <label>
        Business type
        <input
          required
          maxLength={80}
          value={type}
          onChange={(e) => setType(e.target.value)}
          placeholder="e.g. Retail, services, farming"
        />
      </label>
      <ErrorBox error={error} />
      <button
        className="btn primary"
        disabled={busy || !name.trim() || !type.trim()}
      >
        {busy ? "Saving…" : existing ? "Save business" : "Create business"}
      </button>
    </form>
  );
}

function JoinForm({ onSaved }: { onSaved: (b: Business) => void }) {
  const [token, setToken] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await api<Business>("invitations/redeem", {
        method: "POST",
        body: { token: token.trim() },
      });
      setToken("");
      onSaved(result);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="stack-form" onSubmit={submit}>
      <label>
        Private invitation code
        <input
          value={token}
          onChange={(e) => setToken(e.target.value)}
          type="password"
          autoComplete="off"
          required
          pattern="[A-Za-z0-9_-]{43}"
          maxLength={43}
          placeholder="Paste your invitation"
        />
      </label>
      <ErrorBox error={error} />
      <button className="btn secondary" disabled={busy || token.length !== 43}>
        {busy ? "Joining…" : "Join business"}
      </button>
    </form>
  );
}

function Onboard({
  notice,
  mode,
  onDone,
}: {
  notice: Notice;
  mode: "enrollment_required" | "notice_required";
  onDone: () => void;
}) {
  const [ack, setAck] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const isNew = mode === "enrollment_required",
    enabled = !isNew || notice.enrollment_enabled;
  const url = safeHttps(notice.notice_url);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!ack || !enabled || !url || busy) return;
    setBusy(true);
    setError("");
    try {
      await api(isNew ? "onboarding" : "me/consents", {
        method: "POST",
        body: {
          notice_version: notice.notice_version,
          acknowledged: true,
          ...(isNew ? { preferred_locale: "en-ZA" } : {}),
        },
      });
      onDone();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="setup-page">
      <header>
        <Brand />
        <AuthAction kind="logout" />
      </header>
      <div className="setup-center">
        <div className="setup-icon">
          <ShieldCheck size={34} />
        </div>
        <h1>{isNew ? "Welcome to AMKA" : "Review the updated notice"}</h1>
        <p>
          Before using AMKA, review the current privacy notice. Optional
          WhatsApp and AI consent are managed separately.
        </p>
        <Card title="Service notice" sub={`Version ${notice.notice_version}`}>
          <form className="stack-form" onSubmit={submit}>
            {url ? (
              <a
                className="text-link"
                href={url}
                target="_blank"
                rel="noopener noreferrer"
              >
                Read the current notice <ArrowRight size={16} />
              </a>
            ) : (
              <ErrorBox error="The notice link is unavailable." />
            )}
            <label className="check-line">
              <input
                type="checkbox"
                checked={ack}
                onChange={(e) => setAck(e.target.checked)}
              />
              <span>
                I have read and acknowledge the current service notice.
              </span>
            </label>
            {!enabled && (
              <div className="alert">
                Enrollment is not open yet. Please contact the AMKA team.
              </div>
            )}
            <ErrorBox error={error} />
            <button
              className="btn primary"
              disabled={!ack || !enabled || busy || !url}
            >
              {busy ? "Saving…" : "Acknowledge and continue"}
              <ArrowRight size={18} />
            </button>
          </form>
        </Card>
        {!isNew && <RevocationSettings />}
      </div>
    </main>
  );
}

export default function Dashboard({ expiresAt }: { expiresAt: number }) {
  const [user, setUser] = useState<User | null>(null),
    [notice, setNotice] = useState<Notice | null>(null),
    [mode, setMode] = useState<
      "enrollment_required" | "notice_required" | null
    >(null);
  const [businesses, setBusinesses] = useState<Business[]>([]),
    [activeId, setActiveId] = useState(""),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(true),
    [refresh, setRefresh] = useState(0),
    [page, setPage] = useState<Nav>("overview"),
    [mobile, setMobile] = useState(false),
    [setup, setSetup] = useState(false),
    [newRecord, setNewRecord] = useState(false);
  useEffect(() => {
    let stopped = false;
    const interval = setInterval(() => {
      if (Date.now() >= expiresAt * 1000)
        window.location.replace("/?notice=session-expired");
    }, 1000);
    const onPageShow = (e: PageTransitionEvent) => {
      if (e.persisted) window.location.reload();
    };
    window.addEventListener("pageshow", onPageShow);
    const controller = new AbortController();
    setLoading(true);
    setError("");
    setMode(null);
    setUser(null);
    setBusinesses([]);
    (async () => {
      try {
        const n = await api<Notice>("privacy/notice", {
          signal: controller.signal,
        });
        if (stopped) return;
        setNotice(n);
        try {
          const u = await api<User>("me", { signal: controller.signal });
          if (stopped) return;
          setUser(u);
        } catch (e) {
          if (
            e instanceof ApiError &&
            ["enrollment_required", "notice_required"].includes(e.code)
          ) {
            if (!stopped)
              setMode(e.code as "enrollment_required" | "notice_required");
            return;
          }
          throw e;
        }
        const list = await api<Business[]>("businesses", {
          signal: controller.signal,
        });
        if (stopped) return;
        setBusinesses(list);
        setActiveId((prev) =>
          list.some((b) => b.id === prev) ? prev : (list[0]?.id ?? ""),
        );
        setSetup(list.length === 0);
      } catch (e) {
        if (!stopped && !aborted(e)) setError(message(e));
      } finally {
        if (!stopped) setLoading(false);
      }
    })();
    return () => {
      stopped = true;
      controller.abort();
      clearInterval(interval);
      window.removeEventListener("pageshow", onPageShow);
    };
  }, [refresh, expiresAt]);
  const selected = businesses.find((b) => b.id === activeId);
  function saved(b: Business) {
    setBusinesses((prev) => [...prev.filter((item) => item.id !== b.id), b]);
    setActiveId(b.id);
    setSetup(false);
    setPage("overview");
  }
  function go(next: Nav) {
    setPage(next);
    setNewRecord(false);
    setMobile(false);
  }
  const statusPage = (child: React.ReactNode) => (
    <main className="setup-page">
      <header>
        <Brand />
        <AuthAction kind="logout" />
      </header>
      <div className="setup-center">{child}</div>
    </main>
  );
  if (loading)
    return statusPage(<Loading label="Connecting to your verified account…" />);
  if (error)
    return statusPage(
      <>
        <ErrorBox error={error} />
        <button
          className="btn primary"
          onClick={() => setRefresh((v) => v + 1)}
        >
          <RefreshCw size={16} /> Retry
        </button>
      </>,
    );
  if (mode && notice)
    return (
      <Onboard
        notice={notice}
        mode={mode}
        onDone={() => setRefresh((v) => v + 1)}
      />
    );
  if (!user || !notice)
    return statusPage(
      <ErrorBox error="No verified AMKA account is available." />,
    );
  if (setup || !selected)
    return statusPage(
      <>
        <div className="setup-icon">
          <Building2 size={34} />
        </div>
        <h1>Set up your business</h1>
        <p>Create a business in AMKA or join one using a private invitation.</p>
        <Card title="Create a business">
          <BusinessForm onSaved={saved} />
        </Card>
        <Card title="Join an existing business">
          <JoinForm onSaved={saved} />
        </Card>
        <RevocationSettings />
        {selected && (
          <button className="btn secondary" onClick={() => setSetup(false)}>
            Back to dashboard
          </button>
        )}
      </>,
    );
  const canWrite = selected.role !== "viewer";
  return (
    <div className="shell">
      {mobile && (
        <button
          className="mobile-overlay"
          aria-label="Close navigation"
          onClick={() => setMobile(false)}
        />
      )}
      <aside className={`sidebar ${mobile ? "sidebar-open" : ""}`}>
        <Brand light />
        <div className="sidebar-context">
          <span className="business-avatar">
            <Building2 size={20} />
          </span>
          <div>
            <strong>{selected.display_name}</strong>
            <small>{selected.business_type}</small>
          </div>
        </div>
        <div className="nav-section">WORKSPACE</div>
        <nav aria-label="Main navigation">
          {NAV.filter(
            (n) =>
              (n.id !== "reviews" || canWrite) &&
              (n.id !== "exports" || selected.role === "owner"),
          ).map((n) => (
            <button
              key={n.id}
              className={`nav-item ${page === n.id ? "active" : ""}`}
              aria-current={page === n.id ? "page" : undefined}
              onClick={() => go(n.id)}
            >
              <n.icon size={20} />
              {n.label}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-note">
            <ShieldCheck size={21} />
            <div>
              <b>Verified workspace</b>
              <span>
                {selected.role === "viewer"
                  ? "Read-only access"
                  : `${selected.role[0].toUpperCase() + selected.role.slice(1)} access`}
              </span>
            </div>
          </div>
          <AuthAction kind="logout" />
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <div className="topbar-title">
            <button
              className="icon-btn mobile-menu"
              aria-label="Open navigation"
              aria-expanded={mobile}
              onClick={() => setMobile((v) => !v)}
            >
              {mobile ? <X size={24} /> : <Menu size={24} />}
            </button>
            <span className="section-crumb">
              {NAV.find((n) => n.id === page)?.label}
            </span>
          </div>
          <div className="topbar-actions">
            <label className="business-select">
              <Building2 size={17} />
              <span className="sr-only">Select business</span>
              <select
                aria-label="Select business"
                value={activeId}
                onChange={(e) => {
                  setActiveId(e.target.value);
                  setPage("overview");
                  setNewRecord(false);
                }}
              >
                {businesses.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.display_name}
                  </option>
                ))}
              </select>
              <ChevronDown size={16} />
            </label>
            <button
              className="icon-btn add-business"
              title="Add or join business"
              aria-label="Add or join business"
              onClick={() => setSetup(true)}
            >
              <Plus size={20} />
            </button>
            {canWrite && (
              <button
                className="btn primary top-add"
                aria-label="Record transaction"
                onClick={() => {
                  setPage("transactions");
                  setNewRecord(true);
                }}
              >
                <Plus size={18} />
                <span>Record transaction</span>
              </button>
            )}
          </div>
        </header>
        <main className="main-content" key={selected.id}>
          {page === "overview" && (
            <OverviewPage
              business={selected}
              onTransactions={() => go("transactions")}
              onRecord={() => {
                setPage("transactions");
                setNewRecord(true);
              }}
            />
          )}
          {page === "transactions" && (
            <TransactionsPage
              business={selected}
              openRecord={newRecord}
              onRecordClosed={() => setNewRecord(false)}
            />
          )}
          {page === "reviews" && canWrite && <DraftsPage business={selected} />}
          {page === "exports" && selected.role === "owner" && (
            <ExportsPage business={selected} />
          )}
          {page === "settings" && (
            <SettingsPage
              user={user}
              business={selected}
              businesses={businesses}
              notice={notice}
              onBusinessSaved={(b) => {
                setBusinesses((prev) =>
                  prev.map((x) => (x.id === b.id ? b : x)),
                );
              }}
              onNoticeChanged={() => setRefresh((v) => v + 1)}
            />
          )}
        </main>
        <footer className="workspace-footer">
          AMKA · Asili Tech <span>ZAR · Africa/Johannesburg</span>
        </footer>
      </div>
    </div>
  );
}
export { BusinessForm, JoinForm };
