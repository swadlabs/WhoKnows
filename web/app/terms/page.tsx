import type { Metadata } from "next";
import { PRIVACY } from "@/lib/links";
import { LEGAL, LEGAL_DRAFT } from "@/lib/legal";
import s from "../privacy/privacy.module.css";

export const metadata: Metadata = {
  title: "Terms: WhoKnows",
  description: "The terms for using WhoKnows as we host it: the app, the API, the Slack and Microsoft Teams apps, and the MCP server.",
};

const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";

/** The terms for the hosted service. The code's own license (MIT) covers running it yourself. */
export default function Terms() {
  return (
    <main className={s.page}>
      <a className={s.mark} href={`${BASE}/`}>
        whoknows<span>.</span>
      </a>
      <h1 className={s.title}>Terms</h1>
      <p className={s.date}>
        {LEGAL_DRAFT ? "Draft · " : ""}Last updated {LEGAL.updated}
      </p>
      <p className={s.lede}>
        These terms are for using WhoKnows as we host it: the app, the API, the Slack and Microsoft Teams apps, and the MCP server. By signing in or adding one of those apps, you agree to
        them. The code itself is open source under the MIT license, which covers running it yourself.
      </p>

      <h2>Who you&apos;re agreeing with</h2>
      <p>
        {LEGAL.operator}, reachable at {LEGAL.contact}.
      </p>

      <h2>Using it</h2>
      <ul>
        <li>You need to be at least {LEGAL.minAge}, and to sign up with your own accounts.</li>
        <li>Keep your sign-ins safe. What&apos;s done from your account is on you.</li>
        <li>If you add the Slack app to a workspace, or the Teams app for your organization, you need to be allowed to do that there.</li>
        <li>
          WhoKnows is free while it&apos;s in beta. If that changes, we&apos;ll tell you first, and nothing you already have will be charged for
          without your say.
        </li>
      </ul>

      <h2>Your content</h2>
      <p>
        What you and your team put in, like notes and connected repos, stays yours. You let us store and process it only to run WhoKnows for your
        team, as the{" "}
        <a className="link" href={PRIVACY}>
          privacy page
        </a>{" "}
        describes. Connect only repos you&apos;re allowed to use this way.
      </p>

      <h2>Don&apos;t</h2>
      <ul>
        <li>use WhoKnows to collect people&apos;s emails or details, to spam anyone, or to sell what you find</li>
        <li>try to see another team&apos;s data, get around someone&apos;s sharing rules, or break or overload the service</li>
        <li>use it for anything illegal, or in a way that breaks GitHub&apos;s, Slack&apos;s or Microsoft&apos;s own terms</li>
      </ul>
      <p>We may suspend an account or team that does, and we&apos;ll say why when we can.</p>

      <h2>No promises</h2>
      <p>
        WhoKnows is a young, free service, given as it is. Its answers come from commit history, repo files and notes, and its short answers are
        written by AI, so they can be wrong, old or missing.
        Check before relying on them for anything important. We don&apos;t promise it&apos;ll always be up, or that it fits any purpose.
      </p>

      <h2>Liability</h2>
      <p>
        As far as the law allows, we aren&apos;t liable for indirect or follow-on losses from using WhoKnows, and our total liability is limited to{" "}
        {LEGAL.liability}.
      </p>

      <h2>Leaving</h2>
      <p>
        You can stop any time: delete your account under Your account in the app, with <code>/whoknows delete my account</code> in Slack, or by telling the Teams app <code>delete my account</code>. We can
        end the service with {LEGAL.noticeDays} days&apos; notice, and you&apos;ll be able to delete your data before then.
      </p>

      <h2>Changes</h2>
      <p>
        If we change these terms in a way that matters, we&apos;ll tell you in the app before it takes effect. Using WhoKnows after that means you
        accept the new terms.
      </p>

      <h2>Law</h2>
      <p>These terms follow the laws of {LEGAL.law}, except where the law where you live says otherwise.</p>

      <p className={s.back}>
        <a className="link" href={`${BASE}/`}>
          Back to WhoKnows
        </a>
      </p>
    </main>
  );
}
