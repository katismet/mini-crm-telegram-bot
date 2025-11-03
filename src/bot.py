import logging
import telebot
from telebot.types import Message, BotCommand
from pathlib import Path
from dotenv import load_dotenv
import os
from datetime import datetime
from openpyxl import Workbook

from db import (
    init_db, add_user, get_user_by_tg, add_lead, get_leads, get_lead,
    get_interactions, get_tasks, add_interaction, add_task, get_task,
    set_task_status, set_lead_status, ALLOWED_LEAD_STATUSES,
    get_tasks_by_user, log_export,
    # НОВОЕ:
    upsert_service, list_services, link_service, unlink_service, get_lead_services, get_service_by_code,
    get_upcoming_actions,
    get_interactions_by_user, get_lead_services_by_user,
    get_upcoming,
)
from openpyxl import Workbook
from pathlib import Path
from datetime import datetime

BASE_DIR = Path(__file__).resolve().parent.parent

# Пытаемся загрузить .env из корня, затем по умолчанию (текущая директория), затем из src
loaded = False
for p in (BASE_DIR / ".env", None, BASE_DIR / "src" / ".env"):
    if p is None:
        loaded = load_dotenv() or loaded
    else:
        if p.exists():
            loaded = load_dotenv(p) or loaded

if not loaded:
    print("Предупреждение: .env не загружен. Проверь путь mini_crm_bot/.env")

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("Не найден BOT_TOKEN. Проверь содержимое mini_crm_bot/.env")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
telebot.logger.setLevel(logging.INFO)

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

COMMANDS = [
    BotCommand("start", "регистрация"),
    BotCommand("my", "мои заявки (кратко)"),
    BotCommand("myleads", "мои заявки"),
    BotCommand("newlead", "новая заявка (мастер)"),
    BotCommand("lead", "карточка заявки: /lead id"),
    BotCommand("addnote", "заметка: /addnote id текст | дата"),
    BotCommand("addtask", "задача: /addtask id текст | дата"),
    BotCommand("doing", "задача в работе: /doing task_id"),
    BotCommand("done", "закрыть задачу: /done task_id"),
    BotCommand("cancel", "отменить задачу: /cancel task_id"),
    BotCommand("status", "статус заявки: /status id new|in_progress|waiting|done|lost"),
    BotCommand("services", "справочник услуг"),
    BotCommand("svc_add", "добавить услугу"),
    BotCommand("svc_link", "привязать услугу"),
    BotCommand("svc_unlink", "отвязать услугу"),
    BotCommand("next", "ближайшие действия"),
    BotCommand("export", "экспорт в Excel"),
    BotCommand("help", "справка"),
    BotCommand("ping", "проверка связи"),
]
bot.set_my_commands(COMMANDS)

init_db()
print("BOT STARTED")

# ---------- health ----------
@bot.message_handler(commands=['ping'])
def cmd_ping(message: Message):
    bot.reply_to(message, "pong")

# ---------- /start ----------
@bot.message_handler(commands=['start'])
def cmd_start(message: Message):
    add_user(
        tg_user_id=message.from_user.id,
        username=message.from_user.username,
        full_name=(message.from_user.first_name or "")
    )
    bot.reply_to(message, "Вы зарегистрированы. Используйте меню команд или /help.")

# ---------- /newlead wizard ----------
_user_flow = {}

@bot.message_handler(commands=['newlead'])
def cmd_newlead(message: Message):
    msg = bot.reply_to(message, "Опишите, что нужно сделать (заявка):")
    bot.register_next_step_handler(msg, step_need)

def step_need(message: Message):
    _user_flow[message.from_user.id] = {"need_text": message.text.strip()}
    msg = bot.reply_to(message, "Приоритет: low / normal / high")
    bot.register_next_step_handler(msg, step_priority)

def step_priority(message: Message):
    val = (message.text or "").strip().lower()
    if val not in ("low", "normal", "high"):
        msg = bot.reply_to(message, "Неверное значение. Введите: low / normal / high")
        return bot.register_next_step_handler(msg, step_priority)
    _user_flow[message.from_user.id]["priority"] = val
    msg = bot.reply_to(message, "Бюджет (число, можно пустым сообщением):")
    bot.register_next_step_handler(msg, step_budget)

def step_budget(message: Message):
    txt = (message.text or "").strip()
    budget = None
    if txt:
        if not txt.isdigit():
            msg = bot.reply_to(message, "Введите число или оставьте пустым.")
            return bot.register_next_step_handler(msg, step_budget)
        budget = int(txt)
    _user_flow[message.from_user.id]["budget"] = budget
    msg = bot.reply_to(message, "Срок (ГГГГ-ММ-ДД, можно пусто):")
    bot.register_next_step_handler(msg, step_deadline)

def step_deadline(message: Message):
    deadline = (message.text or "").strip() or None
    flow = _user_flow.get(message.from_user.id, {})
    need_text = flow.get("need_text")
    priority = flow.get("priority", "normal")
    budget = flow.get("budget")
    user = get_user_by_tg(message.from_user.id)
    lead_id = add_lead(user['id'], need_text, priority, budget, deadline)
    _user_flow.pop(message.from_user.id, None)
    bot.reply_to(message, f"Заявка сохранена: #{lead_id}")

# ---------- /myleads ----------
@bot.message_handler(commands=['myleads'])
def cmd_myleads(message: Message):
    user = get_user_by_tg(message.from_user.id)
    if not user:
        return bot.reply_to(message, "Сначала /start")
    rows = get_leads(user['id'])
    if not rows:
        return bot.reply_to(message, "Заявок нет.")
    out = ["Ваши заявки:"]
    for r in rows:
        out.append(f"#{r['id']} — {r['need_text']} | priority={r['priority']} | status={r['status']} | budget={r['budget_real']} | deadline={r['deadline']}")
    bot.reply_to(message, "\n".join(out))

# ---------- /my (алиас для /myleads) ----------
@bot.message_handler(commands=['my'])
def cmd_my(message: Message):
    return cmd_myleads(message)

# ---------- /lead <id> ----------
@bot.message_handler(commands=['lead'])
def cmd_lead(message: Message):
    parts = (message.text or "").strip().split(maxsplit=1)
    if len(parts) < 2 or not parts[1].isdigit():
        return bot.reply_to(message, "Формат: /lead &lt;id&gt;")
    lead_id = int(parts[1])
    row = get_lead(lead_id)
    if not row:
        return bot.reply_to(message, "Заявка не найдена.")
    lines = [
        f"<b>Заявка #{row['id']}</b>",
        f"Текст: {row['need_text']}",
        f"Приоритет: {row['priority']}",
        f"Статус: {row['status']}",
        f"Бюджет: {row['budget_real']}",
        f"Срок: {row['deadline']}",
        f"Создано: {row['created_at']}",
    ]
    notes = get_interactions(lead_id, limit=3)
    if notes:
        lines.append("\n<b>Последние заметки:</b>")
        for n in notes:
            lines.append(f"• {n['created_at']}: {n['note']}")
    
    # показываем следующий шаг, если есть
    nexts = [n for n in notes if n['next_action_at']]
    if nexts:
        lines.append("\n<b>Ближайшие действия:</b>")
        for n in sorted(nexts, key=lambda x: x['next_action_at'])[:3]:
            lines.append(f"• {n['next_action_at']} — {n['note']}")
    
    tasks = get_tasks(lead_id, limit=5)
    if tasks:
        lines.append("\n<b>Задачи:</b>")
        for t in tasks:
            due = t['due_at'] or "—"
            lines.append(f"• [#{t['id']}] [{t['status']}] {t['title']} (до {due})")
    
    svcs = get_lead_services(lead_id)
    if svcs:
        lines.append("\n<b>Услуги:</b>")
        for s in svcs:
            unit_price = s["price"] if s["price"] is not None else s["base_price"]
            unit_price = unit_price if unit_price is not None else "—"
            lines.append(f"• {s['code']} — {s['name']} ×{s['qty']} (цена: {unit_price})")
    
    bot.reply_to(message, "\n".join(lines))

# ---------- /addnote <lead_id> <текст [| YYYY-MM-DDTHH:MM]> ----------
@bot.message_handler(commands=['addnote'])
def cmd_addnote(message: Message):
    text = (message.text or "").strip()
    parts = text.split(maxsplit=2)
    if len(parts) < 3 or not parts[1].isdigit():
        return bot.reply_to(message, "Формат: /addnote &lt;id&gt; &lt;текст&gt;  или  /addnote &lt;id&gt; &lt;текст&gt; | YYYY-MM-DDTHH:MM")
    lead_id = int(parts[1])
    payload = parts[2]
    if "|" in payload:
        note, next_action = [p.strip() for p in payload.split("|", 1)]
        next_action_at = next_action if next_action else None
    else:
        note = payload.strip()
        next_action_at = None
    row = get_lead(lead_id)
    if not row:
        return bot.reply_to(message, "Заявка не найдена.")
    add_interaction(lead_id, note, "telegram", next_action_at)
    bot.reply_to(message, f"Заметка добавлена к заявке #{lead_id}.")

# ---------- /addtask <lead_id> <текст [| YYYY-MM-DD]> ----------
@bot.message_handler(commands=['addtask'])
def cmd_addtask(message: Message):
    text = (message.text or "").strip()
    parts = text.split(maxsplit=2)
    if len(parts) < 3 or not parts[1].isdigit():
        return bot.reply_to(message, "Формат: /addtask &lt;id&gt; &lt;текст&gt;  или  /addtask &lt;id&gt; &lt;текст&gt; | YYYY-MM-DD")
    lead_id = int(parts[1])
    payload = parts[2]
    if "|" in payload:
        title, due = [p.strip() for p in payload.split("|", 1)]
        due_at = due if due else None
    else:
        title = payload.strip()
        due_at = None
    row = get_lead(lead_id)
    if not row:
        return bot.reply_to(message, "Заявка не найдена.")
    task_id = add_task(lead_id, title, due_at)
    bot.reply_to(message, f"Задача добавлена к заявке #{lead_id}: [#{task_id}] {title}" + (f" (до {due_at})" if due_at else ""))

# ---------- /done <task_id> ----------
@bot.message_handler(commands=['done'])
def cmd_done(message: Message):
    parts = (message.text or "").strip().split(maxsplit=1)
    if len(parts) < 2 or not parts[1].isdigit():
        return bot.reply_to(message, "Формат: /done &lt;task_id&gt;")
    task_id = int(parts[1])
    task = get_task(task_id)
    if not task:
        return bot.reply_to(message, "Задача не найдена.")
    set_task_status(task_id, "done")
    bot.reply_to(message, f"Задача #{task_id} закрыта.")

# ---------- /status <lead_id> <status> ----------
@bot.message_handler(commands=['status'])
def cmd_status(message: Message):
    parts = (message.text or "").strip().split(maxsplit=2)
    if len(parts) < 3 or not parts[1].isdigit():
        return bot.reply_to(message, "Формат: /status &lt;lead_id&gt; &lt;new|in_progress|waiting|done|lost&gt;")

    lead_id = int(parts[1])
    new_status = parts[2].strip().lower()
    if new_status not in ALLOWED_LEAD_STATUSES:
        return bot.reply_to(message, "Недопустимый статус: new, in_progress, waiting, done, lost")

    if not get_lead(lead_id):
        return bot.reply_to(message, "Заявка не найдена.")

    set_lead_status(lead_id, new_status)
    bot.reply_to(message, f"Статус заявки #{lead_id} изменён на {new_status}.")

# ---------- /export ----------
@bot.message_handler(commands=['export'])
def cmd_export(message: Message):
    user = get_user_by_tg(message.from_user.id)
    if not user:
        return bot.reply_to(message, "Сначала /start")

    leads = get_leads(user['id'])
    tasks = get_tasks_by_user(user['id'])
    notes = get_interactions_by_user(user['id'])
    svcmap = get_lead_services_by_user(user['id'])

    if not (leads or tasks or notes or svcmap):
        return bot.reply_to(message, "Нет данных для экспорта.")

    base_dir = Path(__file__).resolve().parent.parent / "data"
    export_dir = base_dir / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fpath = export_dir / f"export_u{user['id']}_{ts}.xlsx"

    wb = Workbook()

    # Leads
    sh_leads = wb.active
    sh_leads.title = "Leads"
    sh_leads.append(["id","need_text","priority","status","budget_real","deadline","created_at"])
    for r in leads:
        sh_leads.append([r["id"], r["need_text"], r["priority"], r["status"], r["budget_real"], r["deadline"], r["created_at"]])

    # Tasks
    sh_tasks = wb.create_sheet("Tasks")
    sh_tasks.append(["id","lead_id","title","due_at","status","created_at"])
    for t in tasks:
        sh_tasks.append([t["id"], t["lead_id"], t["title"], t["due_at"], t["status"], t["created_at"]])

    # Notes (interactions)
    sh_notes = wb.create_sheet("Notes")
    sh_notes.append(["id","lead_id","channel","note","next_action_at","created_at"])
    for n in notes:
        sh_notes.append([n["id"], n["lead_id"], n["channel"], n["note"], n["next_action_at"], n["created_at"]])

    # Services (lead_services)
    sh_sv = wb.create_sheet("Services")
    sh_sv.append(["lead_id","service_code","service_name","qty","price","base_price"])
    for s in svcmap:
        sh_sv.append([s["lead_id"], s["code"], s["name"], s["qty"], s["price"], s["base_price"]])

    wb.save(fpath)
    log_export("full", str(fpath))
    with open(fpath, "rb") as doc:
        bot.send_document(message.chat.id, doc, caption=f"Экспорт: Leads/Tasks/Notes/Services ({ts})")

# ---------- /services ----------
@bot.message_handler(commands=['services'])
def cmd_services(message: Message):
    rows = list_services()
    if not rows:
        return bot.reply_to(message, "Справочник пуст. Добавь услугу: /svc_add &lt;code&gt; &lt;name&gt; [| price]")
    out = ["Справочник услуг:"]
    for r in rows:
        price = r["base_price"] if r["base_price"] is not None else "—"
        out.append(f"{r['code']} — {r['name']} (баз. цена: {price})")
    bot.reply_to(message, "\n".join(out))

# ---------- /svc_add ----------
@bot.message_handler(commands=['svc_add'])
def cmd_svc_add(message: Message):
    # Формат: /svc_add <code> <name>  или  /svc_add <code> <name> | price
    text = (message.text or "").strip()
    parts = text.split(maxsplit=2)
    if len(parts) < 3:
        return bot.reply_to(message, "Формат: /svc_add &lt;code&gt; &lt;name&gt;  или  /svc_add &lt;code&gt; &lt;name&gt; | price")
    code = parts[1].strip().lower()
    payload = parts[2].strip()
    if "|" in payload:
        name, price_s = [p.strip() for p in payload.split("|", 1)]
        base_price = int(price_s) if price_s.isdigit() else None
    else:
        name, base_price = payload, None
    upsert_service(code, name, base_price)
    bot.reply_to(message, f"Услуга сохранена: {code} — {name}" + (f" (база: {base_price})" if base_price is not None else ""))

# ---------- /svc_link ----------
@bot.message_handler(commands=['svc_link'])
def cmd_svc_link(message: Message):
    # Формат: /svc_link <lead_id> <code> [qty] [price]
    text = (message.text or "").strip()
    parts = text.split()
    if len(parts) < 3 or (not parts[1].isdigit()):
        return bot.reply_to(message, "Формат: /svc_link &lt;lead_id&gt; &lt;code&gt; [qty] [price]")
    lead_id = int(parts[1])
    code = parts[2].strip().lower()
    qty = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 1
    price = int(parts[4]) if len(parts) >= 5 and parts[4].isdigit() else None
    if not get_lead(lead_id):
        return bot.reply_to(message, "Заявка не найдена.")
    if not get_service_by_code(code):
        return bot.reply_to(message, "Услуга не найдена. Сначала добавь через /svc_add.")
    link_service(lead_id, code, qty, price)
    bot.reply_to(message, f"Услуга {code} привязана к заявке #{lead_id} (qty={qty}" + (f", price={price}" if price is not None else "") + ").")

# ---------- /svc_unlink ----------
@bot.message_handler(commands=['svc_unlink'])
def cmd_svc_unlink(message: Message):
    # Формат: /svc_unlink <lead_id> <code>
    text = (message.text or "").strip()
    parts = text.split()
    if len(parts) < 3 or (not parts[1].isdigit()):
        return bot.reply_to(message, "Формат: /svc_unlink &lt;lead_id&gt; &lt;code&gt;")
    lead_id = int(parts[1])
    code = parts[2].strip().lower()
    if not get_lead(lead_id):
        return bot.reply_to(message, "Заявка не найдена.")
    deleted = unlink_service(lead_id, code)
    if not deleted:
        return bot.reply_to(message, "Связь не найдена.")
    bot.reply_to(message, f"Услуга {code} отвязана от заявки #{lead_id}.")

# ---------- /doing <task_id> ----------
@bot.message_handler(commands=['doing'])
def cmd_doing(message: Message):
    parts = (message.text or "").strip().split(maxsplit=1)
    if len(parts) < 2 or not parts[1].isdigit():
        return bot.reply_to(message, "Формат: /doing &lt;task_id&gt;")
    task_id = int(parts[1])
    if not get_task(task_id):
        return bot.reply_to(message, "Задача не найдена.")
    set_task_status(task_id, "doing")
    bot.reply_to(message, f"Задача #{task_id} переведена в doing.")

# ---------- /cancel <task_id> ----------
@bot.message_handler(commands=['cancel'])
def cmd_cancel(message: Message):
    parts = (message.text or "").strip().split(maxsplit=1)
    if len(parts) < 2 or not parts[1].isdigit():
        return bot.reply_to(message, "Формат: /cancel &lt;task_id&gt;")
    task_id = int(parts[1])
    if not get_task(task_id):
        return bot.reply_to(message, "Задача не найдена.")
    set_task_status(task_id, "cancelled")
    bot.reply_to(message, f"Задача #{task_id} отменена (cancelled).")

# ---------- /next ----------
@bot.message_handler(commands=['next'])
def cmd_next(message: Message):
    # Формат: /next [N], по умолчанию 10
    parts = (message.text or "").strip().split(maxsplit=1)
    limit = 10
    if len(parts) == 2 and parts[1].isdigit():
        limit = min(50, max(1, int(parts[1])))

    user = get_user_by_tg(message.from_user.id)
    if not user:
        return bot.reply_to(message, "Сначала /start")

    rows = get_upcoming(user['id'], limit=limit)
    if not rows:
        return bot.reply_to(message, "Запланированных действий нет.")

    out = [f"Ближайшие действия (топ {limit}):"]
    for r in rows:
        kind = r["kind"]
        when = r["when_at"]
        lead_id = r["lead_id"]
        title = r["title"]
        if kind == "task":
            out.append(f"{when} [TASK] l#{lead_id} t#{r['task_id']} — {title}")
        else:
            out.append(f"{when} [NEXT] l#{lead_id} — {title}")
    bot.reply_to(message, "\n".join(out))

# ---------- /help ----------
@bot.message_handler(commands=['help'])
def cmd_help(message: Message):
    text = (
        "<b>Команды бота</b>\n"
        "/start — регистрация\n"
        "/my, /myleads — мои заявки\n"
        "/newlead — новая заявка (мастер)\n"
        "/lead &lt;id&gt; — карточка заявки\n"
        "/addnote &lt;id&gt; &lt;текст&gt; | YYYY-MM-DDTHH:MM — добавить заметку\n"
        "/addtask &lt;id&gt; &lt;текст&gt; | YYYY-MM-DD — добавить задачу\n"
        "/doing &lt;task_id&gt;, /done &lt;task_id&gt;, /cancel &lt;task_id&gt; — статусы задач\n"
        "/status &lt;lead_id&gt; &lt;new|in_progress|waiting|done|lost&gt; — статус заявки\n"
        "/services — список услуг, /svc_add, /svc_link, /svc_unlink — управление услугами\n"
        "/next [N] — ближайшие действия (заметки с датой и задачи со сроком)\n"
        "/export — выгрузка в Excel\n"
        "/ping — проверка связи"
    )
    bot.reply_to(message, text)

if __name__ == "__main__":
    bot.polling(non_stop=True, interval=0, timeout=20)
