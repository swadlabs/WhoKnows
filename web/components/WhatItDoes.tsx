import s from "./Sections.module.css";

// Only what the engine does today and the Slack app will do on its first day (plan 9.3, rule 11).
const ITEMS = [
  "Asks your teammates' agents, so you don't have to interrupt your teammates.",
  "Knows who worked on what from commits and CODEOWNERS. Nothing to fill in.",
  "Shows where every answer came from, down to the commit.",
  "Only pings someone when their own rules say it should.",
  "Holds questions while someone's busy, then hands them over in one digest.",
  "Never changes your code without your yes.",
];

/** A short recap after the demo: six lines, nothing to read twice. */
export default function WhatItDoes() {
  return (
    <section id="how" className={s.section} data-tone="light" aria-labelledby="how-title">
      <div className={s.inner}>
        <div className="section-head">
          <h2 id="how-title" className="section-title" data-reveal="">
            What your agent
            <span className="push">does for you</span>
          </h2>
        </div>
        <ol className={s.items}>
          {ITEMS.map((t, i) => (
            <li key={t}>
              <span className={s.index} aria-hidden="true">
                {String(i + 1).padStart(2, "0")}
              </span>
              <span>{t}</span>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
