// The app's line to the hosted API (whoknows/api.py). The site is on another origin, so it signs in with a
// Bearer token, never the API's cookie: sign-in comes back here with ?wk_code=..., which is traded once at
// POST /api/session. The token is kept in this browser until sign-out or until it runs out (30 days).
import { API } from "@/lib/links";

const KEY = "wk-token";

export type Identity = { provider: string; login: string | null; email: string | null };
export type User = { id: string; name: string; email: string | null; identities: Identity[] };
export type TeamRow = { id: string; name: string; role: string };
// A change to what WhoKnows reads or shares, shown once (whoknows/notice.py).
export type Notice = { id: string; title: string; text: string; link: string };
export type Me = { user: User; teams: TeamRow[]; waiting_on_you: number; notice?: Notice };
export type Member = { id: string; name: string; role: string; commits?: number };
export type Connection = { id: string; kind: string; ref: string; added_by: string; state?: "reading" | "ready" | "error"; error?: string };
export type TeamInfo = {
  team: { id: string; name: string };
  you: string;
  members: Member[];
  connections: Connection[];
  private_repos?: boolean;
  installations?: { account: string }[];
  right_so_far?: RightSoFar;
};
// How often the first name in an answer was right, by the team's own votes. Only there once enough people have said.
export type RightSoFar = { votes: number; right: number };
type Someone = { id: string; name: string };
export type Answer = {
  question: string;
  asked: number;
  know: number;
  sure: "knows" | "likely" | "guess" | "nobody"; // how sure the answer is, and the same in words
  headline: string;
  who: { person: string; level: string; why: string }[];
  quotes: { person: string; text: string; from?: string }[];
  summary?: string; // written by AI from the quotes, when the server has it on
  notified: number;
  waiting: { person: string; request: string; busy_until?: number }[];
  vote?: { ticket: string; named: Someone | null; others: Someone[] }; // to say whether it was right (api.py)
  unread?: { repo: string; why: string }[]; // connected repos this answer couldn't draw on
};
export type Notes = { text: string; updated: number | null; max: number };
export type Sharing = { default: "share" | "ask"; always: { id: string; name: string }[] };
export type Choice = { id: "always" | "once" | "deny"; label: string };
export type Incoming = { id: string; from: { id: string; name: string }; question: string; path: string; quote: string; asked: number; choices: Choice[] };
export type Outgoing = { id: string; to: { id: string; name: string }; question: string; status: "pending" | "allowed" | "declined"; asked: number; path?: string; quote?: string };
export type Requests = { for_you: Incoming[]; yours: Outgoing[] };

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

// Storage can be off (private windows, some embeds); then the person just signs in again next visit.
export function token(): string | null {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

function keep(value: string | null) {
  try {
    if (value) localStorage.setItem(KEY, value);
    else localStorage.removeItem(KEY);
  } catch {}
}

export async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  const t = token();
  if (t) headers.Authorization = `Bearer ${t}`;
  if (method !== "GET") headers["Content-Type"] = "application/json";
  let reply: Response;
  try {
    reply = await fetch(API + path, { method, headers, body: method === "GET" ? undefined : JSON.stringify(body ?? {}) });
  } catch {
    throw new ApiError(0, "Couldn't reach WhoKnows. Check your connection and try again.");
  }
  const data = await reply.json().catch(() => ({}));
  if (reply.status === 401) keep(null);
  if (!reply.ok) throw new ApiError(reply.status, data.error ?? `Something went wrong (${reply.status}).`);
  return data as T;
}

/** Where a sign-in button goes: off to the provider, and back to this page. */
export function signInUrl(provider: string, back: string): string {
  return `${API}/auth/${provider}/start?next=${encodeURIComponent(back)}`;
}

/** Trade the one-time code sign-in came back with for a token. */
export async function finishSignIn(code: string): Promise<void> {
  const { token: t } = await call<{ token: string }>("POST", "/api/session", { code });
  keep(t);
}

/** Forget this browser's sign-in without telling the server, for when the account is already gone. */
export function forget(): void {
  keep(null);
}

export async function signOut(): Promise<void> {
  await call("POST", "/auth/logout").catch(() => {});
  keep(null);
}
