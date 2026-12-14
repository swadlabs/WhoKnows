"use client";

import { APP, APP_LIVE } from "@/lib/links";
import s from "./Header.module.css";

const NAV = [
  { label: "How it works", href: "#how" },
  { label: "Demo", href: "#mission" },
  { label: "Numbers", href: "#numbers" },
  { label: "FAQ", href: "#faq" },
];

/** A plain sticky header: the wordmark, the sections, and the way in. Phones keep the wordmark and the buttons. */
export default function Header() {
  return (
    <header className={s.header}>
      <nav className={s.bar} aria-label="Main">
        <a className={s.mark} href="#top" aria-label="WhoKnows, back to the top">
          whoknows<span>.</span>
        </a>
        <div className={s.links}>
          {NAV.map((n) => (
            <a key={n.href} href={n.href}>
              {n.label}
            </a>
          ))}
        </div>
        <div className={s.actions}>
          {APP_LIVE && (
            <a className={s.signIn} href={APP}>
              Sign in
            </a>
          )}
          <a className={s.start} href="#get">
            Get started
          </a>
        </div>
      </nav>
    </header>
  );
}
