"use client";

import { useLayoutEffect, useRef } from "react";
import { FileText, Lock, BellOff } from "lucide-react";
import type { Source } from "./SourceSheet";
import { gsap, reduced } from "@/lib/motion";
import type { Held, PhoneMsg } from "@/lib/night";
import type { Pending, Person } from "@/lib/types";
import s from "./Mission.module.css";

function wakeTime(p: Person, t: number) {
  const now = t % 1440;
  for (const [a, b] of p.sleep) {
    const [ah, am] = a.split(":").map(Number);
    const [bh, bm] = b.split(":").map(Number);
    const st = ah * 60 + am;
    const en = bh * 60 + bm;
    const inside = st <= en ? now >= st && now < en : now >= st || now < en;
    if (inside) {
      const h = bh % 12 || 12;
      return `${h}:${String(bm).padStart(2, "0")} ${bh < 12 ? "AM" : "PM"}`;
    }
  }
  return null;
}

// The status bar's icons: signal, Wi-Fi and battery, drawn generic (no phone maker's look).
function StatusIcons() {
  return (
    <span className={s.statusIcons} aria-hidden="true">
      <svg width="18" height="12" viewBox="0 0 18 12">
        <rect x="0" y="8" width="3" height="4" rx="1" fill="currentColor" />
        <rect x="5" y="5.5" width="3" height="6.5" rx="1" fill="currentColor" />
        <rect x="10" y="3" width="3" height="9" rx="1" fill="currentColor" />
        <rect x="15" y="0" width="3" height="12" rx="1" fill="currentColor" />
      </svg>
      <svg width="16" height="12" viewBox="0 0 16 12">
        <path d="M8 11.5 5.6 9a3.4 3.4 0 0 1 4.8 0Z" fill="currentColor" />
        <path d="M3.5 6.9a6.4 6.4 0 0 1 9 0M1 4.3a10 10 0 0 1 14 0" stroke="currentColor" strokeWidth="1.8" fill="none" strokeLinecap="round" />
      </svg>
      <svg width="27" height="13" viewBox="0 0 27 13">
        <rect x=".5" y=".5" width="22" height="12" rx="3.5" fill="none" stroke="currentColor" opacity=".4" />
        <rect x="2" y="2" width="16" height="9" rx="2" fill="currentColor" />
        <path d="M24.5 4.5v4c.9-.3 1.5-1.1 1.5-2s-.6-1.7-1.5-2Z" fill="currentColor" opacity=".4" />
      </svg>
    </span>
  );
}

// "- Omar's docs/payments-api.md: \"...\"" lines in an agent's answer are exact quotes from a teammate's file.
const QUOTE = /^- (\w+)'s (\S+): "(.*)"$/;

function AgentText({ text, onSource }: { text: string; onSource?: (src: Source) => void }) {
  const lines = text.split("\n");
  if (!lines.some((l) => QUOTE.test(l))) return <p>{text}</p>;
  return (
    <>
      {lines.map((l, i) => {
        const m = l.match(QUOTE);
        if (!m) return l.trim() ? <p key={i}>{l}</p> : null;
        const [, name, path, quote] = m;
        return (
          <figure key={i} className={s.quote}>
            <blockquote>{quote}</blockquote>
            <figcaption>
              <button
                type="button"
                className={s.sourceChip}
                onClick={(e) => onSource?.({ person: name.toLowerCase(), name, path, quote, from: e.currentTarget.getBoundingClientRect() })}
              >
                <FileText size={12} strokeWidth={1.75} aria-hidden="true" />
                {name}&apos;s {path}
              </button>
            </figcaption>
          </figure>
        );
      })}
    </>
  );
}

function Diff({ text }: { text: string }) {
  const lines = text.split("\n").filter((l) => !/^(---|\+\+\+|@@)/.test(l));
  return (
    <pre className={s.diff}>
      {lines.map((l, i) => (
        <span key={i} data-sign={l[0] === "+" || l[0] === "-" ? l[0] : undefined}>
          {l}
          {"\n"}
        </span>
      ))}
    </pre>
  );
}

export default function Phone({
  person,
  msgs,
  awake,
  seat,
  held,
  time,
  t,
  pending,
  busy,
  delay,
  onAnswer,
  children,
  pinged,
  onSource,
}: {
  person: Person;
  msgs: PhoneMsg[];
  awake: boolean;
  seat: boolean;
  held: Held[];
  time: string;
  t: number;
  pending: Pending[];
  busy: boolean;
  delay: number;
  onAnswer: (key: string, value: string) => void;
  children?: React.ReactNode;
  pinged: boolean;
  onSource?: (src: Source) => void;
}) {
  const feed = useRef<HTMLDivElement>(null);
  const seen = useRef(new Set<string>());
  const first = person.name.split(" ")[0];
  const until = wakeTime(person, t);

  // New bubbles rise in. The person's own words appear at once; the agent's answer lands after the
  // messages it depended on have crossed the network (cause, then effect).
  useLayoutEffect(() => {
    const el = feed.current;
    if (!el) return;
    const fresh = [...el.querySelectorAll<HTMLElement>("[data-msg]")].filter((n) => !seen.current.has(n.dataset.msg!));
    fresh.forEach((n) => seen.current.add(n.dataset.msg!));
    if (!fresh.length) return;
    const scroll = () => el.scrollTo({ top: el.scrollHeight, behavior: reduced() ? "auto" : "smooth" });
    if (reduced()) {
      scroll();
      return;
    }
    fresh.forEach((n) => {
      const late = n.dataset.from !== "person";
      gsap.fromTo(
        n,
        { opacity: 0, y: 10, scale: 0.985 },
        { opacity: 1, y: 0, scale: 1, duration: 0.32, ease: "power3.out", delay: late ? delay / 1000 : 0, onStart: scroll },
      );
    });
  }, [msgs, delay]);

  const pendingByQid = new Map(pending.map((p) => [p.qid, p]));

  return (
    // The device is only the hardware around the screen (frame, buttons, camera, status bar, home bar);
    // everything the demo reads and drives stays on .phone, the screen.
    <div className={s.device} data-dark={!awake || undefined}>
      <div className={s.phone} data-seat={seat || undefined} data-pinged={pinged || undefined} aria-label={`${first}'s phone`}>
        <div className={s.status} aria-hidden="true">
          <span className="num">{time.replace(/\s?[AP]M$/, "")}</span>
          <i className={s.island} />
          <StatusIcons />
        </div>
        <div className={s.phoneTop}>
          <span className={s.phoneName}>{first}</span>
          <span className={s.phoneState} data-awake={awake || undefined}>
            {awake ? "Free" : <><BellOff size={12} strokeWidth={1.75} aria-hidden="true" /> Busy</>}
          </span>
        </div>

        <div className={s.feed} ref={feed} aria-live={seat ? "polite" : "off"}>
          {msgs.length === 0 && (
            <p className={s.empty}>{seat ? "Your agent is listening." : `Nothing for ${first} yet.`}</p>
          )}
          {msgs.map((m) => {
            const q = m.qid ? pendingByQid.get(m.qid) : undefined;
            return (
              <div key={m.id} data-msg={m.id} data-from={m.from} className={s.msg} data-ping={m.ping || undefined}>
                {m.from === "note" ? (
                  <p className={s.note}>{m.text}</p>
                ) : (
                  <div className={m.from === "person" ? s.bubblePerson : s.bubbleAgent}>
                    {m.from === "agent" && q && (
                      <span className={s.needs}>
                        <i aria-hidden="true" /> Needs you
                      </span>
                    )}
                    {m.from === "agent" ? <AgentText text={m.text} onSource={onSource} /> : <p>{m.text}</p>}
                    {m.diffs &&
                      Object.entries(m.diffs).map(([who, d]) => (
                        <div key={who} className={s.diffWrap}>
                          <span className={s.diffWho}>{who === "nina" || who === "theo" ? `${who[0].toUpperCase()}${who.slice(1)}'s change` : who}</span>
                          <Diff text={d} />
                        </div>
                      ))}
                    {m.card?.diff && !m.diffs && <Diff text={m.card.diff} />}
                    {m.options && (
                      <div className={s.options}>
                        {m.options.map((o) =>
                          m.answered ? (
                            <span key={o.value} className={s.option} data-chosen={m.answered === o.label || undefined} aria-disabled="true">
                              {o.label}
                            </span>
                          ) : (
                            <button
                              key={o.value}
                              type="button"
                              className={s.option}
                              disabled={!q || busy}
                              onClick={() => q && onAnswer(q.key, o.value)}
                            >
                              {o.label}
                            </button>
                          ),
                        )}
                      </div>
                    )}
                  </div>
                )}
                {m.from !== "note" && <span className={s.msgTime}>{m.from === "person" ? first : `${first}'s agent`}, {m.time}</span>}
              </div>
            );
          })}
        </div>

        {children}

        {!awake && (
          <div className={s.lock}>
            <span className={s.lockTime}>{time}</span>
            <span className={s.lockLine}>
              <BellOff size={14} strokeWidth={1.75} aria-hidden="true" /> Busy{until ? ` until ${until}` : ""}
            </span>
            <span className={s.lockSub}>Do not disturb. Nothing gets through.</span>
            {held.length > 0 && (
              <div className={s.heldStack}>
                <span className={s.heldTitle}>Waiting until they&apos;re free</span>
                {held.map((h, i) => (
                  <div key={i} className={s.heldItem}>
                    <Lock size={12} strokeWidth={1.75} aria-hidden="true" />
                    <span>
                      {h.from[0].toUpperCase() + h.from.slice(1)}: {h.what}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
        <i className={s.homeBar} aria-hidden="true" />
      </div>
    </div>
  );
}
