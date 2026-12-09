"""Tracked growth links.

/follow/  one link to Instagram, TikTok and Facebook. Counts visitors and clicks per network.
/join/    one link to the student signup. Counts visitors and the accounts created after it.
`?from=ig|tt|fb|wa|qr` tells where the link was shared.

Only daily counters and a user id <-> link row are stored: no IP, user agent, name or email.
A follow on Instagram/TikTok/Facebook happens inside their apps and cannot be seen here, so the founder page shows
clicks to each profile (the people who went to follow), and follower growth stays in Metricool / the platforms.
"""
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.db.models import F, Sum
from django.utils import timezone

FOLLOW, JOIN = "follow", "join"
LINKS = (FOLLOW, JOIN)
VISIT, SIGNUP = "visit", "signup"
NETWORKS = {
    "instagram": "https://www.instagram.com/internest.app/",
    "tiktok": "https://www.tiktok.com/@internest.app",
    "facebook": "https://www.facebook.com/profile.php?id=61597439755825",
}
SOURCES = ("ig", "tt", "fb", "wa", "qr", "direct", "other")
SESSION_KEY = "growth_link"
SEEN_KEY = "growth_seen"
ATTRIBUTION_WINDOW = timedelta(days=30)
NEW_ACCOUNT_WINDOW = timedelta(minutes=15)


def click_event(network: str) -> str:
    return f"click_{network}"


def source_of(request) -> str:
    value = (request.GET.get("from") or "").strip().lower()[:10]
    if not value:
        return "direct"
    return value if value in SOURCES else "other"


def bump(link: str, source: str, event: str, day=None) -> None:
    from .models import LinkDaily

    day = day or timezone.localdate()
    updated = LinkDaily.objects.filter(day=day, link=link, source=source, event=event).update(count=F("count") + 1)
    if updated:
        return
    try:
        with transaction.atomic():
            LinkDaily.objects.create(day=day, link=link, source=source, event=event, count=1)
    except IntegrityError:  # another request created the row first
        LinkDaily.objects.filter(day=day, link=link, source=source, event=event).update(count=F("count") + 1)


def count_once(request, link: str, source: str, event: str) -> bool:
    """Count a visit or click once per browser session per day, so refreshes don't inflate the numbers."""
    mark = f"{timezone.localdate().isoformat()}:{link}:{event}"
    seen = request.session.get(SEEN_KEY, [])
    if mark in seen:
        return False
    request.session[SEEN_KEY] = [m for m in seen if m.startswith(timezone.localdate().isoformat())][-20:] + [mark]
    bump(link, source, event)
    return True


def remember(request, link: str, source: str) -> None:
    """Last link touched wins (a /join/ visit after /follow/ credits /join/)."""
    request.session[SESSION_KEY] = {"link": link, "src": source, "at": timezone.now().isoformat()}


def attribute_signup(request, user) -> bool:
    """Called on login. Credits a brand-new account to the link this browser came from (once per user)."""
    from .models import SignupAttribution

    if request is None or not hasattr(request, "session"):
        return False
    touch = request.session.get(SESSION_KEY)
    joined = getattr(user, "date_joined", None)
    if not touch or joined is None or timezone.now() - joined > NEW_ACCOUNT_WINDOW:
        return False
    try:
        at = datetime.fromisoformat(touch["at"])
    except (KeyError, TypeError, ValueError):
        return False
    if timezone.now() - at > ATTRIBUTION_WINDOW or touch.get("link") not in LINKS:
        return False
    source = touch.get("src") if touch.get("src") in SOURCES else "other"
    _row, created = SignupAttribution.objects.get_or_create(user=user, defaults={"link": touch["link"], "source": source})
    if created:
        bump(touch["link"], source, SIGNUP)
    request.session.pop(SESSION_KEY, None)
    return created


def summary(days: int = 30) -> dict:
    from .models import LinkDaily, SignupAttribution

    since = timezone.localdate() - timedelta(days=days - 1)
    rows = (LinkDaily.objects.filter(day__gte=since).values("link", "source", "event").annotate(n=Sum("count")))
    total = {(link, event): 0 for link in LINKS for event in (VISIT, SIGNUP, *map(click_event, NETWORKS))}
    by_source = {}
    for r in rows:
        total[(r["link"], r["event"])] = total.get((r["link"], r["event"]), 0) + r["n"]
        if r["event"] in (VISIT, SIGNUP):
            cell = by_source.setdefault(r["source"], {"follow_visit": 0, "join_visit": 0, "signup": 0})
            cell["signup" if r["event"] == SIGNUP else f"{r['link']}_visit"] += r["n"]

    def pct(a, b):
        return round(100 * a / b, 1) if b else 0

    follow_visits = total[(FOLLOW, VISIT)]
    join_visits = total[(JOIN, VISIT)]
    clicks = [{"network": n, "n": total[(FOLLOW, click_event(n))]} for n in NETWORKS]
    return {
        "days": days,
        "follow": {"visits": follow_visits, "clicks": clicks, "clicks_total": sum(c["n"] for c in clicks),
                   "signups": total[(FOLLOW, SIGNUP)]},
        "join": {"visits": join_visits, "signups": total[(JOIN, SIGNUP)],
                 "rate": pct(total[(JOIN, SIGNUP)], join_visits)},
        "sources": sorted(({"source": k, **v} for k, v in by_source.items()), key=lambda s: -(s["follow_visit"] + s["join_visit"])),
        "signups_all_time": SignupAttribution.objects.count(),
    }
