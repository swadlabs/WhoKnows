"use client";

// The app: sign in, your teams, and one team's Ask, Requests, Team and Your sharing tabs.
// Everything here is a client of the hosted API (lib/api.ts); nothing is kept on this site's side.
import { useCallback, useEffect, useRef, useState } from "react";
import { Bell } from "lucide-react";
import { API, PRIVACY, TERMS } from "@/lib/links";
import {
  ApiError,
  call,
  finishSignIn,
  forget,
  signInUrl,
  signOut,
  token,
  type Answer,
  type Identity,
  type Me,
  type Notes,
  type Requests,
  type Sharing,
  type TeamInfo,
} from "@/lib/api";
import s from "./App.module.css";

const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
const JOIN_KEY = "wk-join";
const LINK_KEY = "wk-link-slack"; // a /whoknows link token, kept through signing in
type Tab = "ask" | "requests" | "team" | "sharing";

function message(e: unknown) {
  return e instanceof Error ? e.message : "Something went wrong.";
}

// Where you are lives in the address (?team=t_... or ?account), so reload and the back button keep it.
function teamInUrl(): string | null {
  return new URLSearchParams(location.search).get("team");
}

function accountInUrl(): boolean {
  return new URLSearchParams(location.search).has("account");
}

function go(team: string | null, account = false) {
  const url = new URL(location.href);
  url.search = account ? "?account" : team ? `?team=${team}` : "";
  history.pushState(null, "", url);
}

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [phase, setPhase] = useState<"loading" | "out" | "in" | "deleted">("loading");
  const [team, setTeam] = useState<string | null>(null);
  const [account, setAccount] = useState(false);
  const [linkToken, setLinkToken] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("ask");
  const [error, setError] = useState("");
  const [busyUntil, setBusyUntil] = useState<number | null>(null);

  // The header says when you're busy (busy for a while, or quiet hours). Your agent's busy section updates it.
  useEffect(() => {
    if (phase !== "in") return;
    call<Busy>("GET", "/api/me/busy")
      .then((b) => setBusyUntil(b.until ?? null))
      .catch(() => {});
    const onBusy = (e: Event) => setBusyUntil((e as CustomEvent<number | null>).detail);
    window.addEventListener("wk-busy", onBusy);
    return () => window.removeEventListener("wk-busy", onBusy);
  }, [phase]);

  const refresh = useCallback(async () => {
    try {
      setMe(await call<Me>("GET", "/api/me"));
      setPhase("in");
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setPhase("out");
      else setError(message(e));
    }
  }, []);

  useEffect(() => {
    const url = new URL(location.href);
    const code = url.searchParams.get("wk_code");
    const join = url.searchParams.get("join");
    const link = url.searchParams.get("link_slack");
    try {
      if (join) sessionStorage.setItem(JOIN_KEY, join); // kept through the trip to the sign-in provider
      if (link) sessionStorage.setItem(LINK_KEY, link);
    } catch {}
    if (url.searchParams.has("private")) setTab("team"); // back from installing the GitHub App
    url.searchParams.delete("private");
    url.searchParams.delete("tab");
    url.searchParams.delete("wk_code");
    url.searchParams.delete("join");
    url.searchParams.delete("link_slack");
    history.replaceState(null, "", url); // one-time codes shouldn't stay in the address or history
    setTeam(teamInUrl());
    setAccount(accountInUrl());
    const onBack = () => {
      setTeam(teamInUrl());
      setAccount(accountInUrl());
    };
    window.addEventListener("popstate", onBack);

    (async () => {
      try {
        if (code) await finishSignIn(code);
      } catch (e) {
        setError(message(e));
      }
      if (!token()) return setPhase("out");
      let pending: string | null = null;
      let linking: string | null = link;
      try {
        pending = sessionStorage.getItem(JOIN_KEY);
        sessionStorage.removeItem(JOIN_KEY);
        linking = sessionStorage.getItem(LINK_KEY);
        sessionStorage.removeItem(LINK_KEY);
      } catch {}
      if (linking) {
        // Linking is decided on the account screen, after it shows whose Slack account this is.
        setLinkToken(linking);
        go(null, true);
        setAccount(true);
      }
      if (pending) {
        try {
          const joined = await call<{ id: string }>("POST", "/api/join", { code: pending });
          go(joined.id);
          setTeam(joined.id);
        } catch (e) {
          setError(message(e));
        }
      }
      await refresh();
    })();
    return () => window.removeEventListener("popstate", onBack);
  }, [refresh]);

  const open = (id: string | null, to: Tab = "ask") => {
    go(id);
    setTeam(id);
    setAccount(false);
    setTab(to);
    setError("");
  };
  const clearLink = useCallback(() => setLinkToken(null), []);
  const openAccount = () => {
    go(null, true);
    setAccount(true);
    setError("");
  };

  if (!API) {
    return (
      <Frame>
        <h1 className={s.title}>Not set up</h1>
        <p className={s.lede}>This build of the site doesn&apos;t know where the WhoKnows API is. Build it with NEXT_PUBLIC_API_URL set.</p>
      </Frame>
    );
  }

  const waiting = me?.waiting_on_you ?? 0;
  const firstTeam = me?.teams[0]?.id ?? null;
  const header = (
    <header className={s.header}>
      <button type="button" className={s.mark} onClick={() => open(null)}>
        whoknows<span>.</span>
      </button>
      {phase === "in" && me && (
        <div className={s.who}>
          <button
            type="button"
            className={s.bell}
            aria-label={waiting ? `${waiting} waiting on you` : "Requests"}
            onClick={() => (team ?? firstTeam) && open(team ?? firstTeam, "requests")}
          >
            <Bell size={18} strokeWidth={1.75} aria-hidden="true" />
            {waiting > 0 && <span className={`${s.count} num`}>{waiting}</span>}
          </button>
          {busyUntil && <span className={`${s.busyTag} num`}>Busy until {clock(busyUntil)}</span>}
          <button type="button" className={s.name} onClick={openAccount}>
            {me.user.name}
          </button>
          <button
            type="button"
            className="pill pill-ghost pill-small"
            onClick={async () => {
              await signOut();
              setMe(null);
              setPhase("out");
              open(null);
            }}
          >
            Sign out
          </button>
        </div>
      )}
    </header>
  );

  return (
    <div className={s.app}>
      {header}
      <main className={s.main}>
        {error && (
          <p className={s.error} role="alert">
            {error}
          </p>
        )}
        {phase === "in" && me?.notice && (
          <section className={s.notice} aria-label="What's changing">
            <p className={s.strong}>{me.notice.title}</p>
            <p className={s.dim}>{me.notice.text}</p>
            <div className={s.noticeActions}>
              <a className="link" href={me.notice.link} target="_blank" rel="noreferrer">
                What we read and why
              </a>
              <button
                type="button"
                className="pill pill-small"
                onClick={async () => {
                  const id = me.notice?.id;
                  setMe({ ...me, notice: undefined });
                  // Shown again next time if this fails. The reply has the next one, if there's another.
                  const next = await call<{ notice?: Me["notice"] }>("POST", "/api/me/notice", { id }).catch(() => null);
                  if (next?.notice) setMe((now) => now && { ...now, notice: next.notice });
                }}
              >
                Got it
              </button>
            </div>
          </section>
        )}
        {phase === "loading" && <p className={s.quiet}>Loading…</p>}
        {phase === "out" && <SignIn />}
        {phase === "deleted" && (
          <div className={s.narrow}>
            <h1 className={s.title}>Deleted</h1>
            <p className={s.lede}>Everything WhoKnows kept about you is gone, and you&apos;re signed out.</p>
          </div>
        )}
        {phase === "in" && me && account && (
          <Account
            me={me}
            linkToken={linkToken}
            onLinkDone={clearLink}
            onChange={refresh}
            onBack={() => open(null)}
            onDeleted={() => {
              forget();
              setMe(null);
              setPhase("deleted");
            }}
          />
        )}
        {phase === "in" && me && !account && !team && <Teams me={me} onOpen={(id) => open(id)} onChange={refresh} />}
        {phase === "in" && me && !account && team && (
          <Team key={team} id={team} me={me} tab={tab} onTab={setTab} onBack={() => open(null)} onChange={refresh} />
        )}
      </main>
    </div>
  );
}

function Frame({ children }: { children: React.ReactNode }) {
  return (
    <div className={s.app}>
      <main className={s.main}>{children}</main>
    </div>
  );
}

// ------------------------------------------------------------------ sign in

function SignIn() {
  const [providers, setProviders] = useState<{ id: string; name: string }[] | null>(null);
  useEffect(() => {
    call<{ providers: { id: string; name: string }[] }>("GET", "/api/signin")
      .then((r) => setProviders(r.providers))
      .catch(() => setProviders([]));
  }, []);
  let back = `${location.origin}${location.pathname}`;
  try {
    const join = sessionStorage.getItem(JOIN_KEY);
    if (join) back += `?join=${encodeURIComponent(join)}`;
  } catch {}
  return (
    <div className={s.narrow}>
      <h1 className={s.title}>Sign in</h1>
      <p className={s.lede}>
        Your agent asks your team&apos;s agents, so you don&apos;t have to. Sign in with the account you commit with, so your agent knows your
        work.
      </p>
      <div className={s.stack}>
        {providers?.map((p, i) => (
          <a key={p.id} className={`pill ${i === 0 ? "pill-primary" : "pill-ghost"}`} href={signInUrl(p.id, back)}>
            Continue with {p.name}
          </a>
        ))}
        {providers?.length === 0 && <p className={s.quiet}>Signing in isn&apos;t available right now. Try again in a minute.</p>}
      </div>
      <p className={s.mono}>Got an invite link? Sign in first and you&apos;ll land on the team.</p>
      <p className={s.mono}>
        By signing in you agree to the{" "}
        <a className="link" href={TERMS}>
          terms
        </a>
        , and the{" "}
        <a className="link" href={PRIVACY}>
          privacy page
        </a>{" "}
        says what WhoKnows keeps.
      </p>
    </div>
  );
}

// ------------------------------------------------------------------- teams

function Teams({ me, onOpen, onChange }: { me: Me; onOpen: (id: string) => void; onChange: () => Promise<void> }) {
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const act = async (fn: () => Promise<{ id: string }>) => {
    setBusy(true);
    setError("");
    try {
      const team = await fn();
      await onChange();
      onOpen(team.id);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={s.page}>
      <h1 className={s.title}>Your teams</h1>
      {me.teams.length === 0 && <p className={s.lede}>No teams yet. Make one, or join one with the code a teammate sent you.</p>}
      <div className={s.stack}>
        {me.teams.map((t) => (
          <button key={t.id} type="button" className={s.teamCard} onClick={() => onOpen(t.id)}>
            <span className={s.teamName}>{t.name}</span>
            <span className={s.mono}>{t.role === "owner" ? "Owner" : "Member"}</span>
            <span className={s.open}>Open →</span>
          </button>
        ))}
      </div>
      {error && (
        <p className={s.error} role="alert">
          {error}
        </p>
      )}
      <div className={s.split}>
        <form
          className={s.ruled}
          onSubmit={(e) => {
            e.preventDefault();
            act(() => call("POST", "/api/teams", { name }));
          }}
        >
          <label htmlFor="new-team" className={s.label}>
            Make a team
          </label>
          <div className={s.row}>
            <input id="new-team" className={s.field} placeholder="Team name" value={name} onChange={(e) => setName(e.target.value)} />
            <button type="submit" className="pill pill-primary" disabled={busy || !name.trim()}>
              Make it
            </button>
          </div>
        </form>
        <form
          className={s.ruled}
          onSubmit={(e) => {
            e.preventDefault();
            act(() => call("POST", "/api/join", { code: code.trim() }));
          }}
        >
          <label htmlFor="join-code" className={s.label}>
            Join with an invite code
          </label>
          <div className={s.row}>
            <input id="join-code" className={s.field} placeholder="Paste the code" value={code} onChange={(e) => setCode(e.target.value)} />
            <button type="submit" className="pill pill-ghost" disabled={busy || !code.trim()}>
              Join
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

// -------------------------------------------------------------------- team

function Team({
  id,
  me,
  tab,
  onTab,
  onBack,
  onChange,
}: {
  id: string;
  me: Me;
  tab: Tab;
  onTab: (t: Tab) => void;
  onBack: () => void;
  onChange: () => Promise<void>;
}) {
  const [info, setInfo] = useState<TeamInfo | null>(null);
  const [requests, setRequests] = useState<Requests | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [t, r] = await Promise.all([call<TeamInfo>("GET", `/api/teams/${id}`), call<Requests>("GET", `/api/teams/${id}/requests`)]);
      setInfo(t);
      setRequests(r);
    } catch (e) {
      setError(message(e));
    }
  }, [id]);

  useEffect(() => {
    load();
  }, [load]);

  // While a repo is being read for the first time, look again until its agents are ready (for two minutes at most).
  const looks = useRef(0);
  const mineKnown = info?.members.find((m) => m.id === me.user.id)?.commits !== undefined;
  const gettingReady =
    !!info && (info.connections.some((c) => c.state === "reading") || (!mineKnown && info.connections.some((c) => c.state === "ready")));
  useEffect(() => {
    if (!gettingReady || looks.current >= 40) return;
    const t = setTimeout(() => {
      looks.current += 1;
      load();
    }, 3000);
    return () => clearTimeout(t);
  }, [gettingReady, info, load]);

  if (error && !info) {
    return (
      <div className={s.page}>
        <p className={s.error} role="alert">
          {error}
        </p>
        <button type="button" className="pill pill-ghost" onClick={onBack}>
          Back to your teams
        </button>
      </div>
    );
  }
  if (!info || !requests) return <p className={s.quiet}>Loading…</p>;

  const mine = requests.for_you.length;
  const tabs: [Tab, string][] = [
    ["ask", "Ask"],
    ["requests", mine ? `Requests (${mine})` : "Requests"],
    ["team", "Team"],
    ["sharing", "Your agent"],
  ];
  // Answering or asking changes what's waiting, here and on the bell.
  const changed = async () => {
    await Promise.all([load(), onChange()]);
  };

  return (
    <div className={s.page}>
      <div className={s.heading}>
        <button type="button" className={s.back} onClick={onBack}>
          ← Your teams
        </button>
        <h1 className={s.title}>{info.team.name}</h1>
      </div>
      <nav className={s.tabs} aria-label="Team">
        {tabs.map(([key, label]) => (
          <button key={key} type="button" className={s.tab} aria-current={tab === key ? "page" : undefined} onClick={() => onTab(key)}>
            {label}
          </button>
        ))}
      </nav>
      {tab === "ask" && <Ask id={id} info={info} onAsked={changed} />}
      {tab === "requests" && <RequestsTab id={id} requests={requests} onAnswered={changed} />}
      {tab === "team" && (
        <People
          id={id}
          info={info}
          me={me}
          onChange={load}
          onLeft={async () => {
            await onChange();
            onBack();
          }}
        />
      )}
      {tab === "sharing" && <SharingTab id={id} known={<Known info={info} me={me} />} />}
    </div>
  );
}

function Ask({ id, info, onAsked }: { id: string; info: TeamInfo; onAsked: () => Promise<void> }) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (info.connections.length === 0) {
    return <p className={s.lede}>Connect a repo under Team first, so the agents have something to know.</p>;
  }

  return (
    <div className={s.stack}>
      <form
        className={s.stackTight}
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError("");
          try {
            setAnswer(await call<Answer>("POST", `/api/teams/${id}/ask`, { question }));
            await onAsked();
          } catch (err) {
            setError(message(err));
          } finally {
            setBusy(false);
          }
        }}
      >
        <label htmlFor="question" className={s.label}>
          Ask your team&apos;s agents
        </label>
        <div className={s.row}>
          <input
            id="question"
            className={s.field}
            placeholder="who knows the upload retry?"
            maxLength={500}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
          />
          <button type="submit" className="pill pill-primary" disabled={busy || !question.trim()}>
            {busy ? "Asking…" : "Ask"}
          </button>
        </div>
      </form>
      {error && (
        <p className={s.error} role="alert">
          {error}
        </p>
      )}
      {answer && <Result answer={answer} />}
      {answer?.vote && <Vote key={answer.vote.ticket} id={id} vote={answer.vote} />}
    </div>
  );
}

function Result({ answer }: { answer: Answer }) {
  return (
    <div className={s.stack} aria-live="polite">
      <div className={s.stackTight}>
        <h2 className={s.h2}>{answer.headline}</h2>
        <p className={s.mono}>
          Asked {answer.asked} agent{answer.asked === 1 ? "" : "s"} at once. People notified: {answer.notified}.
        </p>
      </div>
      {answer.who.length > 0 && (
        <div className={s.card}>
          <span className={s.kick}>{answer.sure === "guess" ? "Closest" : "Why them"}</span>
          {answer.who.map((w, i) => (
            <div key={w.person} className={s.person}>
              <span className={s.personName}>
                {i + 1}. {w.person}
              </span>
              <span className={s.dim}>{w.why}</span>
            </div>
          ))}
        </div>
      )}
      {answer.summary && (
        <div className={s.card}>
          <span className={s.kick}>In short</span>
          <p>{answer.summary}</p>
          <span className={s.dim}>Written by AI from the quotes below. Check them before you act on it.</span>
        </div>
      )}
      {answer.unread?.map((u) => (
        <p key={u.repo} className={s.dim}>
          This answer doesn&apos;t include {u.repo}: {u.why}.
        </p>
      ))}
      {answer.quotes.map((q) => (
        <div key={q.person + q.text} className={s.card}>
          <span className={s.kick}>What {q.person} wrote{q.from ? ` · ${q.from}` : ""}</span>
          <p className={s.quote}>&ldquo;{q.text}&rdquo;</p>
        </div>
      ))}
      {answer.waiting.map((w) => (
        <div key={w.request} className={s.waiting}>
          <span className={s.kickPop}>Waiting on {w.person}</span>
          <p>
            {w.person}&apos;s agent asks them before quoting their commits.
            {w.busy_until ? ` They're busy until ${clock(w.busy_until)}, so it reaches them then.` : ""} Their words show up under
            Requests when they say yes.
          </p>
        </div>
      ))}
    </div>
  );
}

/** Was this the right person? Yes, or no and who it was. */
function Vote({ id, vote }: { id: string; vote: NonNullable<Answer["vote"]> }) {
  const [said, setSaid] = useState<"" | "yes" | "no" | "picked">("");
  const [right, setRight] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const status = useRef<HTMLParagraphElement>(null);

  const send = async (what: "yes" | "no" | "undo", next: typeof said, who?: string) => {
    setBusy(true);
    setError("");
    try {
      await call("POST", `/api/teams/${id}/votes`, { ticket: vote.ticket, said: what, right: who || null });
      setSaid(next);
      if (what === "undo") setRight("");
      // The button that was pressed is gone now, so the keyboard and screen reader go on from what replaced it.
      requestAnimationFrame(() => status.current?.focus());
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
    }
  };

  const picking = said === "no" || (!vote.named && said === "");
  const line =
    said === "yes" || said === "picked"
      ? "Thanks. That helps your team's next answers about this."
      : said === "no"
        ? "Thanks. Who's the right person, if you know?"
        : vote.named
          ? `Was ${vote.named.name} the right person?`
          : "Do you know who to ask? Your team's next answer can say so.";
  return (
    <section className={s.vote} aria-label="Was this answer right?">
      <p ref={status} tabIndex={-1} className={s.voteLine}>
        {line}
      </p>
      <div className={s.row}>
        {said === "" && vote.named && (
          <>
            <button type="button" className="pill pill-ghost" disabled={busy} onClick={() => send("yes", "yes")}>
              Yes
            </button>
            <button type="button" className="pill pill-ghost" disabled={busy} onClick={() => send("no", vote.others.length ? "no" : "picked")}>
              No
            </button>
          </>
        )}
        {picking && vote.others.length > 0 && (
          <>
            <select className={s.pick} aria-label="The right person" value={right} onChange={(e) => setRight(e.target.value)}>
              <option value="">Pick a teammate</option>
              {vote.others.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
            <button type="button" className="pill pill-ghost" disabled={busy || !right} onClick={() => send("no", "picked", right)}>
              Send
            </button>
          </>
        )}
        {said !== "" && (
          <button type="button" className={s.textButton} disabled={busy} onClick={() => send("undo", "")}>
            Undo
          </button>
        )}
      </div>
      {said === "" && (
        <p className={s.dim}>
          Teammates don&apos;t see that you said it. We keep who you pick and the topic, not your question.{" "}
          <a className="link" href={PRIVACY}>
            Privacy
          </a>
        </p>
      )}
      {error && (
        <p className={s.error} role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

function RequestsTab({ id, requests, onAnswered }: { id: string; requests: Requests; onAnswered: () => Promise<void> }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [said, setSaid] = useState("");

  const answer = async (rid: string, choice: string, who: string) => {
    setBusy(rid);
    setError("");
    try {
      await call("POST", `/api/teams/${id}/requests/${rid}`, { choice });
      setSaid(
        choice === "always"
          ? `You always allow ${who} now. They see the quote, and their agent quotes your commits from now on.`
          : choice === "once"
            ? `You allowed it once. ${who} sees that one quote; next time their agent asks again.`
            : `You said no. ${who} sees that you declined, and nothing was shared.`,
      );
      await onAnswered();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className={s.stackWide}>
      <section className={s.stack}>
        <h2 className={s.h2}>Waiting on you</h2>
        {said && <p className={s.dim}>{said}</p>}
        {error && (
          <p className={s.error} role="alert">
            {error}
          </p>
        )}
        {requests.for_you.length === 0 && !said && <p className={s.dim}>Nothing right now.</p>}
        {requests.for_you.map((r) => (
          <div key={r.id} className={s.card}>
            <p>
              <strong>{r.from.name}</strong> asked &ldquo;{r.question}&rdquo; Their agent would like to share this from your{" "}
              <span className={s.path}>{r.path}</span>:
            </p>
            <blockquote className={s.held}>&ldquo;{r.quote}&rdquo;</blockquote>
            <div className={s.row}>
              {r.choices.map((c, i) => (
                <button
                  key={c.id}
                  type="button"
                  className={`pill ${i === 0 ? "pill-primary" : "pill-ghost"}`}
                  disabled={busy === r.id}
                  onClick={() => answer(r.id, c.id, r.from.name)}
                >
                  {c.label}
                </button>
              ))}
            </div>
            <p className={s.mono}>Always allow lets {r.from.name}&apos;s agent quote your commits from now on. You can take it back under Your agent.</p>
          </div>
        ))}
      </section>
      <section className={s.stack}>
        <h2 className={s.h2}>What you asked for</h2>
        {requests.yours.length === 0 && <p className={s.dim}>Nothing yet. When a teammate asks first, what you asked shows up here.</p>}
        <ul className={s.list}>
          {requests.yours.map((r) => (
            <li key={r.id} className={s.line}>
              <span className={s.lineMain}>
                <span className={s.strong}>&ldquo;{r.question}&rdquo;</span>
                <span className={s.dim}>to {r.to.name}</span>
                {r.quote && <span className={s.quoteSmall}>&ldquo;{r.quote}&rdquo;</span>}
              </span>
              <span className={s.badge} data-status={r.status}>
                {r.status === "pending" ? "Waiting" : r.status === "allowed" ? "Allowed" : "Declined"}
              </span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function People({
  id,
  info,
  me,
  onChange,
  onLeft,
}: {
  id: string;
  info: TeamInfo;
  me: Me;
  onChange: () => Promise<void>;
  onLeft: () => Promise<void>;
}) {
  const [repo, setRepo] = useState("");
  const [invite, setInvite] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const owner = info.you === "owner";

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try {
      await fn();
      await onChange();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={s.stack}>
      {error && (
        <p className={s.error} role="alert">
          {error}
        </p>
      )}
      <div className={s.split}>
        <section className={s.stackTight}>
          <h2 className={s.h2}>People</h2>
          <ul className={s.list}>
            {info.members.map((m) => (
              <li key={m.id} className={s.line}>
                <span>
                  {m.name}
                  {m.id === me.user.id ? " (you)" : ""}
                </span>
                <span className={s.mono}>
                  {m.commits !== undefined && `${m.commits} commit${m.commits === 1 ? "" : "s"} · `}
                  {m.role}
                </span>
              </li>
            ))}
          </ul>
          {info.right_so_far && (
            <p className={s.dim}>
              WhoKnows named the right person first {info.right_so_far.right} of {info.right_so_far.votes} times, by what your team said.
            </p>
          )}
          {owner && (
            <button
              type="button"
              className="pill pill-ghost"
              disabled={busy}
              onClick={() =>
                act(async () => {
                  const r = await call<{ code: string }>("POST", `/api/teams/${id}/invites`);
                  setInvite(`${location.origin}${BASE}/app/?join=${encodeURIComponent(r.code)}`);
                })
              }
            >
              Make an invite link
            </button>
          )}
          {invite && <p className={`${s.mono} ${s.wrap}`}>{invite} · works for 7 days</p>}
        </section>
        <section className={s.stackTight}>
          <h2 className={s.h2}>Connected repos</h2>
          <ul className={s.list}>
            {info.connections.map((c) => (
              <li key={c.id} className={s.line}>
                <span className={s.stackTight}>
                  <span className={s.path}>{c.ref}</span>
                  {c.kind === "github-app" && <span className={s.mono}>private · through the GitHub App · read-only</span>}
                  {c.state === "reading" && <span className={s.mono}>reading it for the first time…</span>}
                  {c.error && <span className={s.dim}>{c.state === "error" ? "Couldn't read it" : "Couldn't check for new commits"}: {c.error}.</span>}
                </span>
                {(owner || c.added_by === me.user.id) && (
                  <button type="button" className={s.textButton} disabled={busy} onClick={() => act(() => call("DELETE", `/api/teams/${id}/connections/${c.id}`))}>
                    Disconnect
                  </button>
                )}
              </li>
            ))}
          </ul>
          <form
            className={s.stackTight}
            onSubmit={(e) => {
              e.preventDefault();
              act(async () => {
                await call("POST", `/api/teams/${id}/connections`, { repo });
                setRepo("");
              });
            }}
          >
            <label htmlFor="repo" className={s.label}>
              Connect a public GitHub repo
            </label>
            <div className={s.row}>
              <input id="repo" className={s.field} placeholder="owner/name" value={repo} onChange={(e) => setRepo(e.target.value)} />
              <button type="submit" className="pill pill-primary" disabled={busy || !repo.trim()}>
                Connect
              </button>
            </div>
          </form>
        </section>
        {info.private_repos && <PrivateRepos id={id} info={info} owner={owner} onChange={onChange} />}
      </div>
      <button
        type="button"
        className={s.textButton}
        disabled={busy}
        onClick={async () => {
          // Members come in the order they joined, which is how a team its only owner leaves is passed on.
          const others = info.members.filter((m) => m.id !== me.user.id);
          const heir = owner && !others.some((m) => m.role === "owner") ? others[0] : undefined;
          const then = !others.length
            ? " You're the last one on it, so the team is deleted."
            : heir
              ? ` ${heir.name} becomes its owner.`
              : "";
          if (!confirm(`Leave ${info.team.name}?${then}`)) return;
          try {
            await call("POST", `/api/teams/${id}/leave`);
            await onLeft();
          } catch (e) {
            setError(message(e));
          }
        }}
      >
        Leave this team
      </button>
    </div>
  );
}

// Private repos come through WhoKnows' GitHub App: the owner installs it on GitHub for just the repos they pick,
// comes back here, and connects one. The app can only read them.
function PrivateRepos({ id, info, owner, onChange }: { id: string; info: TeamInfo; owner: boolean; onChange: () => Promise<void> }) {
  const [repos, setRepos] = useState<string[] | null>(null);
  const [pick, setPick] = useState("");
  const [state, setState] = useState<"" | "going" | "connecting" | "done">("");
  const [error, setError] = useState("");
  const installed = (info.installations ?? []).map((i) => i.account);

  useEffect(() => {
    if (!owner || installed.length === 0) return;
    call<{ repos: string[] }>("GET", `/api/teams/${id}/github/repos`)
      .then((r) => {
        setRepos(r.repos);
        setPick(r.repos[0] ?? "");
      })
      .catch((e) => setError(message(e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, owner, installed.join()]);

  const install = async () => {
    setState("going");
    setError("");
    try {
      const r = await call<{ url: string }>("POST", `/api/teams/${id}/github/install`);
      location.assign(r.url); // to GitHub; it sends you back here
    } catch (e) {
      setError(message(e));
      setState("");
    }
  };

  return (
    <section className={s.stackTight}>
      <h2 className={s.h2}>Private repos</h2>
      {!owner ? (
        <p className={s.dim}>Only the team&apos;s owners can connect private repos.</p>
      ) : (
        <>
          {repos && repos.length > 0 && (
            <form
              className={s.stackTight}
              onSubmit={async (e) => {
                e.preventDefault();
                setState("connecting");
                setError("");
                try {
                  await call("POST", `/api/teams/${id}/connections`, { repo: pick });
                  setRepos(repos.filter((r) => r !== pick));
                  setPick(repos.find((r) => r !== pick) ?? "");
                  setState("done");
                  await onChange();
                } catch (err) {
                  setError(message(err));
                  setState("");
                }
              }}
            >
              <label htmlFor="private-repo" className={s.label}>
                Installed on {installed.join(", ")}. Which repo should the agents know?
              </label>
              <div className={s.row}>
                <select id="private-repo" className={s.field} value={pick} onChange={(e) => setPick(e.target.value)}>
                  {repos.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
                <button type="submit" className="pill pill-primary" disabled={!pick || state === "connecting"}>
                  Connect
                </button>
              </div>
            </form>
          )}
          {state === "done" && <p className={s.dim}>Connected. The agents learn from it the next time someone asks.</p>}
          <p className={s.dim}>
            {installed.length
              ? "To add more, or take some away, change which repos the app has on GitHub. Uninstalling it takes them all away."
              : "Install the WhoKnows GitHub App on the account or organization that owns them, and pick only the repos you want. It can read their code and commit messages, nothing else, and never change them."}
          </p>
          <button type="button" className="pill pill-ghost" disabled={state === "going"} onClick={install} style={{ alignSelf: "flex-start" }}>
            {installed.length ? "Add repos on GitHub" : "Connect private repos"}
          </button>
        </>
      )}
      {error && (
        <p className={s.error} role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

// How much your agent has to go on. A 0 is something to fix, so it says how.
function Known({ info, me }: { info: TeamInfo; me: Me }) {
  const commits = info.members.find((m) => m.id === me.user.id)?.commits;
  if (info.connections.length === 0 || commits === undefined) return null;
  const repos = info.connections.filter((c) => c.state === "ready").map((c) => c.ref);
  const where = repos.length === 1 ? repos[0] : `your team's ${repos.length} repos`;
  const github = me.user.identities.some((i) => i.provider === "github");
  return (
    <section className={s.stackTight}>
      <h2 className={s.h2}>What your agent knows</h2>
      {commits > 0 ? (
        <p>
          {commits} of your commit{commits === 1 ? "" : "s"} from the last two years, in {where}.
        </p>
      ) : (
        <>
          <p>We found no commits by you in {where}, so your agent only knows your notes.</p>
          <p className={s.dim}>
            {github
              ? "If you've committed there, it was with an email GitHub doesn't know is yours. Add that email to your GitHub account and your commits show up here within a few hours."
              : "Commits are matched to you by GitHub username or email. Add your GitHub sign-in under Your account and they show up here."}
          </p>
        </>
      )}
    </section>
  );
}

function SharingTab({ id, known }: { id: string; known: React.ReactNode }) {
  const [sharing, setSharing] = useState<Sharing | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    call<Sharing>("GET", `/api/teams/${id}/sharing`)
      .then(setSharing)
      .catch((e) => setError(message(e)));
  }, [id]);

  const save = async (fn: () => Promise<Sharing>) => {
    setError("");
    try {
      setSharing(await fn());
    } catch (e) {
      setError(message(e));
    }
  };

  if (!sharing) return error ? <p className={s.error}>{error}</p> : <p className={s.quiet}>Loading…</p>;

  const modes: ["share" | "ask", string, string][] = [
    ["share", "Share on its own", "Your agent quotes your commit messages, files and notes to teammates without asking. Nobody pings you."],
    ["ask", "Ask me first", "Teammates still see that you know, but your words wait for your yes. You get a request with Always allow, Allow once and Deny."],
  ];

  return (
    <div className={`${s.stackWide} ${s.narrowLeft}`}>
      {error && (
        <p className={s.error} role="alert">
          {error}
        </p>
      )}
      {known}
      <NotesForm id={id} />
      <BusyForm />
      <EmailToggle />
      <fieldset className={s.fieldset}>
        <legend className={s.h2Plain}>When a teammate&apos;s agent wants to quote your commits, files and notes</legend>
        {modes.map(([key, title, text]) => (
          <label key={key} className={s.mode} data-on={sharing.default === key || undefined}>
            <input
              type="radio"
              name="mode"
              checked={sharing.default === key}
              onChange={() => save(() => call<Sharing>("POST", `/api/teams/${id}/sharing`, { default: key }))}
            />
            <span className={s.stackTight}>
              <span className={s.strong}>{title}</span>
              <span className={s.dim}>{text}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <section className={s.stackTight}>
        <h2 className={s.h2}>Always allowed</h2>
        {sharing.always.length === 0 ? (
          <p className={s.dim}>Nobody yet. Pick Always allow on a request and they show up here.</p>
        ) : (
          <ul className={s.list}>
            {sharing.always.map((a) => (
              <li key={a.id} className={s.line}>
                <span>{a.name}</span>
                <button type="button" className={s.textButton} onClick={() => save(() => call<Sharing>("DELETE", `/api/teams/${id}/sharing/${a.id}`))}>
                  Remove
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

// What you tell your own agent: it's found by these words and quotes them, under the same rules as your commits.
function NotesForm({ id }: { id: string }) {
  const [notes, setNotes] = useState<Notes | null>(null);
  const [text, setText] = useState("");
  const [state, setState] = useState<"" | "saving" | "saved">("");
  const [error, setError] = useState("");

  useEffect(() => {
    call<Notes>("GET", `/api/teams/${id}/notes`)
      .then((n) => {
        setNotes(n);
        setText(n.text);
      })
      .catch((e) => setError(message(e)));
  }, [id]);

  if (!notes) return error ? <p className={s.error}>{error}</p> : null;
  const changed = text.trim() !== notes.text;

  return (
    <form
      className={s.stackTight}
      onSubmit={async (e) => {
        e.preventDefault();
        setState("saving");
        setError("");
        try {
          const n = await call<Notes>("POST", `/api/teams/${id}/notes`, { text });
          setNotes(n);
          setText(n.text);
          setState("saved");
        } catch (err) {
          setError(message(err));
          setState("");
        }
      }}
    >
      <label htmlFor="notes" className={s.h2Plain}>
        Notes for your agent
      </label>
      <p className={s.dim}>
        What you own, what to ask you about, when you&apos;re away. Teammates&apos; agents find you by these words and can quote them, under the
        rules below.
      </p>
      <textarea
        id="notes"
        className={s.notes}
        rows={6}
        maxLength={notes.max}
        placeholder={"I own billing and refunds. Ask me about the Stripe webhooks.\nOn leave until Jan 5."}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          setState("");
        }}
      />
      {error && (
        <p className={s.error} role="alert">
          {error}
        </p>
      )}
      <div className={s.row}>
        <button type="submit" className="pill pill-primary" disabled={!changed || state === "saving"}>
          {state === "saving" ? "Saving…" : "Save notes"}
        </button>
        <span className={s.mono} aria-live="polite">
          {state === "saved" ? "Saved. Your agent uses them from the next question." : `${text.length} / ${notes.max}`}
        </span>
      </div>
    </form>
  );
}

type Busy = { quiet: { from: string; to: string; tz: string } | null; busy_until: number | null; until?: number | null };

/** A time as this browser shows it: "3:12 PM". Seconds since 1970, like the API sends. */
function clock(seconds: number) {
  return new Date(seconds * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

// Requests wait while you're busy, then come together in one message. The setting covers all your teams.
function BusyForm() {
  const [busy, setBusy] = useState<Busy | null>(null);
  const [from, setFrom] = useState("18:00");
  const [to, setTo] = useState("09:00");
  const [error, setError] = useState("");
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

  useEffect(() => {
    call<Busy>("GET", "/api/me/busy")
      .then((b) => {
        setBusy(b);
        if (b.quiet) {
          setFrom(b.quiet.from);
          setTo(b.quiet.to);
        }
      })
      .catch((e) => setError(message(e)));
  }, []);

  const save = async (body: object) => {
    setError("");
    try {
      const b = await call<Busy>("POST", "/api/me/busy", body);
      setBusy(b);
      window.dispatchEvent(new CustomEvent("wk-busy", { detail: b.until ?? null }));
      return true;
    } catch (e) {
      setError(message(e));
      return false;
    }
  };
  // Minutes left in today, in this browser's time, for "Rest of today".
  const restOfDay = () => {
    const now = new Date();
    return Math.max(1, Math.ceil((new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1).getTime() - now.getTime()) / 60000));
  };

  if (!busy) return error ? <p className={s.error}>{error}</p> : null;
  return (
    <section className={s.stackTight}>
      <h2 className={s.h2}>When you&apos;re busy</h2>
      <p className={s.dim}>Requests for you wait, then come together in one message when you&apos;re free. Nothing is shared while they wait.</p>
      {busy.busy_until ? (
        <div className={s.line}>
          <span className={s.strong}>Busy until {clock(busy.busy_until)}</span>
          <button type="button" className="pill pill-ghost" onClick={() => save({ minutes: 0 })}>
            I&apos;m free now
          </button>
        </div>
      ) : (
        <div className={s.row}>
          {(
            [
              ["30 min", 30],
              ["1 hour", 60],
              ["2 hours", 120],
              ["Rest of today", 0],
            ] as [string, number][]
          ).map(([label, minutes]) => (
            <button key={label} type="button" className="pill pill-ghost" onClick={() => save({ minutes: minutes || restOfDay() })}>
              {label}
            </button>
          ))}
        </div>
      )}
      <label className={s.check}>
        <input
          type="checkbox"
          checked={!!busy.quiet}
          onChange={(e) => {
            const quiet = e.target.checked ? { from, to, tz } : null;
            setBusy({ ...busy, quiet }); // flips at once; save puts back what the server says
            save({ quiet }).then((ok) => ok || setBusy(busy));
          }}
        />
        <span className={s.stackTight}>
          <span className={s.strong}>Quiet hours, every day</span>
          <span className={s.dim}>Hold requests during these hours ({busy.quiet?.tz ?? tz}).</span>
        </span>
      </label>
      {busy.quiet && (
        <div className={s.row}>
          <label className={s.stackTight}>
            <span className={s.mono}>From</span>
            <input className={`${s.field} ${s.time}`} type="time" value={from} onChange={(e) => setFrom(e.target.value)} onBlur={() => save({ quiet: { from, to, tz } })} />
          </label>
          <label className={s.stackTight}>
            <span className={s.mono}>To</span>
            <input className={`${s.field} ${s.time}`} type="time" value={to} onChange={(e) => setTo(e.target.value)} onBlur={() => save({ quiet: { from, to, tz } })} />
          </label>
        </div>
      )}
      {error && (
        <p className={s.error} role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

// One email per request waiting on you, with the three choices as links. The setting covers all your teams.
function EmailToggle() {
  const [pref, setPref] = useState<{ requests: boolean; address: string | null } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    call<{ requests: boolean; address: string | null }>("GET", "/api/me/email")
      .then(setPref)
      .catch((e) => setError(message(e)));
  }, []);

  if (!pref) return error ? <p className={s.error}>{error}</p> : null;
  return (
    <section className={s.stackTight}>
      <h2 className={s.h2}>Email</h2>
      {pref.address ? (
        <label className={s.check}>
          <input
            type="checkbox"
            checked={pref.requests}
            onChange={async (e) => {
              const on = e.target.checked;
              setError("");
              setPref({ ...pref, requests: on }); // flips at once; put back if the server says no
              try {
                setPref(await call("POST", "/api/me/email", { requests: on }));
              } catch (err) {
                setPref({ ...pref, requests: !on });
                setError(message(err));
              }
            }}
          />
          <span className={s.stackTight}>
            <span className={s.strong}>Email me when a request is waiting on me</span>
            <span className={s.dim}>
              Sent to {pref.address}, with Always allow, Allow once and Deny as links. For all your teams.
            </span>
          </span>
        </label>
      ) : (
        <p className={s.dim}>Your sign-in didn&apos;t give us an email address, so requests only show up here and on the bell.</p>
      )}
      {error && (
        <p className={s.error} role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

// AI apps (Claude and others) the person let use WhoKnows through MCP. Disconnecting ends their access at once.
type AiApp = { id: string; name: string; since: number };

function AiApps() {
  const [apps, setApps] = useState<{ apps: AiApp[]; mcp: string } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    call<{ apps: AiApp[]; mcp: string }>("GET", "/api/me/ai-apps")
      .then(setApps)
      .catch((e) => setError(message(e)));
  }, []);

  if (!apps) return error ? <p className={s.error}>{error}</p> : null;
  return (
    <section className={s.stackTight}>
      <h2 className={s.h2}>AI apps you&apos;ve connected</h2>
      {apps.apps.length === 0 ? (
        <p className={s.dim}>
          None. Add WhoKnows to an AI app with this address: <span className={`${s.mono} ${s.wrap}`}>{apps.mcp}</span>
        </p>
      ) : (
        <ul className={s.list}>
          {apps.apps.map((a) => (
            <li key={a.id} className={s.line}>
              <span className={s.lineMain}>
                <span className={s.strong}>{a.name}</span>
                <span className={s.mono}>
                  Connected {new Date(a.since * 1000).toLocaleDateString()} · ask, see your teams and requests
                </span>
              </span>
              <button
                type="button"
                className={s.textButton}
                onClick={async () => {
                  setError("");
                  try {
                    setApps({ ...apps, ...(await call<{ apps: AiApp[] }>("DELETE", `/api/me/ai-apps/${a.id}`)) });
                  } catch (e) {
                    setError(message(e));
                  }
                }}
              >
                Disconnect
              </button>
            </li>
          ))}
        </ul>
      )}
      {error && (
        <p className={s.error} role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

// ----------------------------------------------------------------- your account

const PROVIDERS: Record<string, string> = { github: "GitHub", google: "Google", microsoft: "Microsoft", slack: "Slack", msteams: "Microsoft Teams" };
const WEB = ["github", "google", "microsoft"];
const CONFIRM = "delete my account";

function Account({
  me,
  linkToken,
  onLinkDone,
  onChange,
  onBack,
  onDeleted,
}: {
  me: Me;
  linkToken: string | null;
  onLinkDone: () => void;
  onChange: () => Promise<void>;
  onBack: () => void;
  onDeleted: () => void;
}) {
  const [preview, setPreview] = useState<{ name: string; workspace: string; app?: string } | null>(null);
  const [typed, setTyped] = useState("");
  const [said, setSaid] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!linkToken) return;
    call<{ name: string; workspace: string; app?: string }>("GET", `/api/me/link?token=${encodeURIComponent(linkToken)}`)
      .then(setPreview)
      .catch((e) => {
        setError(message(e));
        onLinkDone();
      });
  }, [linkToken, onLinkDone]);

  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true);
    setError("");
    try {
      await fn();
      setSaid(done);
      await onChange();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  const app = preview?.app ?? "Slack";
  const teams = app === "Microsoft Teams";
  const ids = me.user.identities;
  const web = ids.filter((i) => WEB.includes(i.provider)).length;
  const hasSlack = ids.some((i) => i.provider === "slack");
  const detail = (i: Identity) =>
    i.provider === "slack"
      ? "Requests for you come as Slack DMs"
      : i.provider === "msteams"
        ? "Requests for you come in Teams"
        : [i.login, i.email].filter(Boolean).join(" · ") || "Signed in";

  return (
    <div className={`${s.page} ${s.narrowLeft}`}>
      <div className={s.heading}>
        <button type="button" className={s.back} onClick={onBack}>
          ← Your teams
        </button>
        <h1 className={s.title}>Your account</h1>
      </div>
      {error && (
        <p className={s.error} role="alert">
          {error}
        </p>
      )}

      {linkToken && preview && (
        <div className={s.confirm}>
          <span className={s.kick}>{teams ? "From link in Teams" : "From /whoknows link"}</span>
          <p className={s.confirmTitle}>
            Link the {app} account{" "}
            <span className={s.mark2}>
              {preview.name} {teams ? "at" : "in"} {preview.workspace}
            </span>{" "}
            to this account?
          </p>
          <p className={s.dim}>
            Its teams, notes and requests move here, and requests for you come {teams ? "in Teams" : "as Slack DMs"}. Only say yes if that{" "}
            {app} account is yours: if someone sent you this link, theirs would act as you.
          </p>
          <div className={s.row}>
            <button
              type="button"
              className="pill pill-primary"
              disabled={busy}
              onClick={() =>
                act(async () => {
                  await call("POST", "/api/me/link", { token: linkToken });
                  onLinkDone();
                }, `Linked. ${preview.workspace} is now one of your teams.`)
              }
            >
              Link it
            </button>
            <button type="button" className="pill pill-ghost" disabled={busy} onClick={onLinkDone}>
              Not mine
            </button>
          </div>
        </div>
      )}

      <section className={s.stackTight}>
        <h2 className={s.h2}>How you sign in</h2>
        <ul className={s.list}>
          {ids.map((i) => {
            const only = WEB.includes(i.provider) && web <= 1;
            return (
              <li key={i.provider} className={s.line}>
                <span className={s.lineMain}>
                  <span className={s.strong}>{PROVIDERS[i.provider] ?? i.provider}</span>
                  <span className={s.mono}>{detail(i)}</span>
                </span>
                {only ? (
                  <span className={s.mono}>your only web sign-in</span>
                ) : (
                  <button
                    type="button"
                    className={s.textButton}
                    disabled={busy}
                    onClick={() =>
                      act(
                        () => call("DELETE", `/api/me/identities/${i.provider}`),
                        i.provider === "slack"
                          ? "Unlinked. Your teams stay here; using /whoknows in Slack again starts a separate account."
                          : i.provider === "msteams"
                            ? "Unlinked. Your teams stay here; writing to WhoKnows in Teams again starts a separate account."
                            : "Unlinked.",
                      )
                    }
                  >
                    Unlink
                  </button>
                )}
              </li>
            );
          })}
        </ul>
        {!hasSlack && !linkToken && (
          <p className={s.dim}>
            Use WhoKnows in Slack too? Type <span className={s.path}>/whoknows link</span> there, and open the link it gives you.
          </p>
        )}
        {said && (
          <p className={s.dim} aria-live="polite">
            {said}
          </p>
        )}
      </section>

      <AiApps />

      <form
        className={s.stackTight}
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError("");
          try {
            await call("DELETE", "/api/me", { confirm: typed });
            onDeleted();
          } catch (err) {
            setError(message(err));
            setBusy(false);
          }
        }}
      >
        <h2 className={s.h2}>Delete your account</h2>
        <p className={s.dim}>
          This deletes your notes, sharing rules and requests, your sign-ins, and your place on every team. A team only you are on is
          deleted too. A team you alone own passes to whoever joined it first after you. Repos you connected stay with the team. It
          can&apos;t be undone.
        </p>
        <label htmlFor="confirm-delete" className={s.label}>
          Type <span className={s.path}>{CONFIRM}</span> to confirm
        </label>
        <div className={s.row}>
          <input
            id="confirm-delete"
            className={s.field}
            autoComplete="off"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
          />
          <button type="submit" className={`pill ${s.danger}`} disabled={busy || typed.trim().toLowerCase() !== CONFIRM}>
            Delete my account
          </button>
        </div>
      </form>
    </div>
  );
}
