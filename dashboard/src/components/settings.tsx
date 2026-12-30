"use client";
import { useEffect, useState, useRef, type FormEvent } from "react";
import {
  ShieldCheck,
  MessageCircle,
  Sparkles,
  UserRound,
  Building2,
  Users,
  Link2,
  Unlink,
  ExternalLink,
  RefreshCw,
  Info,
  CheckCircle2,
  Clock3,
  AlertTriangle,
} from "lucide-react";
import type {
  Business,
  Channel,
  Challenge,
  ChallengeStatus,
  Consent,
  Notice,
  User,
  Member,
} from "@/shared/contracts";
import { api, aborted, message } from "@/shared/api";
import { safeHttps, safeWhatsApp, localDateTime } from "@/shared/format";
import {
  Card,
  CopyButton,
  ErrorBox,
  Loading,
  SuccessBox,
  Empty,
} from "./common";

function ConsentAction({
  purpose,
  item,
  enabled,
  notice,
  onChanged,
}: {
  purpose: "whatsapp" | "ai";
  item?: Consent;
  enabled: boolean;
  notice: Notice;
  onChanged: () => void;
}) {
  const [agreed, setAgreed] = useState(false),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [withdraw, setWithdraw] = useState(false);
  const label =
    purpose === "whatsapp"
      ? "WhatsApp contact and replies"
      : "Optional AI transaction extraction";
  const text =
    purpose === "whatsapp"
      ? "Allow AMKA to process your linked WhatsApp messages and deliver reactive replies."
      : "Allow AMKA to use a configured external AI provider to interpret eligible transaction messages. AI cannot confirm or post transactions.";
  async function action() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      if (item) {
        await api(`me/consents/${item.id}/withdraw`, { method: "POST" });
      } else {
        if (!agreed || !enabled) return;
        await api(`me/consents/${purpose}`, {
          method: "POST",
          body: { notice_version: notice.notice_version, consented: true },
        });
      }
      setAgreed(false);
      setWithdraw(false);
      onChanged();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="setting-item">
      <span className="setting-icon">
        {purpose === "whatsapp" ? (
          <MessageCircle size={23} />
        ) : (
          <Sparkles size={23} />
        )}
      </span>
      <div className="setting-content">
        <div className="setting-title">
          <h3>{label}</h3>
          <span className={`badge ${item ? "good" : ""}`}>
            {item ? "Opted in" : "Not opted in"}
          </span>
        </div>
        <p>{text}</p>
        {item ? (
          <>
            {withdraw ? (
              <div className="notice-panel">
                <AlertTriangle size={18} />
                <div>
                  <b>Withdraw this optional consent?</b>
                  <p>
                    Future authorized processing stops. This does not remove
                    previously confirmed records or recall in-flight provider
                    requests.
                  </p>
                  <div className="button-row">
                    <button
                      className="btn danger small"
                      onClick={action}
                      disabled={busy}
                    >
                      {busy ? "Withdrawing…" : "Confirm withdrawal"}
                    </button>
                    <button
                      className="btn secondary small"
                      onClick={() => setWithdraw(false)}
                      disabled={busy}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              </div>
            ) : (
              <button
                className="btn secondary small"
                onClick={() => setWithdraw(true)}
              >
                Withdraw consent
              </button>
            )}
          </>
        ) : enabled ? (
          <>
            <label className="check-line">
              <input
                type="checkbox"
                checked={agreed}
                onChange={(e) => setAgreed(e.target.checked)}
              />{" "}
              I choose to allow this optional processing under the reviewed
              notice.
            </label>
            <button
              className="btn secondary small"
              onClick={action}
              disabled={!agreed || busy}
            >
              {busy ? "Saving…" : "Grant optional consent"}
            </button>
          </>
        ) : (
          <small className="muted">
            Not available in the current deployment.
          </small>
        )}
        <ErrorBox error={error} />
      </div>
    </div>
  );
}
function WhatsAppSettings({
  business,
  businesses,
  notice,
  consent,
}: {
  business: Business;
  businesses: Business[];
  notice: Notice;
  consent: boolean;
}) {
  const [channels, setChannels] = useState<Channel[]>([]),
    [loading, setLoading] = useState(true),
    [error, setError] = useState(""),
    [success, setSuccess] = useState(""),
    [phone, setPhone] = useState(""),
    [challenge, setChallenge] = useState<Challenge | null>(null),
    [status, setStatus] = useState<ChallengeStatus | null>(null),
    [busy, setBusy] = useState(false),
    [refresh, setRefresh] = useState(0),
    [changing, setChanging] = useState<Channel | null>(null),
    [context, setContext] = useState(""),
    [unlink, setUnlink] = useState<string | null>(null);
  useEffect(() => {
    let disposed = false;
    const controller = new AbortController();
    setLoading(true);
    setChannels([]);
    setChallenge(null);
    setStatus(null);
    setPhone("");
    setChanging(null);
    setUnlink(null);
    setError("");
    api<Channel[]>("me/whatsapp/channels", { signal: controller.signal })
      .then((result) => {
        if (!disposed) setChannels(result);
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
  }, [refresh, business.id, consent]);
  async function begin(e: FormEvent) {
    e.preventDefault();
    if (busy || !consent || !/^\+[1-9][0-9]{6,14}$/.test(phone.trim())) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const c = await api<Challenge>("me/whatsapp/challenges", {
        method: "POST",
        body: { phone: phone.trim(), business_id: business.id },
      });
      setPhone("");
      setChallenge(c);
      setStatus(null);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  async function poll() {
    if (!challenge || busy) return;
    setBusy(true);
    setError("");
    try {
      const s = await api<ChallengeStatus>(
        "me/whatsapp/challenges/" + challenge.challenge_id,
      );
      setStatus(s);
      if (s.state === "verified") {
        setChallenge(null);
        setSuccess("WhatsApp number verified. Your link is ready.");
        setRefresh((v) => v + 1);
      } else if (s.state === "expired" || s.state === "cancelled") {
        setChallenge(null);
        setError(
          "This link challenge is no longer active. Request a fresh challenge.",
        );
      }
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  async function change() {
    if (!changing || !context || busy) return;
    setBusy(true);
    setError("");
    try {
      await api(`me/whatsapp/channels/${changing.id}/business`, {
        method: "PUT",
        body: { business_id: context },
      });
      setChanging(null);
      setSuccess(
        "WhatsApp business updated. Older queued work is invalidated.",
      );
      setRefresh((v) => v + 1);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  async function disconnect(id: string) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await api(`me/whatsapp/channels/${id}/unlink`, { method: "POST" });
      setUnlink(null);
      setSuccess("WhatsApp link revoked.");
      setRefresh((v) => v + 1);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  const enabled = consent && notice.whatsapp_opt_in_enabled;
  const receiver = challenge && safeWhatsApp(challenge.receiver);
  return (
    <Card
      title="WhatsApp account"
      sub="Link a number by proving possession through the approved WhatsApp sender."
      action={
        <button
          className="btn secondary small"
          onClick={() => setRefresh((v) => v + 1)}
          disabled={busy || loading}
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
        <div className="channel-list">
          {channels.map((c) => (
            <div className="channel" key={c.id}>
              <span className="setting-icon wa">
                <MessageCircle size={22} />
              </span>
              <div>
                <strong>{c.active ? "Verified link" : "Inactive link"}</strong>
                <small>
                  {businesses.find((b) => b.id === c.business_id)
                    ?.display_name ?? "No authorized context"}
                  {c.verified_at
                    ? ` · Verified ${localDateTime(c.verified_at, true)}`
                    : ""}
                </small>
              </div>
              <span className={`badge ${c.active ? "good" : ""}`}>
                {c.active ? "Active" : "Inactive"}
              </span>
              <div className="button-row">
                {c.active && (
                  <button
                    className="btn secondary small"
                    onClick={() => {
                      setChanging(c);
                      setContext(c.business_id ?? business.id);
                    }}
                  >
                    Change business
                  </button>
                )}
                {!c.revoked_at && (
                  <button
                    className="btn danger-outline small"
                    onClick={() => setUnlink(c.id)}
                  >
                    <Unlink size={15} /> Unlink
                  </button>
                )}
              </div>
              {unlink === c.id && (
                <div className="notice-panel channel-panel">
                  <AlertTriangle size={18} />
                  <div>
                    <b>Revoke this WhatsApp link?</b>
                    <p>
                      Queued work tied to this link will no longer be
                      authorized.
                    </p>
                    <div className="button-row">
                      <button
                        className="btn danger small"
                        disabled={busy}
                        onClick={() => disconnect(c.id)}
                      >
                        Confirm unlink
                      </button>
                      <button
                        className="btn secondary small"
                        onClick={() => setUnlink(null)}
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                </div>
              )}
              {changing?.id === c.id && (
                <div className="channel-panel stack-form">
                  <label>
                    New linked business
                    <select
                      value={context}
                      onChange={(e) => setContext(e.target.value)}
                    >
                      {businesses.map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.display_name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="button-row">
                    <button
                      className="btn primary small"
                      disabled={busy || context === c.business_id}
                      onClick={change}
                    >
                      Confirm business
                    </button>
                    <button
                      className="btn secondary small"
                      onClick={() => setChanging(null)}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      {!enabled ? (
        <div className="notice-panel">
          <Info size={19} />
          <span>
            Current WhatsApp opt-in and an enabled messaging provider are
            required before linking. Unlinking remains available.
          </span>
        </div>
      ) : challenge ? (
        <div className="challenge-panel">
          <h3>Verify your number</h3>
          <p>
            Send this exact one-time command to the approved sender from the
            number you want to link.
          </p>
          <div className="secret-line">
            <code>{challenge.command}</code>
            <CopyButton value={challenge.command} label="Copy command" />
          </div>
          <p>
            <Clock3 size={15} /> Expires {localDateTime(challenge.expires_at)}.
            Never share this code publicly.
          </p>
          <div className="button-row">
            {receiver && (
              <a
                className="btn primary"
                href={receiver}
                target="_blank"
                rel="noopener noreferrer"
              >
                <MessageCircle size={17} /> Open WhatsApp{" "}
                <ExternalLink size={15} />
              </a>
            )}
            <button className="btn secondary" disabled={busy} onClick={poll}>
              <RefreshCw size={17} /> Check verification
            </button>
            <button
              className="btn secondary"
              onClick={() => {
                setChallenge(null);
                setStatus(null);
              }}
            >
              Close challenge
            </button>
          </div>
          {status?.state === "pending" && (
            <small className="muted">
              Not verified yet. Send the command, then check again.
            </small>
          )}
        </div>
      ) : (
        <form className="stack-form link-form" onSubmit={begin}>
          <h3>Link or re-verify a number</h3>
          <label>
            WhatsApp phone number (international format)
            <input
              type="tel"
              autoComplete="off"
              maxLength={16}
              required
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              placeholder="+27…"
            />
          </label>
          <p className="muted">
            Selected business: <b>{business.display_name}</b>
          </p>
          <button
            className="btn primary"
            disabled={busy || !/^\+[1-9][0-9]{6,14}$/.test(phone.trim())}
          >
            <Link2 size={17} />
            {busy ? "Requesting…" : "Generate verification command"}
          </button>
        </form>
      )}
    </Card>
  );
}
function BusinessSettings({
  business,
  onSaved,
}: {
  business: Business;
  onSaved: (b: Business) => void;
}) {
  const [name, setName] = useState(business.display_name),
    [type, setType] = useState(business.business_type),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [success, setSuccess] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const updated = await api<Business>(`businesses/${business.id}`, {
        method: "PUT",
        body: { display_name: name.trim(), business_type: type.trim() },
      });
      onSaved(updated);
      setSuccess("Business profile updated.");
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card title="Business profile" sub="Your selected AMKA workspace">
      <form className="stack-form" onSubmit={submit}>
        <label>
          Business name
          <input
            required
            maxLength={120}
            value={name}
            disabled={business.role !== "owner"}
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <label>
          Business type
          <input
            required
            maxLength={80}
            value={type}
            disabled={business.role !== "owner"}
            onChange={(e) => setType(e.target.value)}
          />
        </label>
        <div className="form-grid">
          <label>
            Currency
            <input readOnly value="ZAR" />
          </label>
          <label>
            Timezone
            <input readOnly value={business.timezone} />
          </label>
        </div>
        <ErrorBox error={error} />
        <SuccessBox message={success} />
        {business.role === "owner" && (
          <button
            className="btn primary"
            disabled={busy || !name.trim() || !type.trim()}
          >
            {busy ? "Saving…" : "Save profile"}
          </button>
        )}
      </form>
    </Card>
  );
}
function TeamSettings({ business, user }: { business: Business; user: User }) {
  const [members, setMembers] = useState<Member[]>([]),
    [loading, setLoading] = useState(true),
    [refresh, setRefresh] = useState(0),
    [recipient, setRecipient] = useState(""),
    [role, setRole] = useState<"viewer" | "editor">("viewer"),
    [invite, setInvite] = useState<{
      token: string;
      id?: string;
      invite_id?: string;
      expires_at: string;
    } | null>(null),
    [error, setError] = useState(""),
    [success, setSuccess] = useState(""),
    [busy, setBusy] = useState(false),
    [changing, setChanging] = useState<{
      id: string;
      role: "viewer" | "editor";
    } | null>(null),
    [disabling, setDisabling] = useState<string | null>(null);
  const base = `businesses/${business.id}`;
  useEffect(() => {
    const controller = new AbortController();
    let disposed = false;
    setLoading(true);
    api<Member[]>(base + "/members", { signal: controller.signal })
      .then((rows) => {
        if (!disposed) setMembers(rows);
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
  }, [base, refresh]);
  async function create(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const result = await api<typeof invite>(base + "/invitations", {
        method: "POST",
        body: { recipient_id: recipient.trim(), role },
      });
      setInvite(result);
      setRecipient("");
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  async function edit(id: string, action: "role" | "disable") {
    if (busy) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await api(base + `/members/${id}/${action}`, {
        method: action === "role" ? "PUT" : "POST",
        body: action === "role" ? { role: changing?.role } : undefined,
      });
      setChanging(null);
      setDisabling(null);
      setSuccess("Membership updated.");
      setRefresh((v) => v + 1);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  async function revoke() {
    const id = invite?.id ?? invite?.invite_id;
    if (!id || busy) return;
    setBusy(true);
    setError("");
    try {
      await api(base + `/invitations/${id}/revoke`, { method: "POST" });
      setInvite(null);
      setSuccess("Invitation revoked.");
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card
      title="Team access"
      sub="Invite an enrolled AMKA user by their privately shared AMKA ID."
    >
      <ErrorBox error={error} />
      <SuccessBox message={success} />
      {loading ? (
        <Loading />
      ) : (
        <div className="member-list">
          {members.map((m) => (
            <div className="member-row" key={m.user_id}>
              <span className="setting-icon">
                <UserRound size={18} />
              </span>
              <div>
                <b>
                  {m.user_id === user.id
                    ? "You"
                    : m.user_id.slice(0, 8) + "…" + m.user_id.slice(-4)}
                </b>
                <small>{m.status}</small>
              </div>
              <span className="badge">{m.role}</span>
              {m.role !== "owner" && m.status === "active" && (
                <div className="button-row">
                  <button
                    className="btn secondary small"
                    onClick={() =>
                      setChanging({
                        id: m.user_id,
                        role: m.role as "viewer" | "editor",
                      })
                    }
                  >
                    Change role
                  </button>
                  <button
                    className="btn danger-outline small"
                    onClick={() => setDisabling(m.user_id)}
                  >
                    Disable
                  </button>
                </div>
              )}
              {changing?.id === m.user_id && (
                <div className="channel-panel button-row">
                  <select
                    aria-label="New member role"
                    value={changing.role}
                    onChange={(e) =>
                      setChanging({
                        ...changing,
                        role: e.target.value as "viewer" | "editor",
                      })
                    }
                  >
                    <option value="viewer">Viewer</option>
                    <option value="editor">Editor</option>
                  </select>
                  <button
                    className="btn primary small"
                    disabled={busy}
                    onClick={() => edit(m.user_id, "role")}
                  >
                    Confirm role
                  </button>
                  <button
                    className="btn secondary small"
                    onClick={() => setChanging(null)}
                  >
                    Cancel
                  </button>
                </div>
              )}
              {disabling === m.user_id && (
                <div className="channel-panel button-row">
                  <b>Disable this member?</b>
                  <button
                    className="btn danger small"
                    disabled={busy}
                    onClick={() => edit(m.user_id, "disable")}
                  >
                    Confirm disable
                  </button>
                  <button
                    className="btn secondary small"
                    onClick={() => setDisabling(null)}
                  >
                    Cancel
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      {invite ? (
        <div className="challenge-panel">
          <h3>Private invitation</h3>
          <p>
            Share the token only with the intended enrolled recipient. It is
            shown here once.
          </p>
          <div className="secret-line">
            <code>{invite.token}</code>
            <CopyButton value={invite.token} label="Copy invitation" />
          </div>
          <p>Expires {localDateTime(invite.expires_at)}</p>
          <div className="button-row">
            {(invite.id || invite.invite_id) && (
              <button
                className="btn danger-outline small"
                onClick={revoke}
                disabled={busy}
              >
                Revoke invitation
              </button>
            )}
            <button
              className="btn secondary small"
              onClick={() => setInvite(null)}
            >
              Close invitation
            </button>
          </div>
        </div>
      ) : (
        <form className="stack-form link-form" onSubmit={create}>
          <label>
            Recipient's AMKA ID
            <input
              value={recipient}
              required
              maxLength={36}
              placeholder="UUID shared privately by recipient"
              onChange={(e) => setRecipient(e.target.value)}
            />
          </label>
          <label>
            Access role
            <select
              value={role}
              onChange={(e) => setRole(e.target.value as "viewer" | "editor")}
            >
              <option value="viewer">Viewer — read-only</option>
              <option value="editor">Editor — record and correct</option>
            </select>
          </label>
          <button
            className="btn primary"
            disabled={busy || !/^[0-9a-fA-F-]{36}$/.test(recipient.trim())}
          >
            <Users size={17} /> Create invitation
          </button>
        </form>
      )}
    </Card>
  );
}
/** Revocation remains possible without a current service acknowledgement or business. */
export function RevocationSettings({
  historyOnly = false,
  version,
}: {
  historyOnly?: boolean;
  version?: string;
}) {
  const [consents, setConsents] = useState<Consent[]>([]),
    [channels, setChannels] = useState<Channel[]>([]),
    [loading, setLoading] = useState(false),
    [opened, setOpened] = useState(false),
    [error, setError] = useState(""),
    [channelError, setChannelError] = useState(""),
    [success, setSuccess] = useState(""),
    [pending, setPending] = useState<{ path: string; label: string } | null>(
      null,
    ),
    [busy, setBusy] = useState(false),
    [refresh, setRefresh] = useState(0);
  useEffect(() => {
    if (!opened) return;
    const controller = new AbortController();
    let cancelled = false;
    setLoading(true);
    setError("");
    setChannelError("");
    Promise.allSettled([
      api<Consent[]>("me/consents", { signal: controller.signal }),
      ...(!historyOnly
        ? [
            api<Channel[]>("me/whatsapp/channels", {
              signal: controller.signal,
            }),
          ]
        : []),
    ]).then((results) => {
      if (cancelled) return;
      const first = results[0];
      if (first.status === "fulfilled") setConsents(first.value as Consent[]);
      else setError(message(first.reason));
      const second = results[1];
      if (second?.status === "fulfilled")
        setChannels(second.value as Channel[]);
      else if (second?.status === "rejected")
        setChannelError(message(second.reason));
      setLoading(false);
    });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [opened, refresh, historyOnly]);
  const active = consents.filter(
    (c) =>
      !c.withdrawn_at &&
      (!historyOnly || c.notice_version !== version) &&
      (historyOnly || c.purpose !== "service_notice"),
  );
  async function revoke() {
    if (!pending || busy) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await api(pending.path, { method: "POST" });
      setSuccess("Revocation recorded.");
      setPending(null);
      setRefresh((v) => v + 1);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card
      title={
        historyOnly
          ? "Previous notice versions"
          : "Withdraw consent or unlink WhatsApp"
      }
      sub="Revoke previously granted permission without enabling new processing."
    >
      <button
        className="btn secondary small"
        onClick={() => setOpened((v) => !v)}
      >
        {opened ? "Hide revocation controls" : "Manage revocation"}
      </button>
      {opened && (
        <>
          <ErrorBox error={error} />
          <SuccessBox message={success} />
          {loading ? (
            <Loading />
          ) : (
            <>
              <div className="consent-history">
                {active.map((c) => (
                  <div className="history-consent" key={c.id}>
                    <div>
                      <b>{c.purpose.replaceAll("_", " ")}</b>
                      <small>Version {c.notice_version}</small>
                    </div>
                    <button
                      className="btn secondary small"
                      onClick={() =>
                        setPending({
                          path: `me/consents/${c.id}/withdraw`,
                          label: "Withdraw this permission?",
                        })
                      }
                    >
                      Withdraw
                    </button>
                  </div>
                ))}
                {!active.length && !error && (
                  <p className="muted">
                    No matching unwithdrawn consent records.
                  </p>
                )}
              </div>
              {!historyOnly && (
                <>
                  <ErrorBox error={channelError} />
                  {channels
                    .filter((c) => !c.revoked_at)
                    .map((c) => (
                      <div className="history-consent" key={c.id}>
                        <div>
                          <b>WhatsApp link</b>
                          <small>
                            {c.verified_at
                              ? localDateTime(c.verified_at, true)
                              : "Unverified"}
                          </small>
                        </div>
                        <button
                          className="btn secondary small"
                          onClick={() =>
                            setPending({
                              path: `me/whatsapp/channels/${c.id}/unlink`,
                              label: "Revoke this WhatsApp link?",
                            })
                          }
                        >
                          Unlink
                        </button>
                      </div>
                    ))}
                </>
              )}
              {pending && (
                <div className="notice-panel">
                  <AlertTriangle size={19} />
                  <div>
                    <b>{pending.label}</b>
                    <p>
                      This stops future authorized processing for this
                      permission or link.
                    </p>
                    <div className="button-row">
                      <button
                        className="btn danger small"
                        onClick={revoke}
                        disabled={busy}
                      >
                        Confirm revocation
                      </button>
                      <button
                        className="btn secondary small"
                        onClick={() => setPending(null)}
                        disabled={busy}
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </>
          )}
        </>
      )}
    </Card>
  );
}
export default function SettingsPage({
  user,
  business,
  businesses,
  notice,
  onBusinessSaved,
  onNoticeChanged,
}: {
  user: User;
  business: Business;
  businesses: Business[];
  notice: Notice;
  onBusinessSaved: (b: Business) => void;
  onNoticeChanged: () => void;
}) {
  const [consents, setConsents] = useState<Consent[]>([]),
    [loading, setLoading] = useState(true),
    [error, setError] = useState(""),
    [refresh, setRefresh] = useState(0),
    [withdrawNotice, setWithdrawNotice] = useState(false),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    let disposed = false;
    const controller = new AbortController();
    setLoading(true);
    setConsents([]);
    setError("");
    api<Consent[]>("me/consents", { signal: controller.signal })
      .then((rows) => {
        if (!disposed) setConsents(rows);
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
  }, [refresh]);
  const active = (purpose: string) =>
    consents.find(
      (c) =>
        c.purpose === purpose &&
        c.notice_version === notice.notice_version &&
        c.withdrawn_at === null,
    );
  const current = active("service_notice"),
    wa = active("whatsapp_contact"),
    ai = active("ai_transaction_extraction"),
    noticeUrl = safeHttps(notice.notice_url);
  async function withdraw() {
    if (!current || busy) return;
    setBusy(true);
    setError("");
    try {
      await api(`me/consents/${current.id}/withdraw`, { method: "POST" });
      onNoticeChanged();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">
            <span className="status-dot" /> ACCOUNT & BUSINESS
          </span>
          <h1>Settings</h1>
          <p>Manage your privacy, account links and business access.</p>
        </div>
      </div>
      <div className="settings-grid">
        <div className="settings-column">
          <Card title="Your AMKA account">
            <div className="setting-item">
              <span className="setting-icon">
                <UserRound size={22} />
              </span>
              <div className="setting-content">
                <h3>Verified account</h3>
                <p>AMKA ID — share privately only for business invitations.</p>
                <div className="secret-line">
                  <code>{user.id}</code>
                  <CopyButton value={user.id} label="Copy ID" />
                </div>
              </div>
            </div>
          </Card>
          <Card
            title="Privacy & consent"
            sub={`Current service notice · ${notice.notice_version}`}
          >
            <ErrorBox error={error} />
            {noticeUrl && (
              <a
                href={noticeUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="text-link"
              >
                Read current privacy notice <ExternalLink size={15} />
              </a>
            )}
            {loading ? (
              <Loading />
            ) : (
              <>
                <div className="setting-item">
                  <span className="setting-icon">
                    <ShieldCheck size={22} />
                  </span>
                  <div className="setting-content">
                    <div className="setting-title">
                      <h3>Service notice</h3>
                      <span className={`badge ${current ? "good" : ""}`}>
                        {current ? "Acknowledged" : "Not acknowledged"}
                      </span>
                    </div>
                    <p>
                      Required to access AMKA business data. Withdrawing pauses
                      access until the current notice is acknowledged again.
                    </p>
                    {current &&
                      (withdrawNotice ? (
                        <div className="notice-panel">
                          <AlertTriangle size={19} />
                          <div>
                            <b>Withdraw current acknowledgement?</b>
                            <div className="button-row">
                              <button
                                className="btn danger small"
                                disabled={busy}
                                onClick={withdraw}
                              >
                                Confirm withdrawal
                              </button>
                              <button
                                className="btn secondary small"
                                onClick={() => setWithdrawNotice(false)}
                              >
                                Cancel
                              </button>
                            </div>
                          </div>
                        </div>
                      ) : (
                        <button
                          className="btn secondary small"
                          onClick={() => setWithdrawNotice(true)}
                        >
                          Withdraw acknowledgement
                        </button>
                      ))}
                  </div>
                </div>
                <ConsentAction
                  purpose="whatsapp"
                  item={wa}
                  enabled={notice.whatsapp_opt_in_enabled && !!noticeUrl}
                  notice={notice}
                  onChanged={() => setRefresh((v) => v + 1)}
                />
                <ConsentAction
                  purpose="ai"
                  item={ai}
                  enabled={notice.ai_opt_in_enabled && !!noticeUrl}
                  notice={notice}
                  onChanged={() => setRefresh((v) => v + 1)}
                />
                <details className="consent-history">
                  <summary>Consent history ({consents.length})</summary>
                  {consents.map((c) => (
                    <div className="history-consent" key={c.id}>
                      <div>
                        <b>{c.purpose.replaceAll("_", " ")}</b>
                        <small>
                          Version {c.notice_version} ·{" "}
                          {localDateTime(c.captured_at, true)}
                        </small>
                      </div>
                      <span className="badge">
                        {c.withdrawn_at ? "Withdrawn" : "Recorded"}
                      </span>
                    </div>
                  ))}
                </details>
              </>
            )}
          </Card>
          <RevocationSettings historyOnly version={notice.notice_version} />
          {!loading && !error && (
            <WhatsAppSettings
              business={business}
              businesses={businesses}
              notice={notice}
              consent={!!wa}
            />
          )}
        </div>
        <div className="settings-column">
          <BusinessSettings business={business} onSaved={onBusinessSaved} />
          {business.role === "owner" && (
            <TeamSettings business={business} user={user} />
          )}
          <Card
            title="Account security"
            sub="Managed by your approved identity provider"
          >
            <div className="notice-panel">
              <ShieldCheck size={22} />
              <span>
                Use the provider's account management, recovery and MFA
                settings. AMKA does not collect your password in this dashboard.
              </span>
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}
