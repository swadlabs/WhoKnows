"""Telling people before what WhoKnows reads or shares changes, as the privacy page promises.

Each person sees a notice once, wherever they use WhoKnows next: a banner in the
web app, or under their next answer in Slack, Teams or an AI app. The
change itself waits until NOTICE["from"], so the notice really comes first.
"""

from __future__ import annotations

import os

FILES_FROM = 1797836400  # December 21, 2026, midnight in Arizona: the hosted server starts reading repo files

NOTICE = {
    "id": "files-2026-12",
    "title": "What's changing on December 21",
    "text": ("Your team's agents will also read the files in your connected repos, PDFs and Word files included, "
             "and quote the part that answers a question. Each file goes to whoever made most of its changes, "
             "under their sharing setting. Files that look like keys or passwords are never read. Some answers "
             "may also start with a short summary written by AI (Anthropic), made only from quotes the asker can "
             "already see. If you'd rather be asked before anything of yours is quoted, set your agent to Ask first."),
    "from": FILES_FROM,
}


def privacy_url(env=None) -> str:
    env = os.environ if env is None else env
    return env.get("WHOKNOWS_PRIVACY_URL", "").strip() or "https://swadlabs.github.io/WhoKnows/next/privacy/"


def notice(env=None) -> dict:
    """The notice as the API sends it, with where to read the details."""
    return {**NOTICE, "link": privacy_url(env)}
