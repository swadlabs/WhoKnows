import type { Metadata } from "next";
import { API, SELF_HOST, TERMS } from "@/lib/links";
import { LEGAL, LEGAL_DRAFT } from "@/lib/legal";
import s from "./privacy.module.css";

export const metadata: Metadata = {
  title: "Privacy: WhoKnows",
  description: "What WhoKnows keeps, why, who else handles it, and how to delete it.",
};

const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";

/** Plain words, only what is true today (rule 11). Change this page whenever what's kept or shared changes. */
export default function Privacy() {
  return (
    <main className={s.page}>
      <a className={s.mark} href={`${BASE}/`}>
        whoknows<span>.</span>
      </a>
      <h1 className={s.title}>Privacy</h1>
      <p className={s.date}>
        {LEGAL_DRAFT ? "Draft · " : ""}Last updated {LEGAL.updated}
      </p>
      <p className={s.lede}>
        WhoKnows gives everyone on a team an agent that answers from their own commits, files and notes. This page says what it keeps, why, who else
        handles it, and how to delete it. No ads, no analytics, no selling data, and nothing is used to train AI models.
      </p>

      <h2>Who runs it</h2>
      <p>
        WhoKnows is run by {LEGAL.operator}. Questions, or anything you want deleted: {LEGAL.contact}. We answer within 30 days.
      </p>

      <h2>This website</h2>
      <p>
        The website itself collects nothing about you: no analytics, no cookies, and the demo runs in your browser. What you play is kept in this
        tab only. If you sign in to the app, your browser keeps a sign-in token until you sign out or it runs out after 30 days.
      </p>
      {API && <p>The Get WhoKnows section sends one empty request to our server to wake it up. Nothing about you is in it.</p>}

      <h2>What the service keeps</h2>
      <div className={s.tableBox}>
        <table className={s.table}>
          <thead>
            <tr>
              <th>What</th>
              <th>Why</th>
              <th>How long</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>
                <strong>Your account</strong>: your name, email, and the ID of each sign-in (GitHub, Google, Microsoft, Slack), plus your GitHub
                username
              </td>
              <td>To sign you in, and to find your commits by your username and email</td>
              <td>Until you delete your account</td>
            </tr>
            <tr>
              <td>
                <strong>Teams</strong>: team names, who&apos;s on them, invite links, which repos are connected, and which
                organizations installed our GitHub App for the team
              </td>
              <td>To build your team&apos;s agents</td>
              <td>Until the team is deleted. Invite links stop working after 7 days and are deleted then</td>
            </tr>
            <tr>
              <td>
                <strong>Your agent</strong>: notes you write for it, whether it shares or asks you first, and who you always allow
              </td>
              <td>So it answers the way you said</td>
              <td>Until you change them, leave the team, or delete your account</td>
            </tr>
            <tr>
              <td>
                <strong>Requests</strong>: a teammate&apos;s question, the words their agent wanted to share, and your answer
              </td>
              <td>So you can say yes or no</td>
              <td>Deleted 30 days after they were asked</td>
            </tr>
            <tr>
              <td>
                <strong>Whether an answer was right</strong>, if you say: who you are, who the answer named, who you said was right, and
                the main words of the question, not the question itself
              </td>
              <td>
                To put the right person first the next time someone on your team asks about it. Teammates see how often answers were right,
                and that a teammate said someone is the one to ask, but not who said it. On a small team they might guess
              </td>
              <td>A year, or until you undo it, or you or the person it&apos;s about leave the team or delete the account</td>
            </tr>
            <tr>
              <td>
                <strong>Your email setting</strong>
              </td>
              <td>Whether to email you about requests</td>
              <td>Until you delete your account</td>
            </tr>
            <tr>
              <td>
                <strong>When you&apos;re busy</strong>: your quiet hours and time zone, and until when you&apos;re busy, if you set them
              </td>
              <td>To hold requests until you&apos;re free and send them together. Teammates who ask see that you&apos;re busy and until when</td>
              <td>Until you change them or delete your account</td>
            </tr>
            <tr>
              <td>
                <strong>Slack</strong>, if your workspace adds the app: the workspace&apos;s ID and name, its access token (encrypted), and each
                user&apos;s Slack ID, name and profile email
              </td>
              <td>To answer /whoknows, send you requests as DMs, and find your commits by your email</td>
              <td>Until the app is uninstalled (the token) or the team or your account is deleted</td>
            </tr>
            <tr>
              <td>
                <strong>Microsoft Teams</strong>, if you use the app there: your organization&apos;s ID, and each user&apos;s Teams IDs,
                name and email as Teams gives them to the app, plus the ID of their chat with it
              </td>
              <td>To answer you, send you requests in that chat, and find your commits by your email</td>
              <td>Until you remove the app (the chat ID) or the team or your account is deleted</td>
            </tr>
            <tr>
              <td>
                <strong>AI apps you connect</strong> (through MCP): the app&apos;s name and address, and scrambled copies of the
                tokens it was given. Apps that register themselves: their name and the addresses they listed
              </td>
              <td>So the app can ask your teams&apos; agents for you, and so you can see and disconnect it</td>
              <td>An hour for each access token, 30 days for each refresh token, or until you disconnect the app or delete your account. A registered app nobody uses is deleted after 30 days</td>
            </tr>
            <tr>
              <td>
                <strong>Sign-ins</strong>: a scrambled copy of each sign-in token
              </td>
              <td>To know it&apos;s you</td>
              <td>Until you sign out, or 30 days</td>
            </tr>
          </tbody>
        </table>
      </div>

      <h2>What the agents read</h2>
      <p>
        When someone asks, WhoKnows reads the GitHub repos your team connected: commit messages, which files each commit changed, and the
        CODEOWNERS file. Starting a week after we tell you in the app, it also reads the text of the files those commits changed, including the text in PDFs and
        Word files. Each file goes to the
        agent of whoever made most of its changes. It never reads files that look like keys or passwords (like <code>.env</code> or{" "}
        <code>.pem</code>), and skips pictures, archives and very big files. It reads a private repo only if an organization installed our
        GitHub App for your team and picked that repo, and then with a read-only key for that one repo that it never stores. It doesn&apos;t
        read your Slack channels or messages. Only people who signed up get an agent; commits and files by anyone else are skipped. What it
        reads is held in memory and in a temporary folder on the server while your team&apos;s agents run, and is checked for changes at most
        every 15 minutes. It goes back two years. It is deleted when nobody on your team has used WhoKnows for a day, when the repo is
        disconnected, or as soon as GitHub says we may no longer read it. It is never in the database or a backup.
      </p>

      <h2>Who sees what</h2>
      <p>
        Your teammates&apos; agents can see who knows what, and quote your commit messages, the files you made most of the changes to, and your
        notes, as your sharing setting allows. If you choose
        &ldquo;Ask me first&rdquo;, nothing you wrote is shown to anyone until you say yes. Nothing from one team is ever shown to another team.
      </p>

      <h2>Short answers written by AI</h2>
      <p>
        An answer that starts with &ldquo;In short&rdquo; was written by an AI model from the quotes in that answer. To write it, the question and
        those quotes go to Anthropic. Only quotes your teammates&apos; settings already let you see are sent, never anything waiting on
        someone&apos;s yes. WhoKnows doesn&apos;t keep the question, the quotes or the short answer. Anthropic&apos;s commercial terms don&apos;t
        let it train its models on them; it may keep them for a short time under its own policy. Answers asked from AI apps you connect (through
        MCP) don&apos;t get one.
      </p>

      <h2>Who else handles it</h2>
      <p>These companies help run WhoKnows, and each handles only what its part needs:</p>
      <ul>
        <li>
          <strong>Railway</strong> hosts the server and its database ({LEGAL.region}).
        </li>
        <li>
          <strong>GitHub</strong> for signing in, for reading the repos your team connects, and for hosting this website.
        </li>
        <li>
          <strong>Google</strong> and <strong>Microsoft</strong> for signing in, if you use them.
        </li>
        <li>
          <strong>Slack</strong>, if your workspace adds the app.
        </li>
        <li>
          <strong>Microsoft</strong> carries messages between Teams and WhoKnows, if you use the Teams app.
        </li>
        <li>
          <strong>Resend</strong> sends the emails about requests.
        </li>
        <li>
          <strong>Anthropic</strong> writes the &ldquo;In short&rdquo; answers, from the question and the quotes in them.
        </li>
      </ul>
      <p>We don&apos;t sell or rent your data, or share it with anyone else, unless the law requires it.</p>

      <h2>Emails</h2>
      <p>We only email you when a request is waiting on your yes. No newsletters or marketing. Turn them off in the app under Your agent.</p>

      <h2>Deleting your data</h2>
      <ul>
        <li>
          <strong>Your account</strong>: in the app under Your account, or <code>/whoknows delete my account</code> in Slack. It deletes everything
          above that&apos;s about you.
        </li>
        <li>
          <strong>A team</strong>: its owner presses Delete team data (in Slack&apos;s Home tab).
        </li>
        <li>
          <strong>Leaving a team</strong> deletes your notes, rules and votes there, and votes about you.
        </li>
        <li>
          <strong>Uninstalling the Slack app</strong> makes Slack revoke the token, and we forget it.
        </li>
        <li>
          <strong>Uninstalling our GitHub App</strong> on GitHub removes it from your team, with the private repos connected through it.
        </li>
      </ul>
      <p>
        {LEGAL.backupDays === "0"
          ? "We don't keep backups of the database, so whatever is deleted is gone for good."
          : `Backups of the database are kept for ${LEGAL.backupDays} days, so deleted data can stay in a backup until then.`}
      </p>

      <h2>Keeping it safe</h2>
      <p>
        Everything travels over HTTPS. Sign-in tokens are stored scrambled, and Slack tokens are encrypted. Every request from Slack is checked to
        be really from Slack. Links in emails work once and run out. If something goes wrong with your data, we&apos;ll tell you.
      </p>

      <h2>Your rights</h2>
      <p>
        You can ask what we have about you, have it corrected, or have it deleted, by emailing {LEGAL.contact}. Depending on where you live, for
        example in the EU, the UK or California, you may have more rights, and you can complain to your data protection authority.
      </p>

      <h2>Age</h2>
      <p>WhoKnows isn&apos;t for anyone under {LEGAL.minAge}.</p>

      <h2>Running it yourself</h2>
      <p>
        If you host WhoKnows on your own server, everything stays there and this page doesn&apos;t apply. See the{" "}
        <a className="link" href={SELF_HOST}>
          self-hosting guide
        </a>
        .
      </p>

      <h2>Changes</h2>
      <p>
        When this page changes, the date at the top changes. If we change what we collect or who we share it with, we&apos;ll tell you in the app
        first. The{" "}
        <a className="link" href={TERMS}>
          terms
        </a>{" "}
        cover the rest of using WhoKnows.
      </p>

      <p className={s.back}>
        <a className="link" href={`${BASE}/`}>
          Back to WhoKnows
        </a>
      </p>
    </main>
  );
}
