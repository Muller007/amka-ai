import { cookies } from "next/headers";
import { configured, sessionCookie } from "@/server/config";
import { openSession } from "@/server/seal";
import { AuthAction, Brand } from "@/components/common";
import Dashboard from "@/components/dashboard";
import SupabaseSignIn from "@/components/supabase-sign-in";
import {
  ArrowDownLeft,
  ArrowUpRight,
  CheckCircle2,
  MessageCircle,
  ShieldCheck,
  Wallet,
  ChartNoAxesCombined,
} from "lucide-react";

export const dynamic = "force-dynamic";

function LoginPage({
  ready,
  notice,
  supabase,
}: {
  ready: boolean;
  notice?: string;
  supabase?: boolean;
}) {
  const warnings: Record<string, string> = {
    "login-failed": "We couldn’t complete sign-in. Please try again.",
    "session-expired": "Your secure session expired. Sign in again.",
    "signed-out": "You signed out of this dashboard.",
    "logout-unverified":
      "This browser was signed out, but server or provider logout could not be verified.",
    "provider-logout-unavailable":
      "This browser was signed out. Provider sign-out could not be verified.",
  };
  return (
    <main className="login-shell">
      <section className="login-side">
        <Brand />
        <div className="login-content">
          <span className="eyebrow">
            <span className="status-dot" /> BUSINESS FINANCES
          </span>
          <h1>
            Every rand
            <br />
            has a story<span>.</span>
          </h1>
          <p>
            Keep track of what comes in, what goes out, and what matters most
            for your business.
          </p>
          {typeof notice === "string" && Object.hasOwn(warnings, notice) && (
            <div className="alert" role="status">
              {warnings[notice]}
            </div>
          )}
          {!ready && (
            <div className="alert" role="status">
              <ShieldCheck size={20} />
              <span>
                <b>Secure setup required.</b> An approved identity provider and
                AMKA API must be configured before sign-in opens.
              </span>
            </div>
          )}
          {supabase ? (
            <SupabaseSignIn />
          ) : (
            <AuthAction kind="start" disabled={!ready} />
          )}
          <div className="login-security">
            <ShieldCheck size={18} /> Secure sign-in through your approved
            identity provider.
          </div>
        </div>
        <footer>
          © 2026 Asili Tech <span>Made for South African businesses</span>
        </footer>
      </section>
      <section className="login-hero" aria-label="AMKA product overview">
        <div className="hero-shape hero-shape-a" />
        <div className="hero-shape hero-shape-b" />
        <div className="login-hero-inner">
          <div className="hero-message">
            <div className="hero-orb">
              <Wallet size={28} />
            </div>
            <div>
              <span>Understand your activity</span>
              <h2>Build a clearer picture.</h2>
            </div>
          </div>
          <div className="product-art" aria-hidden="true">
            <div className="art-title">
              <div>
                <span>FINANCIAL OVERVIEW</span>
                <strong>Recorded movement</strong>
              </div>
              <div className="art-chart-icon">
                <ChartNoAxesCombined size={24} />
              </div>
            </div>
            <div className="art-metrics">
              <div>
                <ArrowDownLeft size={23} />
                <b>Income</b>
                <i />
              </div>
              <div>
                <ArrowUpRight size={23} />
                <b>Expenses</b>
                <i />
              </div>
            </div>
            <div className="art-bars">
              {[34, 59, 42, 81, 62, 91, 48, 74, 63, 38, 81].map((n, i) => (
                <span key={i} style={{ height: n + "%" }} />
              ))}
            </div>
            <div className="art-caption">
              <CheckCircle2 size={17} /> Confirmed entries only
            </div>
          </div>
          <div className="hero-bottom">
            <MessageCircle size={27} />
            <div>
              <strong>From WhatsApp to your ledger</strong>
              <p>Review, confirm and track in one place.</p>
            </div>
          </div>
        </div>
      </section>
    </main>
  );
}

export default async function Home({
  searchParams,
}: {
  searchParams: Promise<{ notice?: string }>;
}) {
  const config = configured();
  const session = config
    ? await openSession(
        config,
        (await cookies()).get(sessionCookie(config))?.value,
      )
    : null;
  if (!session)
    return (
      <LoginPage
        ready={!!config}
        supabase={config?.profile === "supabase"}
        notice={(await searchParams).notice}
      />
    );
  return <Dashboard expiresAt={session.expiresAt} />;
}
