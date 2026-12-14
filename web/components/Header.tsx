"use client";

import { useEffect, useRef, useState } from "react";
import { gsap, reduced, scrollToEl } from "@/lib/motion";
import { exit, move, reveal, T } from "@/lib/ease";
import s from "./Header.module.css";

import { ANCHOR_ALIASES, APP, APP_LIVE, DOCS, PRIVACY, REPO, SLACK_INSTALL, SLACK_LIVE, TERMS, VIDEO } from "@/lib/links";

const LINKS = [
  { href: "#mission", label: "Play the demo" },
  { href: "#how", label: "What it does" },
  { href: "#night", label: "Every message" },
  { href: "#numbers", label: "The numbers" },
  { href: "#break", label: "Break it" },
  { href: "#get", label: "Get WhoKnows" },
  { href: "#faq", label: "Questions" },
];
const OUT = [
  ...(APP_LIVE ? [{ href: APP, label: "Sign in", out: false }] : []),
  ...(SLACK_LIVE ? [{ href: SLACK_INSTALL, label: "Add to Slack", out: true }] : []),
  { href: REPO, label: "GitHub", out: true },
  { href: DOCS, label: "Docs", out: true },
  { href: VIDEO, label: "Demo video", out: true },
  { href: PRIVACY, label: "Privacy", out: false },
  { href: TERMS, label: "Terms", out: false },
];

/** The fixed header: the wordmark and Menu, drawn in difference so it reads on paper, night and the field.
 *  Menu opens a black overlay that grows from the button as a circle, like a player expanding from its bar. */
export default function Header() {
  const [open, setOpen] = useState(false);
  const [tone, setTone] = useState<"light" | "dark">("light");
  // Past the hero, the header gets a ground of its own on phones (CSS), so text stops scrolling through the logo.
  const [solid, setSolid] = useState(false);
  useEffect(() => {
    const hero = document.getElementById("top");
    if (!hero) return;
    const io = new IntersectionObserver(([e]) => setSolid(!e.isIntersecting), { rootMargin: "-72px 0px 0px 0px" });
    io.observe(hero);
    return () => io.disconnect();
  }, []);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const tl = useRef<gsap.core.Timeline | null>(null);

  useEffect(() => {
    const el = panel.current;
    const btn = button.current;
    if (!el || !btn) return;
    const b = btn.getBoundingClientRect();
    const x = b.left + b.width / 2;
    const y = b.top + b.height / 2;
    const r = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
    tl.current?.kill();
    if (open) {
      el.hidden = false;
      document.documentElement.style.overflow = "hidden";
      if (reduced()) {
        gsap.set(el, { clipPath: "none", opacity: 1 });
      } else {
        tl.current = gsap
          .timeline()
          .fromTo(el, { clipPath: `circle(0px at ${x}px ${y}px)` }, { clipPath: `circle(${r}px at ${x}px ${y}px)`, duration: T.wipe, ease: move })
          .from(el.querySelectorAll("[data-menu-link]"), { yPercent: 110, duration: T.reveal, ease: reveal, stagger: 0.045 }, 0.3)
          .from(el.querySelector("[data-menu-mark]"), { yPercent: 30, opacity: 0, duration: T.big, ease: reveal }, 0.25);
      }
      (el.querySelector("a") as HTMLElement | null)?.focus({ preventScroll: true });
    } else if (!el.hidden) {
      document.documentElement.style.overflow = "";
      const done = () => {
        el.hidden = true;
      };
      if (reduced()) done();
      else tl.current = gsap.timeline({ onComplete: done }).to(el, { clipPath: `circle(0px at ${x}px ${y}px)`, duration: 0.35, ease: exit });
    }
  }, [open]);

  // Ink follows what is under the header: black on paper and the field, white over the night.
  // An IntersectionObserver watches a one-pixel line at the header's middle, so scrolling never forces a layout
  // (elementsFromPoint on every scroll frame did, and it was the page's biggest scroll cost). Written only on change.
  useEffect(() => {
    const hit = new Set<HTMLElement>();
    let current = "";
    const apply = () => {
      // The last [data-tone] on the line in document order wins: a nested one comes after its parent, and a
      // section that slides over the one before it (Break it over the numbers' frame) comes after it too.
      const top = [...hit].reduce<HTMLElement | null>(
        (a, el) => (!a || a.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING ? el : a),
        null,
      );
      const next = top?.dataset.tone === "dark" ? "dark" : "light";
      if (next === current) return;
      current = next;
      setTone(next);
      // The grain reads the same tone, so it can switch from ink specks to light specks over the night.
      document.documentElement.dataset.under = next;
    };
    let io: IntersectionObserver | null = null;
    const watch = () => {
      io?.disconnect();
      hit.clear();
      io = new IntersectionObserver(
        (entries) => {
          entries.forEach((e) => (e.isIntersecting ? hit.add(e.target as HTMLElement) : hit.delete(e.target as HTMLElement)));
          apply();
        },
        { rootMargin: `-36px 0px -${Math.max(0, innerHeight - 37)}px 0px` },
      );
      document.querySelectorAll<HTMLElement>("[data-tone]").forEach((el) => io!.observe(el));
    };
    watch();
    // The line moves with the window's height, and sections can mount [data-tone] later: watch again, debounced.
    let timer = 0;
    const rewatch = () => {
      clearTimeout(timer);
      timer = window.setTimeout(watch, 200);
    };
    window.addEventListener("resize", rewatch);
    const mo = new MutationObserver((records) => {
      if (records.some((r) => r.type === "attributes")) apply();
      if (records.some((r) => [...r.addedNodes].some((n) => n instanceof HTMLElement && (n.hasAttribute("data-tone") || n.querySelector("[data-tone]"))))) rewatch();
    });
    mo.observe(document.body, { attributes: true, childList: true, subtree: true, attributeFilter: ["data-tone"] });
    return () => {
      window.removeEventListener("resize", rewatch);
      clearTimeout(timer);
      mo.disconnect();
      io?.disconnect();
    };
  }, []);

  // Old anchors keep working (#rogue went to Break it, #demo and #day are short names): rewrite and scroll there.
  useEffect(() => {
    const follow = () => {
      const to = ANCHOR_ALIASES[location.hash];
      if (!to || !document.querySelector(to)) return;
      history.replaceState(null, "", to);
      setTimeout(() => scrollToEl(to, { duration: reduced() ? 0 : 1.2 }), 60);
    };
    follow();
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, []);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" && open) {
        setOpen(false);
        button.current?.focus();
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [open]);

  const go = (e: React.MouseEvent, href: string) => {
    if (!href.startsWith("#")) return;
    e.preventDefault();
    setOpen(false);
    setTimeout(() => scrollToEl(href, { offset: 0, duration: 1.2 }), reduced() ? 0 : 360);
  };

  return (
    <>
      <a href="#mission" className="skip">
        Skip to the demo
      </a>
      <header className={s.header} data-ink={open ? "dark" : tone} data-solid={(solid && !open) || undefined}>
        <a href="#top" className={s.mark} aria-label="WhoKnows, back to the top">
          whoknows<span>.</span>
        </a>
        <span className={s.right}>
          {APP_LIVE && (
            <a href={APP} className={s.signIn} hidden={open}>
              Sign in
            </a>
          )}
          <a href="#get" className={s.get} onClick={(e) => go(e, "#get")} hidden={open}>
            Get WhoKnows
          </a>
          <button ref={button} type="button" className={s.menuBtn} aria-expanded={open} aria-controls="menu" onClick={() => setOpen((o) => !o)}>
          {open ? "Close" : "Menu"}
          </button>
        </span>
      </header>

      <div id="menu" ref={panel} className={s.panel} hidden role="dialog" aria-modal="true" aria-label="Menu">
        <nav className={s.cols} aria-label="Sections">
          <ul>
            {LINKS.map((l) => (
              <li key={l.href}>
                <a href={l.href} onClick={(e) => go(e, l.href)}>
                  <span data-menu-link="">{l.label}</span>
                </a>
              </li>
            ))}
          </ul>
          <ul>
            {OUT.map((l) => (
              <li key={l.href}>
                <a href={l.href} {...(l.out ? { target: "_blank", rel: "noreferrer" } : {})}>
                  <span data-menu-link="">{l.label}</span>
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <p className={s.panelMark} data-menu-mark="" aria-hidden="true">
          whoknows.
        </p>
        <div className={s.panelFoot}>
          <span>Started at DevHacks 2026</span>
          <span>Aadharsh Arunn and Swayam Vinod Sugandhi</span>
        </div>
      </div>
    </>
  );
}
