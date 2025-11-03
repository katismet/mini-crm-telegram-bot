import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "app.sqlite3"

def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tg_user_id INTEGER UNIQUE NOT NULL,
  username TEXT,
  full_name TEXT,
  phone TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS leads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  need_text TEXT NOT NULL,
  priority TEXT CHECK(priority IN ('low','normal','high')) DEFAULT 'normal',
  status TEXT CHECK(status IN ('new','in_progress','waiting','done','lost')) DEFAULT 'new',
  budget_real INTEGER,
  deadline TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT,
  FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS interactions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id INTEGER NOT NULL,
  channel TEXT DEFAULT 'telegram',
  note TEXT NOT NULL,
  next_action_at TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY(lead_id) REFERENCES leads(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id INTEGER NOT NULL,
  title TEXT NOT NULL,
  due_at TEXT,
  status TEXT CHECK(status IN ('todo','doing','done','cancelled')) DEFAULT 'todo',
  created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY(lead_id) REFERENCES leads(id) ON DELETE CASCADE
);

-- НОВОЕ: справочник услуг
CREATE TABLE IF NOT EXISTS services (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  base_price INTEGER
);

-- НОВОЕ: связь заявок и услуг
CREATE TABLE IF NOT EXISTS lead_services (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id INTEGER NOT NULL,
  service_id INTEGER NOT NULL,
  qty INTEGER DEFAULT 1,
  price INTEGER,
  FOREIGN KEY(lead_id) REFERENCES leads(id) ON DELETE CASCADE,
  FOREIGN KEY(service_id) REFERENCES services(id) ON DELETE CASCADE,
  UNIQUE(lead_id, service_id)
);

CREATE INDEX IF NOT EXISTS idx_leads_user_id ON leads(user_id);
CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
CREATE INDEX IF NOT EXISTS idx_leads_priority ON leads(priority);
CREATE INDEX IF NOT EXISTS idx_interactions_lead_id ON interactions(lead_id);
CREATE INDEX IF NOT EXISTS idx_tasks_lead_id ON tasks(lead_id);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
"""

def init_db():
    with get_conn() as conn:
        conn.executescript(SCHEMA_SQL)
        conn.commit()

def add_user(tg_user_id, username=None, full_name=None, phone=None):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT OR IGNORE INTO users (tg_user_id, username, full_name, phone) VALUES (?,?,?,?)",
            (tg_user_id, username, full_name, phone),
        )
        conn.commit()

def get_user_by_tg(tg_user_id):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE tg_user_id=?", (tg_user_id,))
        return cur.fetchone()

def add_lead(user_id, need_text, priority="normal", budget=None, deadline=None):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO leads (user_id, need_text, priority, budget_real, deadline) VALUES (?,?,?,?,?)",
            (user_id, need_text, priority, budget, deadline),
        )
        conn.commit()
        return cur.lastrowid

def get_leads(user_id):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM leads WHERE user_id=? ORDER BY id DESC", (user_id,))
        return cur.fetchall()
def get_lead(lead_id: int):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM leads WHERE id=?", (lead_id,))
        return cur.fetchone()

def get_interactions(lead_id: int, limit: int = 5):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM interactions WHERE lead_id=? ORDER BY id DESC LIMIT ?",
            (lead_id, limit),
        )
        return cur.fetchall()

def get_tasks(lead_id: int, limit: int = 5):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT * FROM tasks
            WHERE lead_id=?
            ORDER BY
              CASE status WHEN 'todo' THEN 0 WHEN 'doing' THEN 1 WHEN 'done' THEN 2 ELSE 3 END,
              COALESCE(due_at, '9999-12-31'),
              id DESC
            LIMIT ?
            """,
            (lead_id, limit),
        )
        return cur.fetchall()
def add_interaction(lead_id: int, note: str, channel: str = "telegram", next_action_at: str | None = None):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO interactions (lead_id, channel, note, next_action_at) VALUES (?, ?, ?, ?)",
            (lead_id, channel, note, next_action_at),
        )
        conn.commit()
        return cur.lastrowid

def add_task(lead_id: int, title: str, due_at: str | None = None):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO tasks (lead_id, title, due_at, status) VALUES (?,?,?, 'todo')",
            (lead_id, title, due_at),
        )
        conn.commit()
        return cur.lastrowid

def get_task(task_id: int):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM tasks WHERE id=?", (task_id,))
        return cur.fetchone()

def set_task_status(task_id: int, status: str):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("UPDATE tasks SET status=? WHERE id=?", (status, task_id))
        conn.commit()
        return cur.rowcount

ALLOWED_LEAD_STATUSES = ("new","in_progress","waiting","done","lost")

def set_lead_status(lead_id: int, new_status: str) -> int:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE leads SET status=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (new_status, lead_id),
        )
        conn.commit()
        return cur.rowcount

# --- экспорт ---
def ensure_exports_table():
    with get_conn() as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS exports (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          kind TEXT CHECK(kind IN ('users','leads','tasks','full')) NOT NULL,
          file_path TEXT NOT NULL,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)
        conn.commit()

def log_export(kind: str, file_path: str):
    ensure_exports_table()
    with get_conn() as conn:
        conn.execute("INSERT INTO exports (kind, file_path) VALUES (?,?)", (kind, file_path))
        conn.commit()

def get_tasks_by_user(user_id: int):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT t.*
            FROM tasks t
            JOIN leads l ON l.id = t.lead_id
            WHERE l.user_id = ?
            ORDER BY
              CASE t.status WHEN 'todo' THEN 0 WHEN 'doing' THEN 1 WHEN 'done' THEN 2 ELSE 3 END,
              COALESCE(t.due_at, '9999-12-31'),
              t.id DESC
        """, (user_id,))
        return cur.fetchall()

# --- услуги ---
def upsert_service(code: str, name: str, base_price: int | None = None):
    code = code.strip().lower()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO services (code, name, base_price)
            VALUES (?, ?, ?)
            ON CONFLICT(code) DO UPDATE SET
              name=excluded.name,
              base_price=excluded.base_price
            """,
            (code, name.strip(), base_price),
        )
        conn.commit()

def get_service_by_code(code: str):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM services WHERE code=?", (code.strip().lower(),))
        return cur.fetchone()

def list_services():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM services ORDER BY code")
        return cur.fetchall()

def link_service(lead_id: int, code: str, qty: int = 1, price: int | None = None) -> int:
    svc = get_service_by_code(code)
    if not svc:
        return 0
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO lead_services (lead_id, service_id, qty, price)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(lead_id, service_id) DO UPDATE SET
              qty=excluded.qty,
              price=excluded.price
            """,
            (lead_id, svc["id"], qty, price),
        )
        conn.commit()
        return 1

def unlink_service(lead_id: int, code: str) -> int:
    svc = get_service_by_code(code)
    if not svc:
        return 0
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "DELETE FROM lead_services WHERE lead_id=? AND service_id=?",
            (lead_id, svc["id"]),
        )
        conn.commit()
        return cur.rowcount

def get_lead_services(lead_id: int):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT ls.lead_id, ls.qty, ls.price,
                   s.code, s.name, s.base_price
            FROM lead_services ls
            JOIN services s ON s.id = ls.service_id
            WHERE ls.lead_id=?
            ORDER BY s.code
            """,
            (lead_id,),
        )
        return cur.fetchall()

def get_upcoming_actions(user_id: int, limit: int = 10):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT i.id, i.lead_id, i.note, i.next_action_at, i.created_at,
                   l.need_text
            FROM interactions i
            JOIN leads l ON l.id = i.lead_id
            WHERE l.user_id = ?
              AND i.next_action_at IS NOT NULL
              AND i.next_action_at <> ''
            ORDER BY i.next_action_at ASC
            LIMIT ?
            """,
            (user_id, limit),
        )
        return cur.fetchall()

def get_interactions_by_user(user_id: int):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT i.id, i.lead_id, i.channel, i.note, i.next_action_at, i.created_at
            FROM interactions i
            JOIN leads l ON l.id = i.lead_id
            WHERE l.user_id = ?
            ORDER BY i.id DESC
        """, (user_id,))
        return cur.fetchall()

def get_lead_services_by_user(user_id: int):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT ls.lead_id, ls.qty, ls.price,
                   s.code, s.name, s.base_price
            FROM lead_services ls
            JOIN leads l ON l.id = ls.lead_id
            JOIN services s ON s.id = ls.service_id
            WHERE l.user_id = ?
            ORDER BY ls.lead_id, s.code
        """, (user_id,))
        return cur.fetchall()

def get_upcoming(user_id: int, limit: int = 10):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT kind, when_at, lead_id, task_id, title FROM (
                SELECT
                    'next' AS kind,
                    i.next_action_at AS when_at,
                    i.lead_id AS lead_id,
                    NULL AS task_id,
                    i.note AS title
                FROM interactions i
                JOIN leads l ON l.id = i.lead_id
                WHERE l.user_id = ?
                  AND i.next_action_at IS NOT NULL
                  AND i.next_action_at <> ''
                UNION ALL
                SELECT
                    'task' AS kind,
                    t.due_at AS when_at,
                    t.lead_id AS lead_id,
                    t.id AS task_id,
                    t.title AS title
                FROM tasks t
                JOIN leads l ON l.id = t.lead_id
                WHERE l.user_id = ?
                  AND t.due_at IS NOT NULL
                  AND t.due_at <> ''
                  AND t.status IN ('todo','doing')
            )
            WHERE when_at IS NOT NULL AND when_at <> ''
            ORDER BY when_at ASC
            LIMIT ?
            """,
            (user_id, user_id, int(limit)),
        )
        return cur.fetchall()
