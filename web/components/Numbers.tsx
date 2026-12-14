"use client";

import type { Bench } from "@/lib/types";
import s from "./Numbers.module.css";

const ARMS = [
  { id: "group_chat", name: "Post in #eng-help" },
  { id: "best_guess", name: "DM your best guess" },
  { id: "whoknows", name: "Ask WhoKnows" },
] as const;

const pct = (v: number) => `${Math.round(v * 1000) / 10}%`.replace(".0%", "%");
const n = (v: number) => v.toLocaleString("en-US");

/** The benchmark, as a plain table: the same questions asked three ways. */
export default function Numbers({ bench }: { bench: Bench }) {
  const m = bench.main;
  const a = m.arms;
  const seeds = Array.isArray(bench.seeds) ? bench.seeds.length : Number(bench.seeds ?? 1);

  return (
    <section id="numbers" className={s.numbers} aria-labelledby="numbers-title">
      <div className={s.inner}>
      <div className="section-head">
        <h2 id="numbers-title" className="section-title">
          {n(m.questions)} questions, three ways to ask
        </h2>
        <p className="section-lede">
          A simulated {m.team}-person team over {m.weeks} weeks, averaged over {seeds} runs. WhoKnows notifies{" "}
          {Math.round(a.whoknows.notified_per_question * 100) / 100} people per question.
        </p>
      </div>

      <div className={s.tableWrap} tabIndex={0} role="region" aria-label="The three ways of asking, measured">
        <table className={s.table}>
          <caption className="sr-only">The same three ways of asking, measured</caption>
          <thead>
            <tr>
              <th scope="col">
                <span className="sr-only">Measure</span>
              </th>
              {ARMS.map((arm) => (
                <th key={arm.id} scope="col" data-us={arm.id === "whoknows" || undefined}>
                  {arm.name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">Pings while people were busy, in 5 weeks</th>
              {ARMS.map((arm) => (
                <td key={arm.id} className="num" data-us={arm.id === "whoknows" || undefined} data-l={arm.name}>
                  {n(a[arm.id].night_pings)}
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row">Minutes until 9 in 10 questions are answered</th>
              {ARMS.map((arm) => (
                <td key={arm.id} className="num" data-us={arm.id === "whoknows" || undefined} data-l={arm.name}>
                  {a[arm.id].p90_minutes}
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row">Answered on the spot</th>
              {ARMS.map((arm) => (
                <td key={arm.id} className="num" data-us={arm.id === "whoknows" || undefined} data-l={arm.name}>
                  {pct(a[arm.id].answered_at_once)}
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row">First person contacted knew the answer</th>
              {ARMS.map((arm) => (
                <td key={arm.id} className="num" data-us={arm.id === "whoknows" || undefined} data-l={arm.name}>
                  {pct(a[arm.id].first_try)}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
        <p className={s.honest}>
          WhoKnows isn&apos;t perfect: in {n(a.whoknows.fallbacks)} of {n(m.questions)} questions the agents couldn&apos;t find who knew, and the asker fell back to
          asking the whole team.
        </p>
      </div>

      {bench.assumptions && (
        <details className={s.how}>
          <summary>How it was measured</summary>
          <ul>
            {bench.assumptions.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
        </details>
      )}
      </div>
    </section>
  );
}
