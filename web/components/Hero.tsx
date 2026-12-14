"use client";

import { APP, APP_LIVE, HEADLINE } from "@/lib/links";
import { scrollToEl } from "@/lib/motion";
import s from "./Hero.module.css";

/**
 * The first screen: what WhoKnows does, the way in, and one real answer from the demo's team (Omar's own
 * docs/payments-api.md), so the product is understood before anyone scrolls.
 */
export default function Hero({ fact, onStart }: { fact: { channel: string; whoknows: string }; onStart: () => void }) {
  // The demo's stage sits under a 64px header; start as Nina once it's in view.
  const play = (e: React.MouseEvent) => {
    e.preventDefault();
    scrollToEl("#mission", { offset: -64, duration: 1, onComplete: onStart });
  };

  return (
    <section id="top" className={s.hero} aria-labelledby="hero-title">
      <div className={s.inner}>
        <div className={s.copy}>
          <p className={s.kick}>For small engineering teams · Open source</p>
          <h1 id="hero-title" className={s.title}>
            {HEADLINE}
            <span>Ask once, and find out.</span>
          </h1>
          <p className={s.sub}>
            Your agent checks with your teammates&apos; agents and comes back with who knows, and the line it came from. Nobody gets pinged unless their
            own rules say so.
          </p>
          <div className={s.ctas}>
            <a className={s.primary} href="#mission" onClick={play}>
              Try the demo
            </a>
            <a className={s.secondary} href={APP_LIVE ? APP : "#get"}>
              Set it up for your team, free
            </a>
          </div>
          <p className={s.fact}>
            A question in #eng-help notifies <span className="num">{fact.channel}</span> people. Through WhoKnows:{" "}
            <span className="num">{fact.whoknows}</span>.
          </p>
        </div>

        <figure className={s.card} aria-label="An example answer from the demo">
          <p className={s.ask}>who knows the payments code?</p>
          <div className={s.answer}>
            <p>Omar knows it best: he wrote most of payments/ and owns it in CODEOWNERS.</p>
            <blockquote className={s.quote}>&quot;Every retry of the same charge must send the same Idempotency-Key header.&quot;</blockquote>
            <p className={s.source}>From Omar&apos;s docs/payments-api.md</p>
          </div>
          <figcaption className={s.note}>
            <i aria-hidden="true" />
            Omar is busy until 3:00 PM. His agent answered; he wasn&apos;t interrupted.
          </figcaption>
        </figure>
      </div>
    </section>
  );
}
