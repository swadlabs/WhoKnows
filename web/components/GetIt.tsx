"use client";

import { useEffect, useRef, useState } from "react";
import { API, APP, APP_LIVE, DOCS, PRIVACY, RELEASED, RELEASES, REPO, SELF_HOST, SLACK_INSTALL, SLACK_LIVE, VIDEO } from "@/lib/links";
import s from "./Sections.module.css";

/** A command with a Copy button. The text stays selectable for anyone who would rather select it. */
function Command({ lines }: { lines: string[] }) {
  const [copied, setCopied] = useState(false);
  const text = lines.join("\n");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      /* no clipboard here: the text is still selectable */
    }
  };
  return (
    <div className={s.command}>
      <pre>
        <code>
          {lines.map((l) => (
            <span key={l} className={s.cmdLine}>
              {l}
            </span>
          ))}
        </code>
      </pre>
      <div className={s.cmdBar}>
        <button type="button" className={s.copy} onClick={copy} aria-label="Copy the commands">
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <span className="sr-only" aria-live="polite">
        {copied ? "Copied to the clipboard" : ""}
      </span>
    </div>
  );
}

/** Get started: on the web, in Slack, in Claude, or on your own machine. Each card says only what works today. */
export default function GetIt() {
  const root = useRef<HTMLElement>(null);

  // Knock once as this section comes into view, so the server is warm by the time someone presses Add to Slack.
  // The answer is ignored, and nothing about the visitor is in it (the privacy page says so).
  useEffect(() => {
    if (!API || !root.current) return;
    const io = new IntersectionObserver(([e]) => {
      if (!e.isIntersecting) return;
      io.disconnect();
      fetch(`${API}/api/health`, { mode: "no-cors", cache: "no-store" }).catch(() => undefined);
    });
    io.observe(root.current);
    return () => io.disconnect();
  }, []);

  return (
    <section id="get" ref={root} className={s.section} data-tone="light" aria-labelledby="get-title">
      <div className={s.inner}>
        <div className="section-head">
          <h2 id="get-title" className="section-title">
            Get started
          </h2>
          <p className="section-lede">Free during the beta. Open source if you&apos;d rather run it yourself.</p>
        </div>

        <div className={s.ways} data-four={APP_LIVE || undefined}>
          {APP_LIVE && (
            <div className={s.way}>
              <p className={s.kick}>On the web</p>
              <p className={s.wayLine}>
                Sign in with GitHub, Google or Microsoft, make a team and connect a repo. Private repos work too, through our read-only GitHub App.
              </p>
              <a className="pill pill-primary" href={APP}>
                Start free
              </a>
            </div>
          )}
          <div className={s.way}>
            <p className={s.kick}>In Slack</p>
            {SLACK_LIVE ? (
              <>
                <p className={s.wayLine}>Ask from any channel, free during the beta:</p>
                <Command lines={["/whoknows who knows the upload retry?"]} />
                <a className="pill pill-primary" href={SLACK_INSTALL}>
                  Add to Slack
                </a>
                <p className={s.small}>It can&apos;t read your channels or messages. See what it keeps on the privacy page.</p>
              </>
            ) : (
              <>
                <p className={s.wayLine}>The Slack app is in testing. Watch the repo to hear when the beta opens.</p>
                <a className="pill pill-ghost" href={REPO} target="_blank" rel="noreferrer">
                  Watch on GitHub
                </a>
              </>
            )}
          </div>

          {APP_LIVE && (
            <div className={s.way}>
              <p className={s.kick}>In Claude</p>
              <p className={s.wayLine}>Add WhoKnows as a custom connector with this address, then ask in plain words. Disconnect it anytime under Your account.</p>
              <Command lines={[`${API}/mcp`]} />
            </div>
          )}
          <div className={s.way}>
            <p className={s.kick}>On your own machine</p>
            <p className={s.wayLine}>
              One container on your own server, so your code and questions stay there. Or point it at any git checkout and ask offline.
            </p>
            {/* Pull only: running it needs a secret and a volume, which the guide walks through. */}
            {RELEASED && <Command lines={["docker pull ghcr.io/swadlabs/whoknows"]} />}
            {RELEASED ? (
              <Command lines={["pipx install whoknows", 'whoknows repo ./your-repo "who knows the payments code?"']} />
            ) : (
              <Command
                lines={["git clone https://github.com/swadlabs/WhoKnows", "cd WhoKnows", 'python3 -m whoknows.repo ../your-repo "who knows the payments code?"']}
              />
            )}
            <a className="link" href={SELF_HOST} target="_blank" rel="noreferrer">
              Self-hosting guide
            </a>
          </div>
        </div>

        <nav className={s.linkRow} aria-label="More about WhoKnows">
          <a className="link" href={DOCS} target="_blank" rel="noreferrer">
            Docs
          </a>
          <a className="link" href={PRIVACY}>
            Privacy
          </a>
          <a className="link" href={REPO} target="_blank" rel="noreferrer">
            Source on GitHub
          </a>
          {RELEASED && (
            <a className="link" href={RELEASES} target="_blank" rel="noreferrer">
              Releases
            </a>
          )}
          <a className="link" href={VIDEO} target="_blank" rel="noreferrer">
            Demo video
          </a>
        </nav>
      </div>
    </section>
  );
}
