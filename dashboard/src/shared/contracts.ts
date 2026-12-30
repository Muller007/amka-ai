export type Role = "owner" | "editor" | "viewer";
export type Period = "today" | "yesterday" | "week" | "month";
export type Direction = "income" | "expense";
export type User = { id: string; preferred_locale: string; status: string };
export type Business = {
  id: string;
  display_name: string;
  business_type: string;
  currency: "ZAR";
  timezone: string;
  role: Role;
};
export type Notice = {
  notice_version: string;
  notice_url: string;
  enrollment_enabled: boolean;
  whatsapp_opt_in_enabled: boolean;
  ai_opt_in_enabled: boolean;
};
export type Consent = {
  id: string;
  purpose: string;
  notice_version: string;
  captured_at: string;
  withdrawn_at: string | null;
};
export type Figures = {
  confirmed_count: number;
  has_records: boolean;
  recorded_income: string | null;
  recorded_expenses: string | null;
  net_recorded_movement: string | null;
};
export type Summary = Figures & {
  period_start: string;
  period_end_exclusive: string;
  timezone: string;
  currency: "ZAR";
  caveat: string;
};
export type Daily = Figures & { day: string };
export type Overview = {
  period: Period;
  as_of: string;
  summary: Summary;
  daily: Daily[];
};
export type Entry = {
  id: string;
  direction: Direction;
  amount: string;
  currency: "ZAR";
  occurred_at: string;
  time_precision: "date" | "timestamp";
  recorded_at?: string;
  source: "web" | "whatsapp";
  description: string;
};
export type Proposal = Omit<Entry, "source"> & {
  business_id: string;
  state: "pending" | "confirmed" | "rejected";
  expires_at: string;
};
export type Adjustment = {
  id: string;
  sequence: number;
  kind: "correct" | "void";
  reason: string;
  amount: string | null;
  direction: Direction | null;
  recorded_at: string;
  occurred_at: string | null;
  description: string | null;
  actor_id: string;
};
export type Reconciliation = {
  original: Entry;
  effective: Entry | null;
  state: "original" | "corrected" | "voided";
  revision: number;
  adjustments: Adjustment[];
};
export type Fields = {
  direction: Direction;
  amount: string;
  currency: "ZAR";
  occurred_on: string;
  description: string;
};
export type Draft = {
  id: string;
  business_id: string;
  state: "clarification" | "pending" | "confirmed" | "rejected" | "expired";
  review_ref: string;
  fields: Partial<Fields> & { date?: string };
  clarification_field: string | null;
  question: string | null;
  expires_at: string;
  transaction_id: string | null;
};
export type Channel = {
  id: string;
  provider: string;
  verified_at: string | null;
  revoked_at: string | null;
  business_id: string | null;
  active: boolean;
};
export type Challenge = {
  challenge_id: string;
  command: string;
  receiver: string;
  expires_at: string;
};
export type ChallengeStatus = {
  id: string;
  state: "verified" | "expired" | "pending" | "cancelled";
  channel_id: string | null;
  expires_at: string;
};
export type Member = { user_id: string; role: Role; status: string };
