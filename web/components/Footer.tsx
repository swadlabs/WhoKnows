import { DOCS, PRIVACY, REPO, TERMS, VIDEO } from "@/lib/links";
import FooterMark from "./FooterMark";
import ScrollMarquee from "./ScrollMarquee";
import s from "./Footer.module.css";

const WORDS = [
  { label: "Play the demo", href: "#mission" },
  { label: "Get WhoKnows", href: "#get" },
  { label: "Break it", href: "#break" },
  { label: "Read the code", href: REPO, out: true },
];

export default function Footer() {
  return (
    <footer className={s.footer} data-tone="dark">
      <div className={s.top}>
        <div className={s.about}>
          <p className={s.kick}>Started as a 36-hour project at DevHacks 2026</p>
          <p>
            WhoKnows gives every engineer an agent that talks to their team&apos;s agents for them. People only get pinged when their own rules say
            so.
          </p>
        </div>
        <nav className={s.cols} aria-label="Footer">
          <div>
            <p className={s.kick}>On this page</p>
            <a className="link link-bare" href="#mission">Play the demo</a>
            <a className="link link-bare" href="#how">What it does</a>
            <a className="link link-bare" href="#numbers">The numbers</a>
            <a className="link link-bare" href="#break">Break it</a>
            <a className="link link-bare" href="#get">Get WhoKnows</a>
            <a className="link link-bare" href="#faq">Questions</a>
          </div>
          <div>
            <p className={s.kick}>Elsewhere</p>
            <a className="link link-bare" href={REPO} target="_blank" rel="noreferrer">
              GitHub
            </a>
            <a className="link link-bare" href={DOCS} target="_blank" rel="noreferrer">
              Docs
            </a>
            <a className="link link-bare" href={VIDEO} target="_blank" rel="noreferrer">
              Demo video
            </a>
            <a className="link link-bare" href={PRIVACY}>
              Privacy
            </a>
            <a className="link link-bare" href={TERMS}>
              Terms
            </a>
          </div>
        </nav>
      </div>

      <ScrollMarquee className={s.marquee} trackClassName={s.track} pullable>
        {WORDS.map((w) => (
          <a key={w.label} href={w.href} {...(w.out ? { target: "_blank", rel: "noreferrer" } : {})}>
            {w.label}
          </a>
        ))}
      </ScrollMarquee>

      <FooterMark className={s.mark} />
      <div className={s.bottom}>
        <span className={s.demo}>
          <span className={s.demoClock}>5:00 PM</span> The demo is on.
        </span>
        <span>By Aadharsh Arunn and Swayam Vinod Sugandhi</span>
        <span>Type: Bebas Neue, Geist, Geist Mono, Instrument Serif, Departure Mono</span>
      </div>
    </footer>
  );
}
