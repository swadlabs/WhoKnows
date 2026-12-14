import { APP_LIVE, SELF_HOST, SLACK_LIVE } from "@/lib/links";
import s from "./Sections.module.css";

type QA = { q: string; a: React.ReactNode };

// Each answer is true today (rule 11). The Slack ones appear only once the beta is open.
const ALWAYS: QA[] = [
  {
    q: "Will it ping me?",
    a: "Only when your rules say so. Your agent answers from your commits and the notes you give it. If you set it to Ask first, nothing of yours gets quoted until you pick Always allow, Allow once or Deny.",
  },
  {
    q: "What does WhoKnows read?",
    a: "The commits, CODEOWNERS and files in the repos your team connects, plus the notes each person gives their own agent. It never reads your Slack channels or messages.",
  },
  {
    q: "What will it never share?",
    a: "Anything that looks like a key or a secret. Every message is checked on the way out. And if a teammate set their agent to Ask first, nothing of theirs is quoted without their yes.",
  },
  {
    q: "Does it send my code to an AI model?",
    a: "Not to find answers: that's search and rules, and quotes are word for word from your commits, files and notes. If the server has short answers on, the question and the quotes you're allowed to see go to Anthropic to write two or three sentences, marked as written by AI. Nothing held back for a yes is sent, and Anthropic doesn't train on it. If you ask from Claude, Claude sees the answer it gets back, like with any connector.",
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
// Only when the hosted app is up: the connector signs in through it.
const CLAUDE: QA = {
  q: "Can I ask it from Claude?",
  a: 'Yes. Add WhoKnows as a connector in Claude and ask in plain words, like "who knows the payments code?". You sign in once, and you can disconnect it anytime under Your account.',
};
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
  const first = [...ALWAYS.slice(0, 4), ...(APP_LIVE ? [CLAUDE] : []), ALWAYS[4]];
  const items = [...first, ...(SLACK_LIVE ? SLACK : []), ALWAYS[5]];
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
