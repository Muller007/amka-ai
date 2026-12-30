"use client";
import { useState, type ReactNode } from "react";
import {
  Sprout,
  ArrowRight,
  AlertCircle,
  LoaderCircle,
  LogOut,
  CheckCircle2,
  ShieldCheck,
  Copy,
} from "lucide-react";
import { message } from "@/shared/api";

export function Brand({ light = false }: { light?: boolean }) {
  return (
    <div className={`brand ${light ? "brand-light" : ""}`}>
      <span className="brand-mark">
        <Sprout size={26} strokeWidth={2.4} />
      </span>
      <div>
        <div className="brand-word">
          amka<span>.</span>
        </div>
        <small>BY ASILI TECH</small>
      </div>
    </div>
  );
}
export function ErrorBox({ error }: { error: string }) {
  return error ? (
    <div className="alert error" role="alert">
      <AlertCircle size={20} />
      <span>{error}</span>
    </div>
  ) : null;
}
export function SuccessBox({ message: msg }: { message: string }) {
  return msg ? (
    <div className="alert success" role="status">
      <CheckCircle2 size={19} />
      <span>{msg}</span>
    </div>
  ) : null;
}
export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="loading" role="status">
      <LoaderCircle size={20} className="spin" />
      {label}
    </div>
  );
}
export function Empty({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty">
      <div className="empty-icon">
        <Sprout size={26} />
      </div>
      <h3>{title}</h3>
      <p>{description}</p>
      {children}
    </div>
  );
}
export function Card({
  title,
  sub,
  children,
  action,
  className = "",
}: {
  title?: string;
  sub?: string;
  children: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <section className={`card ${className}`}>
      {(title || action) && (
        <header className="card-head">
          <div>
            {title && <h2>{title}</h2>}
            {sub && <p>{sub}</p>}
          </div>
          {action}
        </header>
      )}
      {children}
    </section>
  );
}
export function AuthAction({
  kind,
  disabled = false,
}: {
  kind: "start" | "logout";
  disabled?: boolean;
}) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const execute = async () => {
    setBusy(true);
    setError("");
    try {
      const res = await fetch("/auth/" + kind, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
      });
      const data = await res.json();
      if (!res.ok || typeof data.url !== "string")
        throw new Error(data.error?.message || "Authentication unavailable.");
      const target = new URL(data.url);
      if (
        target.origin !== window.location.origin &&
        target.protocol !== "https:"
      )
        throw new Error("Invalid identity destination.");
      window.location.assign(target.href);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Authentication unavailable.");
      setBusy(false);
    }
  };
  return (
    <div className={kind === "start" ? "auth-action" : "logout-action"}>
      <button
        type="button"
        className={
          kind === "start" ? "btn primary large" : "btn ghost logout-btn"
        }
        disabled={busy || disabled}
        onClick={execute}
      >
        {busy ? (
          <LoaderCircle className="spin" size={18} />
        ) : kind === "logout" ? (
          <LogOut size={18} />
        ) : null}
        {kind === "start" ? "Continue securely" : "Sign out"}
        {kind === "start" && <ArrowRight size={18} />}
      </button>
      <ErrorBox error={error} />
    </div>
  );
}
export function CopyButton({
  value,
  label = "Copy",
}: {
  value: string;
  label?: string;
}) {
  const [copied, setCopied] = useState(false),
    [error, setError] = useState("");
  return (
    <div>
      <button
        type="button"
        className="btn secondary small"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(value);
            setCopied(true);
            setError("");
            setTimeout(() => setCopied(false), 2500);
          } catch {
            setError("Copy is unavailable. Select and copy the text manually.");
          }
        }}
      >
        <Copy size={15} />
        {copied ? "Copied" : label}
      </button>
      <ErrorBox error={error} />
    </div>
  );
}
export function SecureNote() {
  return (
    <div className="secure-note">
      <ShieldCheck size={18} />
      <span>
        Verified account. Your financial data stays in your authorized business.
      </span>
    </div>
  );
}
export function runError(e: unknown, setError: (s: string) => void) {
  setError(message(e));
}
