import os
import json
import logging
from datetime import datetime, time as dtime
import pytz
from dotenv import load_dotenv
load_dotenv()
import gspread
from google.oauth2.service_account import Credentials
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ['BOT_TOKEN']
SHEET_ID = os.environ['SHEET_ID']
ADMIN_IDS = [int(x) for x in os.environ.get('ADMIN_IDS', '').split(',') if x]
TZ = pytz.timezone('Asia/Bangkok')
REQUIRED_HOURS = 8

SCOPES = [
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/drive'
]

ATT_HEADERS = ['Date', 'UserID', 'Username', 'Name', 'CheckIn', 'CheckOut', 'Hours', 'Status']


def get_sheets_client():
    creds_dict = json.loads(os.environ['GOOGLE_CREDS_JSON'])
    creds = Credentials.from_service_account_info(creds_dict, scopes=SCOPES)
    return gspread.authorize(creds)


def get_worksheet():
    client = get_sheets_client()
    sh = client.open_by_key(SHEET_ID)
    try:
        return sh.worksheet('Attendance')
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet('Attendance', 1000, len(ATT_HEADERS))
        ws.append_row(ATT_HEADERS)
        return ws


def now_bkk():
    return datetime.now(TZ)


def today_str():
    return now_bkk().strftime('%Y-%m-%d')


def fmt_time(dt):
    return dt.strftime('%H:%M')


def find_today_record(ws, user_id):
    records = ws.get_all_records()
    today = today_str()
    for i, r in enumerate(records, start=2):
        if str(r['UserID']) == str(user_id) and r['Date'] == today:
            return i, r
    return None, None


def is_admin(user_id):
    return user_id in ADMIN_IDS


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await cmd_help(update, context)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📌 คำสั่งทั้งหมด:\n\n"
        "👤 สมาชิก:\n"
        "/checkin — เข้างาน\n"
        "/checkout — ออกงาน\n"
        "/mystatus — ดูสถิติตัวเอง\n\n"
        "👑 Admin:\n"
        "/report — รายงานวันนี้\n"
        "/monthly — สรุปรายเดือน\n"
        "/absent — ใครยังไม่เข้างานวันนี้"
    )


async def cmd_checkin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    ws = get_worksheet()
    row_idx, record = find_today_record(ws, user.id)

    if record and record['CheckIn']:
        await update.message.reply_text(
            f"⚠️ เข้างานแล้วนะ วันนี้ตั้งแต่ {record['CheckIn']} น."
        )
        return

    now = now_bkk()
    ws.append_row([
        today_str(), str(user.id), user.username or '',
        user.full_name, fmt_time(now), '', '', 'กำลังทำงาน'
    ])

    await update.message.reply_text(
        f"✅ เข้างานแล้ว!\n"
        f"👤 {user.full_name}\n"
        f"🕐 {fmt_time(now)} น.\n"
        f"💪 ทำงานให้ครบ {REQUIRED_HOURS} ชม. นะ!"
    )


async def cmd_checkout(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    ws = get_worksheet()
    row_idx, record = find_today_record(ws, user.id)

    if not record or not record['CheckIn']:
        await update.message.reply_text("❌ ยังไม่ได้เข้างานวันนี้นะ กด /checkin ก่อนเลย")
        return

    if record['CheckOut']:
        await update.message.reply_text(
            f"⚠️ ออกงานไปแล้วนะ วันนี้ทำงาน {record['Hours']} ชม."
        )
        return

    now = now_bkk()
    checkin_dt = TZ.localize(datetime.strptime(f"{today_str()} {record['CheckIn']}", '%Y-%m-%d %H:%M'))
    hours = round((now - checkin_dt).total_seconds() / 3600, 2)

    if hours >= REQUIRED_HOURS:
        status = f"✅ ครบ {REQUIRED_HOURS} ชม."
    else:
        remaining = round(REQUIRED_HOURS - hours, 1)
        status = f"⚠️ ยังไม่ครบ (เหลือ {remaining} ชม.)"

    ws.update_cell(row_idx, 6, fmt_time(now))
    ws.update_cell(row_idx, 7, str(hours))
    ws.update_cell(row_idx, 8, status)

    await update.message.reply_text(
        f"👋 ออกงานแล้ว!\n"
        f"👤 {user.full_name}\n"
        f"🕐 เข้า {record['CheckIn']} น. — ออก {fmt_time(now)} น.\n"
        f"⏱ รวม {hours} ชม.\n"
        f"{status}"
    )


async def cmd_mystatus(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    ws = get_worksheet()
    records = ws.get_all_records()
    today = today_str()
    month = today[:7]

    today_rec = None
    month_recs = []

    for r in records:
        if str(r['UserID']) == str(user.id):
            if r['Date'] == today:
                today_rec = r
            if r['Date'].startswith(month):
                month_recs.append(r)

    if today_rec:
        if today_rec['CheckOut']:
            today_text = f"เข้า {today_rec['CheckIn']} น. ออก {today_rec['CheckOut']} น. ({today_rec['Hours']} ชม.)"
        else:
            today_text = f"เข้า {today_rec['CheckIn']} น. (ยังไม่ออก)"
    else:
        today_text = "ยังไม่ได้เข้างาน"

    done_recs = [r for r in month_recs if r['CheckOut']]
    total_days = len(done_recs)
    total_hours = sum(float(r['Hours']) for r in done_recs if r['Hours'])
    complete_days = len([r for r in done_recs if '✅' in str(r['Status'])])

    await update.message.reply_text(
        f"📊 สถิติของ {user.full_name}\n\n"
        f"📅 วันนี้: {today_text}\n\n"
        f"📆 เดือนนี้:\n"
        f"  เข้างาน: {total_days} วัน\n"
        f"  ครบ {REQUIRED_HOURS} ชม.: {complete_days} วัน\n"
        f"  รวม: {round(total_hours, 1)} ชม."
    )


async def cmd_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ คำสั่งนี้สำหรับ admin เท่านั้น")
        return

    ws = get_worksheet()
    records = ws.get_all_records()
    today = today_str()
    today_recs = [r for r in records if r['Date'] == today]

    if not today_recs:
        await update.message.reply_text(f"📋 วันนี้ ({today}) ยังไม่มีใครเข้างานเลย")
        return

    text = f"📋 รายงานวันนี้ ({today})\n\n"
    for r in today_recs:
        if r['CheckOut']:
            detail = f"→ ออก {r['CheckOut']} น. ({r['Hours']} ชม.) {r['Status']}"
        else:
            detail = "→ (ยังไม่ออก)"
        text += f"👤 {r['Name']}\n   เข้า {r['CheckIn']} น. {detail}\n\n"

    await update.message.reply_text(text)


async def cmd_monthly(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ คำสั่งนี้สำหรับ admin เท่านั้น")
        return

    ws = get_worksheet()
    records = ws.get_all_records()
    month = today_str()[:7]
    month_recs = [r for r in records if r['Date'].startswith(month)]

    if not month_recs:
        await update.message.reply_text("📊 เดือนนี้ยังไม่มีข้อมูล")
        return

    users = {}
    for r in month_recs:
        uid = r['UserID']
        if uid not in users:
            users[uid] = {'name': r['Name'], 'days': 0, 'hours': 0.0, 'complete': 0}
        if r['CheckOut']:
            users[uid]['days'] += 1
            users[uid]['hours'] += float(r['Hours']) if r['Hours'] else 0
            if '✅' in str(r['Status']):
                users[uid]['complete'] += 1

    text = f"📊 สรุปเดือน {month}\n\n"
    for data in users.values():
        avg = round(data['hours'] / data['days'], 1) if data['days'] > 0 else 0
        text += (
            f"👤 {data['name']}\n"
            f"   เข้า {data['days']} วัน | ครบ {REQUIRED_HOURS} ชม.: {data['complete']} วัน\n"
            f"   รวม {round(data['hours'], 1)} ชม. | เฉลี่ย {avg} ชม./วัน\n\n"
        )

    await update.message.reply_text(text)


async def cmd_absent(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ คำสั่งนี้สำหรับ admin เท่านั้น")
        return

    ws = get_worksheet()
    records = ws.get_all_records()
    today = today_str()

    all_users = {}
    today_present = set()

    for r in records:
        uid = r['UserID']
        all_users[uid] = r['Name']
        if r['Date'] == today:
            today_present.add(uid)

    absent = {uid: name for uid, name in all_users.items() if uid not in today_present}

    if not absent:
        await update.message.reply_text("✅ วันนี้ทุกคนเข้างานหมดแล้ว!")
        return

    text = f"😴 วันนี้ยังไม่เข้างาน ({today}):\n\n"
    for name in absent.values():
        text += f"• {name}\n"

    await update.message.reply_text(text)


async def remind_checkout(context: ContextTypes.DEFAULT_TYPE):
    ws = get_worksheet()
    records = ws.get_all_records()
    today = today_str()

    for r in records:
        if r['Date'] == today and r['CheckIn'] and not r['CheckOut']:
            try:
                await context.bot.send_message(
                    chat_id=int(r['UserID']),
                    text=f"⏰ อย่าลืม /checkout นะ!\nเข้างานมาตั้งแต่ {r['CheckIn']} น. แล้ว"
                )
            except Exception as e:
                logger.error(f"Reminder failed for {r['UserID']}: {e}")


def main():
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler('start', cmd_start))
    app.add_handler(CommandHandler('help', cmd_help))
    app.add_handler(CommandHandler('checkin', cmd_checkin))
    app.add_handler(CommandHandler('checkout', cmd_checkout))
    app.add_handler(CommandHandler('mystatus', cmd_mystatus))
    app.add_handler(CommandHandler('report', cmd_report))
    app.add_handler(CommandHandler('monthly', cmd_monthly))
    app.add_handler(CommandHandler('absent', cmd_absent))

    # แจ้งเตือน 17:00 น. Bangkok (= 10:00 UTC)
    app.job_queue.run_daily(remind_checkout, time=dtime(10, 0))

    app.run_polling()


if __name__ == '__main__':
    main()
