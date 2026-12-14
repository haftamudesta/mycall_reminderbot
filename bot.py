import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

load_dotenv()  # reads .env from the current folder

TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = int(os.environ["CHAT_ID"])
TZ = ZoneInfo(os.environ.get("TZ", "Africa/Addis_Ababa"))
WEBSITE_URL = os.environ.get("WEBSITE_URL", "https://haftamu-desta.vercel.app/")

# Call schedule: 0=Monday ... 6=Sunday. Here: Friday 20:00 local time.
CALL_WEEKDAY = 4
CALL_HOUR = 20
CALL_MINUTE = 0

rsvps = {}  # {call_key: {user_id: (name, "yes" or "no")}}; lost on restart


def next_call() -> datetime:
    now = datetime.now(TZ)
    days = (CALL_WEEKDAY - now.weekday()) % 7
    call = now.replace(hour=CALL_HOUR, minute=CALL_MINUTE, second=0, microsecond=0)
    call += timedelta(days=days)
    if call <= now:
        call += timedelta(days=7)
    return call


def weekly_trigger(offset: timedelta) -> CronTrigger:
    """Weekly trigger that fires `offset` before the call time."""
    # 2024-01-01 is a Monday, so adding CALL_WEEKDAY gives the call's weekday.
    t = datetime(2024, 1, 1, CALL_HOUR, CALL_MINUTE, tzinfo=TZ) + timedelta(days=CALL_WEEKDAY) - offset
    return CronTrigger(
        day_of_week=str(t.weekday()),
        hour=t.hour,
        minute=t.minute,
        timezone=TZ,
    )


def rsvp_text(call: datetime) -> str:
    votes = rsvps.get(call.isoformat(), {})
    yes = [name for name, a in votes.values() if a == "yes"]
    no = [name for name, a in votes.values() if a == "no"]
    return (
        f"📞 Video call: {call:%A %d %b, %H:%M}\n\n"
        f"✅ Coming ({len(yes)}): {', '.join(yes) or '-'}\n"
        f"❌ Can't make it ({len(no)}): {', '.join(no) or '-'}"
    )


def rsvp_keyboard(call: datetime) -> InlineKeyboardMarkup:
    key = call.isoformat()
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ I'm coming", callback_data=f"yes|{key}"),
        InlineKeyboardButton("❌ Can't make it", callback_data=f"no|{key}"),
    ]])


async def nextcall(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    call = next_call()
    await update.message.reply_text(rsvp_text(call), reply_markup=rsvp_keyboard(call))


async def rsvp_click(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    if q.message.chat.id != CHAT_ID:
        await q.answer("Not allowed here.")
        return
    answer, key = q.data.split("|", 1)
    user = q.from_user
    rsvps.setdefault(key, {})[user.id] = (user.full_name, answer)
    call = datetime.fromisoformat(key)
    await q.answer("Recorded")
    await q.edit_message_text(rsvp_text(call), reply_markup=rsvp_keyboard(call))


async def post_announcement(bot) -> None:
    call = next_call()
    msg = await bot.send_message(CHAT_ID, rsvp_text(call), reply_markup=rsvp_keyboard(call))
    await bot.pin_chat_message(CHAT_ID, msg.message_id, disable_notification=True)


async def send_reminder(bot) -> None:
    await bot.send_message(
        CHAT_ID,
        "⏰ Video call starts in 15 minutes. Join via the video chat button!",
    )


async def send_morning_reminder(bot) -> None:
    call = next_call()
    await bot.send_message(
        CHAT_ID,
        f"⏰ Reminder: video call today at {call:%H:%M}!",
    )


async def on_startup(app: Application) -> None:
    scheduler = AsyncIOScheduler(timezone=TZ)
    scheduler.add_job(post_announcement, weekly_trigger(timedelta(hours=24)), args=[app.bot])
    scheduler.add_job(send_reminder, weekly_trigger(timedelta(minutes=15)), args=[app.bot])
    scheduler.add_job(
        send_morning_reminder,
        CronTrigger(day_of_week="fri", hour=10, minute=40, timezone=TZ),
        args=[app.bot],
    )
    scheduler.start()


async def welcome(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if not message or not message.new_chat_members:
        return

    for member in message.new_chat_members:
        if member.is_bot:
            continue

        guest_name = member.mention_html()
        text = (
            f"👋 Dear {guest_name}, Welcome to the group!\n\n"
            f"I'm glad to have you here. I provide services in <b>full-stack application development</b> "
            f"and <b>Electrical Engineering</b>, and I'm always happy to connect, share insights, and collaborate.\n\n"
            f"🌐 Visit my website: <a href=\"{WEBSITE_URL}\">{WEBSITE_URL}</a>"
        )
        await context.bot.send_message(
            chat_id=message.chat_id,
            text=text,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )


def run_bot() -> None:
    app = Application.builder().token(TOKEN).post_init(on_startup).build()
    app.add_handler(CommandHandler("nextcall", nextcall, filters=filters.Chat(CHAT_ID)))
    app.add_handler(CallbackQueryHandler(rsvp_click))
    app.add_handler(
        MessageHandler(
            filters.StatusUpdate.NEW_CHAT_MEMBERS & filters.Chat(CHAT_ID),
            welcome,
        )
    )

    render_url = os.environ.get("RENDER_EXTERNAL_URL")
    if render_url:
        port = int(os.environ.get("PORT", "10000"))
        webhook_path = TOKEN  # secret path so only Telegram hits the endpoint
        print(f"Starting webhook on port {port}...")
        app.run_webhook(
            listen="0.0.0.0",
            port=port,
            url_path=webhook_path,
            webhook_url=f"{render_url}/{webhook_path}",
        )
    else:
        print("Bot running locally via polling. Press Ctrl+C to stop.")
        app.run_polling()
if __name__ == "__main__":
    run_bot()