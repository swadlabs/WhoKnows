"""Telling people before what WhoKnows reads or shares changes, as the privacy page promises.

Each person sees a notice once, wherever they use WhoKnows next: a banner in the
web app, or under their next answer in Slack, Teams or an AI app. The change
itself waits a week: the first time a server runs with this notice, it picks the
day the change starts (midnight UTC, at least WAIT_DAYS later) and keeps it, so
the date in the notice is the day it really happens, whenever this is deployed.

A notice's id comes from its words. Change the words and everyone sees it again.
"""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timedelta, timezone

WAIT_DAYS = 7  # how much warning people get before the change
SETTING, VOTES_SETTING = "files_from", "votes_from"  # where each start day is kept (accounts.first_value)

TITLE = "What's changing on {day}"
TEXT = ("Your team's agents will also read the files in your connected repos, PDFs and Word files included, "
        "and quote the part that answers a question. Each file goes to whoever made most of its changes, "
        "under their sharing setting. Files that look like keys or passwords are never read. Some answers "
        "may also start with a short summary written by AI (Anthropic), made only from quotes the asker can "
        "already see. If you'd rather be asked before anything of yours is quoted, set your agent to Ask first.")
ID = "files-" + hashlib.sha256((TITLE + TEXT).encode()).hexdigest()[:10]

VOTES_TEXT = ("Answers will ask \"Was this the right person?\" If you say, WhoKnows keeps who you are, who was named, who was "
              "right, and the main words of the question, but not the question itself. It only changes your own team's "
              "answers. Your team can see how often answers were right, and that a teammate said someone is the one to ask, "
              "but not who said it. A vote is deleted after a year. You never have to answer.")
VOTES_ID = "votes-" + hashlib.sha256((TITLE + VOTES_TEXT).encode()).hexdigest()[:10]


def start_after(now: float) -> float:
    """The first midnight UTC at least WAIT_DAYS from now."""
    day = (datetime.fromtimestamp(now, timezone.utc) + timedelta(days=WAIT_DAYS)).date() + timedelta(days=1)
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()


def files_from(accounts, now: float) -> float:
    """When this server starts reading repo files: picked the first time it runs, then kept."""
    return float(accounts.first_value(SETTING, str(start_after(now))))


def votes_from(accounts, now: float) -> float:
    """When answers start asking whether they were right."""
    return float(accounts.first_value(VOTES_SETTING, str(start_after(now))))


def privacy_url(env=None) -> str:
    env = os.environ if env is None else env
    return env.get("WHOKNOWS_PRIVACY_URL", "").strip() or "https://swadlabs.github.io/WhoKnows/next/privacy/"


def notice(starts: float, env=None, id: str = ID, text: str = TEXT) -> dict:
    """The notice as the API sends it: its id, words, the day it starts, and where to read the details."""
    day = datetime.fromtimestamp(starts, timezone.utc)
    return {"id": id, "title": TITLE.format(day=f"{day:%B} {day.day}, {day.year}"), "text": text,
            "from": starts, "link": privacy_url(env)}


def votes_notice(starts: float, env=None) -> dict:
    return notice(starts, env, VOTES_ID, VOTES_TEXT)
