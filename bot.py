"""Telegram command/button handler for the cinema monitor.

Runs from GitHub Actions on a short cron. Replies are NOT instant: they
wait for the next run. Only the owner chat (TELEGRAM_CHAT_ID) is served.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import requests

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = str(os.environ["TELEGRAM_CHAT_ID"])
DRY = os.environ.get("DRY_RUN") == "1"
API = f"https://api.telegram.org/bot{TOKEN}/"
OFFSET_FILE = Path("bot_state.json")
STATE_FILE = Path("state.json")
MOVIE_URL = (
    "https://tanta.galaxy-cinema.com/movie-details/"
    "avengers-doomsday-infinity-vision-sx-4dx.html"
)
COMMANDS = [
    {"command": "status", "description": "حالة الفيلم والحجز"},
    {"command": "check", "description": "افحص الموقع دلوقتي"},
    {"command": "movie", "description": "افتح صفحة الفيلم"},
    {"command": "help", "description": "الأوامر المتاحة"},
]
KEYBOARD = {
    "inline_keyboard": [
        [{"text": "🎬 افتح صفحة الفيلم", "url": MOVIE_URL}],
        [
            {"text": "📊 الحالة", "callback_data": "status"},
            {"text": "🔄 افحص دلوقتي", "callback_data": "check"},
        ],
    ]
}


def call(method, **payload):
    if DRY:
        print("DRY", method, json.dumps(payload, ensure_ascii=False)[:300])
        return {"ok": True, "result": []}
    r = requests.post(API + method, json=payload, timeout=30)
    try:
        return r.json()
    except ValueError:
        return {"ok": False}


def say(text, keyboard=True):
    p = {"chat_id": CHAT_ID, "text": text, "disable_web_page_preview": True}
    if keyboard:
        p["reply_markup"] = KEYBOARD
    call("sendMessage", **p)


def yn(v):
    return "أيوه" if v else "لا"


def status_text():
    try:
        s = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        s = {}
    return (
        "آخر حالة محفوظة من المونيتور (بيفحص كل نص ساعة تقريبًا):\n"
        f"- الفيلم ظهر على الموقع: {yn(s.get('appearance_sent'))}\n"
        f"- زرار الحجز ظهر: {yn(s.get('booking_sent'))}\n"
        f"- مواعيد متاحة: {yn(s.get('availability_sent'))}\n"
        "للفحص الحي اضغط «افحص دلوقتي»."
    )


def live_check():
    """Run monitor.py read-only in a temp dir with a throwaway state copy."""
    with tempfile.TemporaryDirectory() as d:
        shutil.copy("monitor.py", d)
        if STATE_FILE.exists():
            shutil.copy(STATE_FILE, d)
        env = dict(os.environ, DRY_RUN="1")
        try:
            out = subprocess.run(
                [sys.executable, "monitor.py"], cwd=d, env=env,
                capture_output=True, text=True, timeout=240,
            )
        except subprocess.TimeoutExpired:
            return "الفحص أخد وقت زيادة ومخلصش، جرب تاني بعد شوية."
        text = out.stdout
        if out.returncode != 0:
            return "الفحص فشل (الموقع ممكن يكون واقع). جرب تاني بعد شوية."
    found = "movie found" in text
    show = "Showtimes on details page: yes" in text
    maint = "maintenance modal: True" in text
    msg = (
        "نتيجة فحص حي دلوقتي:\n"
        f"- الفيلم ظاهر: {yn(found)}\n"
        f"- مواعيد متاحة: {yn(show)}"
    )
    if show and maint:
        msg += "\n- تنبيه: فيه علامة عطل في الحجز أونلاين."
    return msg


def handle(action):
    if action == "status":
        say(status_text())
    elif action == "check":
        say(live_check())
    elif action == "movie":
        say("صفحة الفيلم فيها كل الأيام والمواعيد:")
    else:
        say(
            "الأوامر:\n/status الحالة\n/check فحص حي دلوقتي\n"
            "/movie صفحة الفيلم\n"
            "ملحوظة: الرد على الأوامر بيتم في الفحص الجاي، مش فوري."
        )


def main():
    try:
        offset = json.loads(OFFSET_FILE.read_text())["offset"]
    except (OSError, ValueError, KeyError):
        offset = 0
    call("setMyCommands", commands=COMMANDS)
    res = call("getUpdates", offset=offset, timeout=0, limit=50,
               allowed_updates=["message", "callback_query"])
    updates = res.get("result", []) if res.get("ok") else []
    seen = {}  # one reply per action per run
    for u in updates:
        offset = max(offset, u["update_id"] + 1)
        cq = u.get("callback_query")
        msg = u.get("message")
        if cq:
            chat = str(cq.get("message", {}).get("chat", {}).get("id"))
            if chat != CHAT_ID:
                continue
            call("answerCallbackQuery", callback_query_id=cq["id"])
            seen[cq.get("data", "help")] = True
        elif msg and str(msg.get("chat", {}).get("id")) == CHAT_ID:
            t = (msg.get("text") or "").strip().split()
            if t and t[0].startswith("/"):
                seen[t[0][1:].split("@")[0].lower()] = True
    for action in seen:
        handle(action if action in ("status", "check", "movie") else "help")
    if not DRY:
        OFFSET_FILE.write_text(json.dumps({"offset": offset}))


main()
