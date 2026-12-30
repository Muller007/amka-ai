"use client";
import { useState, type FormEvent } from "react";
import { ArrowRight, LoaderCircle } from "lucide-react";
import { ErrorBox } from "./common";

export default function SupabaseSignIn() {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const form = e.currentTarget,
      values = new FormData(form);
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/auth/password", {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: values.get("email"),
          password: values.get("password"),
        }),
      });
      form.reset();
      if (!response.ok) {
        const data = await response.json().catch(() => null);
        setError(data?.error?.message ?? "Sign-in unavailable. Try again.");
        return;
      }
      window.location.assign("/");
    } catch {
      setError("Sign-in unavailable. Try again.");
    } finally {
      form.reset();
      setBusy(false);
    }
  }
  return (
    <form
      className="stack-form"
      method="post"
      action="/auth/password"
      onSubmit={submit}
    >
      <label>
        Email address
        <input
          type="email"
          name="email"
          autoComplete="username"
          maxLength={254}
          required
          disabled={busy}
        />
      </label>
      <label>
        Password
        <input
          type="password"
          name="password"
          autoComplete="current-password"
          maxLength={256}
          required
          disabled={busy}
        />
      </label>
      <ErrorBox error={error} />
      <button className="btn primary large" type="submit" disabled={busy}>
        {busy ? <LoaderCircle size={18} className="spin" /> : null} Sign in
        securely <ArrowRight size={18} />
      </button>
      <p className="muted">
        Pilot access by invitation. Contact the AMKA team for account support.
      </p>
    </form>
  );
}
