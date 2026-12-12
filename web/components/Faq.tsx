import { SELF_HOST, SLACK_LIVE } from "@/lib/links";
import s from "./Sections.module.css";

type QA = { q: string; a: React.ReactNode };

// Each answer is true today (rule 11). The Slack ones appear only once the beta is open.
const ALWAYS: QA[] = [
  {
    q: "Will it ping me?",
    a: "Only when your rules say so. Your agent answers from what you've already written. Anything you marked Ask waits for your yes, and anything you marked Never stays put.",
  },
  {
    q: "What does WhoKnows read?",
    a: "The commits, CODEOWNERS and files in the repos a team connects, plus notes each person gives their own agent. It doesn't read your Slack channels.",
  },
  {
    q: "What will it never share?",
    a: "Anything its owner marked Never, and anything that looks like a key or a secret, whatever its tier. Every message is checked on the way out.",
  },
  {
    q: "Does it send my code to an AI model?",
    a: "No. Questions are matched with rules and search, and answers quote your files word for word.",
  },
  { q: "What does it cost?", a: SLACK_LIVE ? "Nothing. It's open source, and the hosted beta is free." : "Nothing. It's open source." },
  {
    q: "Can I run it myself?",
    a: (
      <>
        Yes. It runs as one container on your own server.{" "}
        <a className="link" href={SELF_HOST} target="_blank" rel="noreferrer">
          Self-hosting guide
        </a>
      </>
    ),
  },
];
const SLACK: QA[] = [
  {
    q: "What can it see in Slack?",
    a: "Your name and the email on your Slack profile, so your agent can find your commits. It can't read your channels or messages.",
  },
  {
    q: "How do I remove it and my data?",
    a: "Type /whoknows delete my account to delete yours. The team's owner presses Delete team data in its Home tab, then uninstalls the app from Slack.",
  },
];

/** Questions, folded: the answers are there for whoever looks, and take no room for whoever doesn't. */
export default function Faq() {
  const items = SLACK_LIVE ? [...ALWAYS.slice(0, 5), ...SLACK, ALWAYS[5]] : ALWAYS;
  return (
    <section id="faq" className={s.section} data-tone="light" aria-labelledby="faq-title">
      <div className={s.inner}>
        <div className="section-head">
          <h2 id="faq-title" className="section-title" data-reveal="">
            Questions,
            <span className="push">answered</span>
          </h2>
        </div>
        <div className={s.faq}>
          {items.map((x) => (
            <details key={x.q}>
              <summary>{x.q}</summary>
              <p>{x.a}</p>
            </details>
          ))}
        </div>
      </div>
    </section>
  );
}
