import { DOCS, PRIVACY, REPO, TERMS, VIDEO } from "@/lib/links";
import s from "./Footer.module.css";

const LINKS = [
  { label: "GitHub", href: REPO, out: true },
  { label: "Docs", href: DOCS, out: true },
  { label: "Demo video", href: VIDEO, out: true },
  { label: "Privacy", href: PRIVACY },
  { label: "Terms", href: TERMS },
];

export default function Footer() {
  return (
    <footer className={s.footer}>
      <div className={s.inner}>
        <div className={s.about}>
          <p className={s.mark}>
            whoknows<span>.</span>
          </p>
          <p>
            Every engineer gets an agent that answers for them. Questions find the right person, and everyone else keeps working. Started as a
            36-hour project at DevHacks 2026.
          </p>
        </div>
        <nav className={s.links} aria-label="Footer">
          {LINKS.map((l) => (
            <a key={l.label} className="link link-bare" href={l.href} {...(l.out ? { target: "_blank", rel: "noreferrer" } : {})}>
              {l.label}
            </a>
          ))}
        </nav>
      </div>
      <p className={s.credit}>By Aadharsh Arunn and Swayam Vinod Sugandhi</p>
    </footer>
  );
}
