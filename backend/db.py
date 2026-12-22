"""SQLite database layer."""
import os, sqlite3

PATH = os.environ.get("WEATHERGPT_DB", os.path.join(os.path.dirname(__file__), "weathergpt.db"))
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, pw_hash TEXT, salt TEXT,
  created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, user_id INTEGER, role TEXT, content TEXT,
  created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS locations(id INTEGER PRIMARY KEY, user_id INTEGER, name TEXT, lat REAL, lon REAL,
  UNIQUE(user_id, name));
CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY, user_id INTEGER, location TEXT, day TEXT, kind TEXT,
  detail TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(user_id, location, day, kind));
CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, value TEXT, fetched REAL);
"""

def conn():
    c = sqlite3.connect(PATH, timeout=10)
    c.row_factory = sqlite3.Row
    return c

def init():
    with conn() as c:
        c.executescript(SCHEMA)

def q(sql, args=(), one=False):
    with conn() as c:
        rows = c.execute(sql, args).fetchall()
    return (rows[0] if rows else None) if one else rows

def x(sql, args=()):
    with conn() as c:
        return c.execute(sql, args).lastrowid
