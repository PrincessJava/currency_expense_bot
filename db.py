import sqlite3
from datetime import datetime
from pathlib import Path

import config


def db():
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as con:
        con.execute('''CREATE TABLE IF NOT EXISTS currencies (
            code TEXT PRIMARY KEY,
            label TEXT NOT NULL
        )''')
        con.execute('''CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            budget REAL NOT NULL DEFAULT 0
        )''')
        # Мягкая миграция, если таблица categories была создана раньше без колонки budget
        cols = {row['name'] for row in con.execute('PRAGMA table_info(categories)').fetchall()}
        if 'budget' not in cols:
            con.execute('ALTER TABLE categories ADD COLUMN budget REAL NOT NULL DEFAULT 0')

        con.execute('''CREATE TABLE IF NOT EXISTS currency_purchases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            currency TEXT NOT NULL,
            amount REAL NOT NULL,
            rubles REAL NOT NULL,
            rate REAL NOT NULL,
            bought_on TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')
        con.execute('''CREATE TABLE IF NOT EXISTS expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            spent_on TEXT NOT NULL,
            description TEXT NOT NULL,
            category TEXT NOT NULL,
            amount REAL NOT NULL,
            currency TEXT NOT NULL,
            rate REAL NOT NULL,
            total_rub REAL NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')

        if con.execute('SELECT COUNT(*) FROM currencies').fetchone()[0] == 0:
            con.executemany(
                'INSERT INTO currencies(code, label) VALUES(?, ?)',
                config.DEFAULT_CURRENCIES,
            )
        if con.execute('SELECT COUNT(*) FROM categories').fetchone()[0] == 0:
            con.executemany(
                'INSERT INTO categories(name, budget) VALUES(?, ?)',
                config.DEFAULT_CATEGORIES,
            )


def get_currencies():
    with db() as con:
        return con.execute('SELECT code, label FROM currencies ORDER BY code').fetchall()


def get_categories():
    with db() as con:
        return con.execute('SELECT id, name, budget FROM categories ORDER BY id').fetchall()


def get_total_budget() -> float:
    with db() as con:
        val = con.execute('SELECT COALESCE(SUM(budget), 0) FROM categories').fetchone()[0]
    return float(val)


def format_total_budget_line() -> str:
    return f'Общий бюджет по всем категориям: {get_total_budget():,.2f} RUB.'

def backup_db(keep: int = 10) -> Path | None:
    """Делает бэкап SQLite перед миграциями/запуском и хранит последние `keep` копий."""
    if not config.DB_PATH.exists() or config.DB_PATH.stat().st_size == 0:
        return None

    backup_dir = config.DB_PATH.parent / 'backups'
    backup_dir.mkdir(parents=True, exist_ok=True)

    ts = datetime.now(config.TIMEZONE).strftime('%Y%m%d_%H%M%S')
    backup_path = backup_dir / f'{config.DB_PATH.stem}_{ts}.sqlite3'

    with sqlite3.connect(config.DB_PATH) as src, sqlite3.connect(backup_path) as dst:
        src.backup(dst)

    # Удаляем старые копии, оставляем только `keep` самых свежих
    backups = sorted(backup_dir.glob(f'{config.DB_PATH.stem}_*.sqlite3'))
    for old in backups[:-keep]:
        old.unlink(missing_ok=True)

    return backup_path
