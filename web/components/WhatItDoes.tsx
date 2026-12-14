import s from "./Sections.module.css";

// Only what the engine does today (plan 9.3, rule 11).
const STEPS = [
  {
    n: "1 · Ask",
    title: "Ask in plain words",
    text: "“Who knows the upload retry?” From the web app, Slack, Claude or your terminal.",
  },
  {
    n: "2 · Check",
    title: "Agents check their own person's work",
    text: "Commits, CODEOWNERS and the notes each person gives their agent. Nothing to fill in or keep updated.",
  },
  {
    n: "3 · Answer",
    title: "You get a name and the source",
    text: "Down to the file and commit. A person is only notified when their own rules say so; busy people get one digest later.",
  },
];

/** How it works, in three steps, right under the hero. */
export default function WhatItDoes() {
  return (
    <section id="how" className={s.section} aria-labelledby="how-title">
      <div className={s.inner}>
        <div className="section-head">
          <h2 id="how-title" className="section-title">
            How it works
          </h2>
          <p className="section-lede">Every person on the team gets an agent. The agents talk, so people don&apos;t have to.</p>
        </div>
        <ol className={s.steps}>
          {STEPS.map((st) => (
            <li key={st.n}>
              <p className={s.step}>{st.n}</p>
              <h3>{st.title}</h3>
              <p>{st.text}</p>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
