import json
import os
import re
import unicodedata
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://tanta.galaxy-cinema.com/"
PAGES = {
    "home": BASE,
    "coming_soon": urljoin(BASE, "next_releasing"),
}
TARGET = "avengers doomsday"
STATE_FILE = Path("state.json")

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

session = requests.Session()
session.headers.update({"User-Agent": "Mozilla/5.0"})

def normalize(text):
    text = unicodedata.normalize("NFKD", text).lower()
    text = "".join(
        c for c in text if not unicodedata.combining(c)
    )
    return re.sub(r"[^a-z0-9]+", " ", text).strip()

def notify(message):
    response = session.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        json={"chat_id": CHAT_ID, "text": message},
        timeout=20,
    )
import os
import re
import unicodedata
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://tanta.galaxy-cinema.com/"
PAGES = {
    "home": BASE,
    "coming_soon": urljoin(BASE, "next_releasing"),
}
TARGET = "avengers doomsday"
STATE_FILE = Path("state.json")

# Set DRY_RUN=1 to test without Telegram: alerts are printed, not sent.
DRY_RUN = os.environ.get("DRY_RUN") == "1"
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
if not DRY_RUN and (not TOKEN or not CHAT_ID):
    raise SystemExit(
        "TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set "
        "(or run with DRY_RUN=1 to test without sending)."
    )

session = requests.Session()
session.headers.update({"User-Agent": "Mozilla/5.0"})

# The maintenance modal (id="OnlineDown") is auto-shown on movie pages
# while online booking is down. Its .show() call is the blocking signal.
MAINTENANCE_MODAL_ID = "OnlineDown"


def normalize(text):
    text = unicodedata.normalize("NFKD", text).lower()
    text = "".join(
        c for c in text if not unicodedata.combining(c)
    )
    return re.sub(r"[^a-z0-9\u0600-\u06FF]+", " ", text).strip()


def notify(message):
    if DRY_RUN:
        print("DRY RUN alert:\n" + message + "\n---")
        return
    response = session.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        json={"chat_id": CHAT_ID, "text": message},
        timeout=20,
    )
    response.raise_for_status()


def is_booking_label(label):
    # Matches "Book Now", "Book Tickets", "Advanced Booking",
    # and Arabic labels such as "احجز الآن".
    return "book" in label or "حجز" in label


def inspect_page(url):
    """Find the target movie on a listing page.

    Returns title, detail_url and booking_url (booking CTA only:
    a nearby button whose label talks about booking, e.g. "Book Now"
    or "Advanced Booking"). A plain movie-details link is NOT treated
    as booking.
    """
    response = session.get(url, timeout=30)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    # 1) Heading-based detection (homepage slider markup).
    for heading in soup.find_all(["h1", "h2", "h3", "h4"]):
        title = heading.get_text(" ", strip=True)

        if TARGET not in normalize(title):
            continue

        detail_url = None
        booking_url = None
        parent = heading

        # Look near the title, not across the whole page.
        for _ in range(5):
            if parent.parent is None:
                break
            parent = parent.parent

            for link in parent.find_all("a", href=True):
                href = urljoin(url, link["href"])
                label = normalize(link.get_text(" ", strip=True))
                href_lower = href.lower()

                if is_booking_label(label):
                    booking_url = href
                elif (
                    "movie-details/" in href_lower
                    and detail_url is None
                ):
                    detail_url = href

            if detail_url or booking_url:
                break

        if (
            detail_url is None
            and booking_url
            and "movie-details/" in booking_url.lower()
        ):
            # The CTA itself points at the movie's page.
            detail_url = booking_url

        return {
            "title": title,
            "detail_url": detail_url or url,
            "booking_url": booking_url,
        }

    # 2) Link-based fallback: the Coming Soon page does not always
    #    put movie names in headings, so also match link text.
    for link in soup.find_all("a", href=True):
        label = normalize(link.get_text(" ", strip=True))
        href = urljoin(url, link["href"])

        if TARGET not in label:
            continue

        result = {
            "title": link.get_text(" ", strip=True),
            "detail_url": href,
            "booking_url": None,
        }
        if "movie-details/" in href.lower():
            return result

        # Linked image or similar: look around it for details/CTA.
        parent = link
        for _ in range(5):
            if parent.parent is None:
                break
            parent = parent.parent
            for nearby in parent.find_all("a", href=True):
                nearby_href = urljoin(url, nearby["href"])
                nearby_label = normalize(
                    nearby.get_text(" ", strip=True)
                )
                if is_booking_label(nearby_label):
                    result["booking_url"] = nearby_href
                elif "movie-details/" in nearby_href.lower():
                    result["detail_url"] = nearby_href
            if result["booking_url"]:
                break
        return result

    return None


def check_booking_status(detail_url):
    """Open the movie's page and report real booking state.

    Returns (showtimes_url, maintenance):
      showtimes_url - first bookable showtime link, or None if the
        movie's page lists no showtimes yet.
      maintenance   - True when the site auto-shows the maintenance
        modal (OnlineDown) on the page, meaning checkout is blocked
        even if showtimes are listed.
    Returns (None, None) when the page could not be checked.
    """
    try:
        response = session.get(detail_url, timeout=30)
        response.raise_for_status()
    except requests.RequestException as error:
        print(f"Could not check booking page: {error}")
        return None, None

    html = response.text
    soup = BeautifulSoup(html, "html.parser")

    maintenance = (
        f'id="{MAINTENANCE_MODAL_ID}"' in html
        and f"{MAINTENANCE_MODAL_ID}.show()" in html
    )

    showtimes = soup.select_one(".program_showtimes")
    showtime_links = []
    if showtimes:
        showtime_links = [
            urljoin(detail_url, a["href"])
            for a in showtimes.find_all("a", href=True)
            if "showtime" in a["href"].lower()
        ]

    return (
        showtime_links[0] if showtime_links else None
    ), maintenance


state = {
    "appearance_sent": False,
    "booking_sent": False,
    "availability_sent": False,
}

if STATE_FILE.exists():
    try:
        saved = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            state.update(saved)
    except (OSError, json.JSONDecodeError):
        print("Could not read state.json; using default state.")

# Check Coming Soon first, then the homepage.
results = {}

for page_name, page_url in PAGES.items():
    try:
        results[page_name] = inspect_page(page_url)
        print(
            f"{page_name}: "
            + ("movie found" if results[page_name] else "movie not found")
        )
    except requests.RequestException as error:
        print(f"Could not check {page_name}: {error}")
        raise

found = results["coming_soon"] or results["home"]

# Alert 1: the movie appears on either monitored page.
if found and not state["appearance_sent"]:
    notify(
        "Avengers: Doomsday ظهر على Galaxy Cinema Tanta.\n"
        "صفحة الفيلم أو الصفحة التي ظهر فيها:\n"
        + found["detail_url"]
    )
    state["appearance_sent"] = True
    print("Appearance alert sent.")
elif not found and state["appearance_sent"]:
    # Movie gone again: re-arm for the next appearance.
    state["appearance_sent"] = False

# Alert 2: a booking CTA (Book Now / Advanced Booking / احجز)
# is found near its title. This does NOT mean booking works yet.
booking = next(
    (
        result["booking_url"]
        for result in results.values()
        if result and result["booking_url"]
    ),
    None,
)

if booking and not state["booking_sent"]:
    notify(
        "ظهر زرار حجز لفيلم Avengers: Doomsday "
        "على Galaxy Cinema Tanta.\n"
        "ده معناه إن زرار الحجز ظهر، مش إن الحجز شغال فعلًا. "
        "هبعتلك تنبيه تاني أول ما تظهر مواعيد بروابط حجز.\n"
        + booking
    )
    state["booking_sent"] = True
    print("Booking CTA alert sent.")
elif not booking and state["booking_sent"]:
    state["booking_sent"] = False

# Alert 3: showtimes with booking links appear on the movie's page.
# The user wants this alert as soon as showtimes open; if the site
# is showing its maintenance modal at the same time, say so in the
# same alert instead of holding it back.
detail_url = found["detail_url"] if found else None

if detail_url and "movie-details/" in detail_url.lower():
    showtimes_url, maintenance = check_booking_status(detail_url)
    print(
        f"Showtimes on details page: "
        + ("yes" if showtimes_url else "no")
        + f", maintenance modal: {maintenance}"
    )

    if showtimes_url and not state["availability_sent"]:
        message = (
            "اتفتح الحجز لفيلم Avengers: Doomsday "
            "على Galaxy Cinema Tanta. فيه مواعيد بروابط حجز:\n"
            + showtimes_url
        )
        if maintenance:
            message += (
                "\nملحوظة: الموقع بيظهر حاليًا رسالة صيانة عند إتمام "
                "الحجز أونلاين، يعني فتحوا المواعيد بس فيه مشكلة في "
                "الحجز نفسه لحد ما يصلحوها."
            )
        notify(message)
        state["availability_sent"] = True
        print("Availability alert sent.")
    elif not showtimes_url and state["availability_sent"]:
        # Showtimes gone again: re-arm for the next opening.
        state["availability_sent"] = False
else:
    if state["availability_sent"]:
        state["availability_sent"] = False
    print("No movie-details page to check booking status on.")

STATE_FILE.write_text(
    json.dumps(state, indent=2),
    encoding="utf-8",
)

print("Monitoring check completed.")
