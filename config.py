import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / '.env')

DB_PATH = Path(os.getenv('DB_PATH', BASE_DIR / 'finance.sqlite3'))
TEMPLATE_PATH = Path(os.getenv('TEMPLATE_PATH', BASE_DIR / 'template.xlsx'))
REPORT_DIR = Path(os.getenv('REPORT_DIR', BASE_DIR / 'reports'))
TIMEZONE = ZoneInfo(os.getenv('TIMEZONE', 'Asia/Bangkok'))
TOKEN = os.getenv('BOT_TOKEN')
BACKUP_CHAT_ID = os.getenv('BACKUP_CHAT_ID', '')

# Comma-separated Telegram user IDs allowed to use the shared household bot.
# ALLOWED_USER_ID remains supported for backwards compatibility.
_allowed_ids_raw = os.getenv('ALLOWED_USER_IDS', os.getenv('ALLOWED_USER_ID', ''))
ALLOWED_USER_IDS = {item.strip() for item in _allowed_ids_raw.split(',') if item.strip()}

# todo remove defaults
DEFAULT_CURRENCIES = [
    ('THB', 'Баты (THB)'),
    ('KZT', 'Тенге (KZT)'),
    ('USD', 'Доллары (USD)'),
]

DEFAULT_CATEGORIES = [
    ('Пилон', 10000.0),
    ('Еда вне дома', 25000.0),
    ('Продуктовый', 20000.0),
    ('Развлечения', 5000.0),
    ('Коммунальные', 55000.0),
    ('Sw', 5000.0),
    ('Байк', 5000.0),
    ('Медицина', 5000.0),
    ('Одежда', 5000.0),
    ('Товары для дома', 10000.0),
    ('Мякс', 2000.0),
    ('Прочее', 5000.0),
]
