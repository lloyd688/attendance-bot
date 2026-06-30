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
from telegram.constants import ParseMode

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
    creds_json = os.environ.get('GOOGLE_CREDS_JSON')
    if creds_json:
        creds_dict = json.loads(creds_json)
        creds = Credentials.from_service_account_info(creds_dict, scopes=SCOPES)
    else:
        creds_path = os.path.join(os.path.dirname(__file__), 'creds.json')
        creds = Credentials.from_service_account_file(creds_path, scopes=SCOPES)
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


def fmt_date(dt):
    days = ['จันทร์','อังคาร','พุธ','พฤหัส','ศุกร์','เสาร์','อาทิตย์']
    return f"{days[dt.weekday()]} {dt.strftime('%d/%m/%Y')}"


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
    now = now_bkk()
    text = (
        f"┌─────────────────────\n"
        f"│ 🏢 <b>ระบบเข้า-ออกงาน</b>\n"
        f"│ 📅 {fmt_date(now)}  🕐 {fmt_time(now)} น.\n"
        f"└─────────────────────\n\n"
        f"👤 <b>สมาชิก:</b>\n"
        f"  /checkin — เข้างาน\n"
        f"  /checkout — ออกงาน\n"
        f"  /mystatus — ดูสถิติตัวเอง\n\n"
        f"👑 <b>Admin:</b>\n"
        f"  /report — รายงานวันนี้\n"
        f"  /monthly — สรุปรายเดือน\n"
        f"  /absent — ใครยังไม่เข้างาน"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)


async def cmd_checkin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    try:
        ws = get_worksheet()
        row_idx, record = find_today_record(ws, user.id)
        now = now_bkk()

        if record and record['CheckIn']:
            text = (
                f"┌─────────────────────\n"
                f"│ ⚠️ <b>เข้างานแล้ว!</b>\n"
                f"└─────────────────────\n\n"
                f"👤 {user.full_name}\n"
                f"🕐 เข้างานตั้งแต่ <b>{record['CheckIn']} น.</b>\n\n"
                f"กด /checkout เมื่อเลิกงาน"
            )
            await update.message.reply_text(text, parse_mode=ParseMode.HTML)
            return

        ws.append_row([
            today_str(), str(user.id), user.username or '',
            user.full_name, fmt_time(now), '', '', 'กำลังทำงาน'
        ])

        text = (
            f"┌─────────────────────\n"
            f"│ ✅ <b>เข้างานสำเร็จ!</b>\n"
            f"└─────────────────────\n\n"
            f"👤 <b>{user.full_name}</b>\n"
            f"📅 {fmt_date(now)}\n"
            f"🕐 เวลาเข้า: <b>{fmt_time(now)} น.</b>\n"
            f"🎯 เป้าหมาย: ทำงานให้ครบ <b>{REQUIRED_HOURS} ชม.</b>\n"
            f"⏰ เลิกงาน: ประมาณ <b>{(now.hour + REQUIRED_HOURS) % 24:02d}:{now.strftime('%M')} น.</b>"
        )
        await update.message.reply_text(text, parse_mode=ParseMode.HTML)

    except Exception as e:
        logger.error(f"checkin error: {e}")
        await update.message.reply_text(f"❌ เกิดข้อผิดพลาด: {e}")


async def cmd_checkout(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    try:
        ws = get_worksheet()
        row_idx, record = find_today_record(ws, user.id)
        now = now_bkk()

        if not record or not record['CheckIn']:
            await update.message.reply_text(
                "┌─────────────────────\n"
                "│ ❌ ยังไม่ได้เข้างาน!\n"
                "└─────────────────────\n\n"
                "กด /checkin ก่อนนะ",
                parse_mode=ParseMode.HTML
            )
            return

        if record['CheckOut']:
            text = (
                f"┌─────────────────────\n"
                f"│ ⚠️ <b>ออกงานแล้ว!</b>\n"
                f"└─────────────────────\n\n"
                f"👤 {user.full_name}\n"
                f"⏱ วันนี้ทำงาน <b>{record['Hours']} ชม.</b> แล้ว"
            )
            await update.message.reply_text(text, parse_mode=ParseMode.HTML)
            return

        checkin_dt = TZ.localize(datetime.strptime(f"{today_str()} {record['CheckIn']}", '%Y-%m-%d %H:%M'))
        hours = round((now - checkin_dt).total_seconds() / 3600, 2)

        if hours >= REQUIRED_HOURS:
            status_icon = "✅"
            status_text = f"ครบ {REQUIRED_HOURS} ชม. แล้ว! ยอดเยี่ยม 🎉"
            status_db = f"✅ ครบ {REQUIRED_HOURS} ชม."
        else:
            remaining = round(REQUIRED_HOURS - hours, 1)
            status_icon = "⚠️"
            status_text = f"ยังไม่ครบ เหลือ {remaining} ชม."
            status_db = f"⚠️ ยังไม่ครบ (เหลือ {remaining} ชม.)"

        ws.update_cell(row_idx, 6, fmt_time(now))
        ws.update_cell(row_idx, 7, str(hours))
        ws.update_cell(row_idx, 8, status_db)

        text = (
            f"┌─────────────────────\n"
            f"│ 👋 <b>ออกงานสำเร็จ!</b>\n"
            f"└─────────────────────\n\n"
            f"👤 <b>{user.full_name}</b>\n"
            f"📅 {fmt_date(now)}\n"
            f"🟢 เข้างาน: <b>{record['CheckIn']} น.</b>\n"
            f"🔴 ออกงาน: <b>{fmt_time(now)} น.</b>\n"
            f"⏱ รวม: <b>{hours} ชม.</b>\n\n"
            f"{status_icon} {status_text}"
        )
        await update.message.reply_text(text, parse_mode=ParseMode.HTML)

    except Exception as e:
        logger.error(f"checkout error: {e}")
        await update.message.reply_text(f"❌ เกิดข้อผิดพลาด: {e}")


async def cmd_mystatus(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    try:
        ws = get_worksheet()
        records = ws.get_all_records()
        today = today_str()
        month = today[:7]
        now = now_bkk()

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
                today_text = f"เข้า {today_rec['CheckIn']} น. | ออก {today_rec['CheckOut']} น.\n  ⏱ {today_rec['Hours']} ชม. | {today_rec['Status']}"
            else:
                today_text = f"เข้า {today_rec['CheckIn']} น. | ยังไม่ออก"
        else:
            today_text = "ยังไม่ได้เข้างาน"

        done_recs = [r for r in month_recs if r['CheckOut']]
        total_days = len(done_recs)
        total_hours = sum(float(r['Hours']) for r in done_recs if r['Hours'])
        complete_days = len([r for r in done_recs if '✅' in str(r['Status'])])

        text = (
            f"┌─────────────────────\n"
            f"│ 📊 <b>สถิติของคุณ</b>\n"
            f"└─────────────────────\n\n"
            f"👤 <b>{user.full_name}</b>\n\n"
            f"📅 <b>วันนี้:</b>\n  {today_text}\n\n"
            f"📆 <b>เดือน {month}:</b>\n"
            f"  📌 เข้างาน: <b>{total_days} วัน</b>\n"
            f"  ✅ ครบ {REQUIRED_HOURS} ชม.: <b>{complete_days} วัน</b>\n"
            f"  ⏱ รวมชั่วโมง: <b>{round(total_hours, 1)} ชม.</b>"
        )
        await update.message.reply_text(text, parse_mode=ParseMode.HTML)

    except Exception as e:
        logger.error(f"mystatus error: {e}")
        await update.message.reply_text(f"❌ เกิดข้อผิดพลาด: {e}")


async def cmd_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ คำสั่งนี้สำหรับ admin เท่านั้น")
        return
    try:
        ws = get_worksheet()
        records = ws.get_all_records()
        today = today_str()
        today_recs = [r for r in records if r['Date'] == today]
        now = now_bkk()

        text = (
            f"┌─────────────────────\n"
            f"│ 📋 <b>รายงานวันนี้</b>\n"
            f"│ {fmt_date(now)}\n"
            f"└─────────────────────\n\n"
        )

        if not today_recs:
            text += "ยังไม่มีใครเข้างานเลย 😴"
        else:
            for r in today_recs:
                if r['CheckOut']:
                    detail = f"🔴 ออก {r['CheckOut']} น. ({r['Hours']} ชม.) {r['Status']}"
                else:
                    detail = "🟢 กำลังทำงานอยู่"
                text += f"👤 <b>{r['Name']}</b>\n  เข้า {r['CheckIn']} น. | {detail}\n\n"

        await update.message.reply_text(text, parse_mode=ParseMode.HTML)

    except Exception as e:
        logger.error(f"report error: {e}")
        await update.message.reply_text(f"❌ เกิดข้อผิดพลาด: {e}")


async def cmd_monthly(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ คำสั่งนี้สำหรับ admin เท่านั้น")
        return
    try:
        ws = get_worksheet()
        records = ws.get_all_records()
        month = today_str()[:7]
        month_recs = [r for r in records if r['Date'].startswith(month)]

        text = (
            f"┌─────────────────────\n"
            f"│ 📊 <b>สรุปเดือน {month}</b>\n"
            f"└─────────────────────\n\n"
        )

        if not month_recs:
            text += "ยังไม่มีข้อมูลเดือนนี้"
        else:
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

            for data in users.values():
                avg = round(data['hours'] / data['days'], 1) if data['days'] > 0 else 0
                text += (
                    f"👤 <b>{data['name']}</b>\n"
                    f"  📌 {data['days']} วัน | ✅ ครบ: {data['complete']} วัน\n"
                    f"  ⏱ {round(data['hours'], 1)} ชม. | เฉลี่ย {avg} ชม./วัน\n\n"
                )

        await update.message.reply_text(text, parse_mode=ParseMode.HTML)

    except Exception as e:
        logger.error(f"monthly error: {e}")
        await update.message.reply_text(f"❌ เกิดข้อผิดพลาด: {e}")


async def cmd_absent(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ คำสั่งนี้สำหรับ admin เท่านั้น")
        return
    try:
        ws = get_worksheet()
        records = ws.get_all_records()
        today = today_str()
        now = now_bkk()

        all_users = {}
        today_present = set()

        for r in records:
            uid = r['UserID']
            all_users[uid] = r['Name']
            if r['Date'] == today:
                today_present.add(uid)

        absent = {uid: name for uid, name in all_users.items() if uid not in today_present}

        text = (
            f"┌─────────────────────\n"
            f"│ 😴 <b>ยังไม่เข้างาน</b>\n"
            f"│ {fmt_date(now)}\n"
            f"└─────────────────────\n\n"
        )

        if not absent:
            text = "✅ วันนี้ทุกคนเข้างานหมดแล้ว! 🎉"
        else:
            for name in absent.values():
                text += f"• {name}\n"

        await update.message.reply_text(text, parse_mode=ParseMode.HTML)

    except Exception as e:
        logger.error(f"absent error: {e}")
        await update.message.reply_text(f"❌ เกิดข้อผิดพลาด: {e}")


async def remind_checkout(context: ContextTypes.DEFAULT_TYPE):
    try:
        ws = get_worksheet()
        records = ws.get_all_records()
        today = today_str()

        for r in records:
            if r['Date'] == today and r['CheckIn'] and not r['CheckOut']:
                try:
                    await context.bot.send_message(
                        chat_id=int(r['UserID']),
                        text=(
                            f"⏰ <b>อย่าลืม /checkout นะ!</b>\n\n"
                            f"👤 {r['Name']}\n"
                            f"🟢 เข้างานตั้งแต่ {r['CheckIn']} น. แล้ว"
                        ),
                        parse_mode=ParseMode.HTML
                    )
                except Exception as e:
                    logger.error(f"Reminder failed for {r['UserID']}: {e}")
    except Exception as e:
        logger.error(f"remind_checkout error: {e}")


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
