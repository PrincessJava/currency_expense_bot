import asyncio
import logging
import os
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from collections import defaultdict

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder
from openpyxl import load_workbook
from copy import copy
from dotenv import load_dotenv
from openpyxl.workbook.properties import CalcProperties
from aiogram.types import (
    Message,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    BotCommand,
    ReplyKeyboardMarkup,
    KeyboardButton,
)

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / '.env')
DB_PATH = Path(os.getenv('DB_PATH', BASE_DIR / 'finance.sqlite3'))
TEMPLATE_PATH = Path(os.getenv('TEMPLATE_PATH', BASE_DIR / 'template.xlsx'))
REPORT_DIR = Path(os.getenv('REPORT_DIR', BASE_DIR / 'reports'))
TIMEZONE = ZoneInfo(os.getenv('TIMEZONE', 'Asia/Bangkok'))
TOKEN = os.getenv('BOT_TOKEN')
# Comma-separated Telegram user IDs allowed to use the shared household bot.
# ALLOWED_USER_ID remains supported for backwards compatibility.
_allowed_ids_raw = os.getenv('ALLOWED_USER_IDS', os.getenv('ALLOWED_USER_ID', ''))
ALLOWED_USER_IDS = {item.strip() for item in _allowed_ids_raw.split(',') if item.strip()}

CURRENCIES = {'THB': 'Баты (THB)', 'KZT': 'Тенге (KZT)', 'USD': 'Доллары (USD)'}
CATEGORIES = [
    'Пилон', 'Еда вне дома', 'Продуктовый', 'Развлечения', 'Коммунальные',
    'Sw', 'Байк', 'Медицина', 'Одежда', 'Товары для дома', 'Мякс', 'Прочее'
]

class BuyFlow(StatesGroup):
    currency = State(); amount = State(); rubles = State(); bought_on = State()

class ExpenseFlow(StatesGroup):
    currency = State(); amount = State(); spent_on = State(); description = State(); category = State()

class ReportFlow(StatesGroup):
    month = State()


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as con:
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


def parse_date(value: str) -> date:
    value = value.strip()
    for fmt in ('%d.%m.%Y', '%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    raise ValueError('Дата должна быть в формате ДД.ММ.ГГГГ, например 23.12.2026.')


def parse_number(value: str) -> float:
    try:
        n = float(value.strip().replace(' ', '').replace(',', '.'))
        if n <= 0:
            raise ValueError
        return n
    except ValueError:
        raise ValueError('Введи положительное число. Например: 1250 или 1250,50.')

def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text='💵 Покупка валюты'), KeyboardButton(text='🛒 Расход')],
            [KeyboardButton(text='📊 Отчёт'), KeyboardButton(text='💱 Курсы')],
            [KeyboardButton(text='❌ Отмена')],
        ],
        resize_keyboard=True,
        input_field_placeholder='Выбери действие из меню',
    )

async def cmd_start(message: Message, state: FSMContext):
    if not await guard_message(message): return
    await state.clear()
    await message.answer(
        'Привет! Я помогу учитывать покупки валюты и расходы, а также собирать Excel-отчёт.\n\n'
        '/buy — записать покупку валюты\n'
        '/expense — записать расход\n'
        '/report — сформировать отчёт за месяц\n'
        '/rates — показать последние курсы\n'
        '/cancel — отменить текущий ввод',
        reply_markup=main_menu_keyboard(),
    )


def currency_keyboard():
    b = InlineKeyboardBuilder()
    for code, label in CURRENCIES.items():
        b.button(text=label, callback_data=f'cur:{code}')
    b.adjust(1)
    return b.as_markup()


def category_keyboard():
    b = InlineKeyboardBuilder()
    for i, cat in enumerate(CATEGORIES):
        b.button(text=cat, callback_data=f'cat:{i}')
    b.adjust(2)
    return b.as_markup()

def today_keyboard(prefix: str) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text='Сегодня', callback_data=f'today:{prefix}')
    return b.as_markup()

def current_month_keyboard() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text='Текущий месяц', callback_data='report:current_month')
    return b.as_markup()


def user_allowed(user_id: int) -> bool:
    # An empty allowlist means access is unrestricted; configure IDs in .env for privacy.
    return not ALLOWED_USER_IDS or str(user_id) in ALLOWED_USER_IDS

async def guard_message(message: Message) -> bool:
    if not user_allowed(message.from_user.id):
        await message.answer('У этого бота нет доступа для твоего аккаунта. Попроси владельца добавить твой ID в ALLOWED_USER_IDS.')
        return False
    return True

async def guard_callback(call: CallbackQuery) -> bool:
    if not user_allowed(call.from_user.id):
        await call.answer('Нет доступа', show_alert=True)
        return False
    return True

async def cmd_myid(message: Message):
    # This command is intentionally available even before the user is allowlisted,
    # so each household member can retrieve their own numeric Telegram ID.
    await message.answer(f'Твой Telegram user_id: {message.from_user.id}\nПередай это число владельцу бота для добавления в ALLOWED_USER_IDS.')

async def cmd_start(message: Message, state: FSMContext):
    if not await guard_message(message): return
    await state.clear()
    await message.answer(
        'Привет! Я помогу учитывать покупки валюты и расходы, а также собирать Excel-отчёт.\n\n'
        '/buy — записать покупку валюты\n'
        '/expense — записать расход\n'
        '/report — сформировать отчёт за месяц\n'
        '/rates — показать последние курсы\n'
        '/cancel — отменить текущий ввод'
    )

async def cmd_buy(message: Message, state: FSMContext):
    if not await guard_message(message): return
    await state.clear(); await state.set_state(BuyFlow.currency)
    await message.answer('Какую валюту купила?', reply_markup=currency_keyboard())

async def cmd_expense(message: Message, state: FSMContext):
    if not await guard_message(message): return
    await state.clear(); await state.set_state(ExpenseFlow.currency)
    await message.answer('В какой валюте списали деньги?', reply_markup=currency_keyboard())

async def cmd_report(message: Message, state: FSMContext):
    if not await guard_message(message): return
    await state.clear(); await state.set_state(ReportFlow.month)
    now = datetime.now(TIMEZONE).strftime('%Y-%m')
    await message.answer(
        f'За какой месяц собрать отчёт? Введи ГГГГ-ММ (например, {now}) или нажми кнопку:',
        reply_markup=current_month_keyboard(),
    )

async def report_month(message: Message, state: FSMContext):
    if not await guard_message(message): return
    month = (message.text or '').strip()
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month):
        return await message.answer(
            'Формат месяца: ГГГГ-ММ, например 2026-12.',
            reply_markup=current_month_keyboard(),
        )
    await _send_report(message, state, month)


async def on_current_month(call: CallbackQuery, state: FSMContext):
    if not await guard_callback(call): return
    month = datetime.now(TIMEZONE).strftime('%Y-%m')
    await call.answer()
    await call.message.edit_reply_markup(reply_markup=None)
    await _send_report(call.message, state, month)

async def cmd_rates(message: Message):
    if not await guard_message(message): return
    lines = []
    with db() as con:
        for code in CURRENCIES:
            row = con.execute('SELECT rate, bought_on, amount, rubles FROM currency_purchases WHERE currency=? ORDER BY bought_on DESC, id DESC LIMIT 1', (code,)).fetchone()
            if row:
                lines.append(f"{code}: {row['rate']:.4f} RUB за 1 {code} (покупка {row['bought_on']})")
            else:
                lines.append(f'{code}: пока нет покупок')
    await message.answer('Последние зарегистрированные курсы:\n' + '\n'.join(lines))

async def cmd_cancel(message: Message, state: FSMContext):
    if not await guard_message(message): return
    await state.clear(); await message.answer('Ввод отменён.')

async def on_currency(call: CallbackQuery, state: FSMContext):
    if not await guard_callback(call): return
    code = call.data.split(':', 1)[1]
    if code not in CURRENCIES: return
    current = await state.get_state()
    await state.update_data(currency=code)
    if current == BuyFlow.currency.state:
        await state.set_state(BuyFlow.amount)
        await call.message.edit_text(f'Сколько {code} купила? Введи сумму.')
    elif current == ExpenseFlow.currency.state:
        await state.set_state(ExpenseFlow.amount)
        await call.message.edit_text(f'Сколько {code} списано? Введи сумму.')
    await call.answer()

async def buy_amount(message: Message, state: FSMContext):
    if not await guard_message(message): return
    try: amount = parse_number(message.text)
    except ValueError as e: return await message.answer(str(e))
    await state.update_data(amount=amount); await state.set_state(BuyFlow.rubles)
    await message.answer('Сколько рублей всего потратила на эту покупку валюты?')

async def buy_rubles(message: Message, state: FSMContext):
    if not await guard_message(message): return
    try: rubles = parse_number(message.text)
    except ValueError as e: return await message.answer(str(e))
    await state.update_data(rubles=rubles); await state.set_state(BuyFlow.bought_on)
    await message.answer(
        'Дата покупки валюты? Введи в формате ДД.ММ.ГГГГ или нажми кнопку:',
        reply_markup=today_keyboard('buy'),
    )

async def _save_buy_purchase(target_message: Message, state: FSMContext, bought_on: date):
    data = await state.get_data()
    rate = data['rubles'] / data['amount']
    code = data['currency']
    with db() as con:
        con.execute(
            'INSERT INTO currency_purchases(currency,amount,rubles,rate,bought_on) VALUES(?,?,?,?,?)',
            (code, data['amount'], data['rubles'], rate, bought_on.isoformat()),
        )
    await state.clear()
    await target_message.answer(
        f'Покупка сохранена: {data["amount"]:,.2f} {code} за {data["rubles"]:,.2f} RUB.\n'
        f'Курс: {rate:.4f} RUB за 1 {code}.\n'
        f'Дата: {bought_on.strftime("%d.%m.%Y")}'
    )

async def _apply_expense_date(target_message: Message, state: FSMContext, spent_on: date):
    data = await state.get_data()
    code = data['currency']
    with db() as con:
        row = con.execute(
            'SELECT rate,bought_on FROM currency_purchases WHERE currency=? AND bought_on<=? '
            'ORDER BY bought_on DESC,id DESC LIMIT 1',
            (code, spent_on.isoformat()),
        ).fetchone()
    if not row:
        return await target_message.answer(
            f'Не нашла покупку {code} на дату {spent_on.strftime("%d.%m.%Y")} или раньше. '
            'Сначала добавь покупку валюты через /buy. Дату расхода можно ввести снова:',
            reply_markup=today_keyboard('expense'),
        )
    total = data['amount'] * row['rate']
    await state.update_data(spent_on=spent_on.isoformat(), rate=row['rate'], total_rub=total)
    await state.set_state(ExpenseFlow.description)
    await target_message.answer(
        f'Курс на эту дату: {row["rate"]:.4f} RUB за 1 {code} (покупка от {row["bought_on"]}).\n\n'
        'Напиши описание расхода:'
    )

async def _send_report(target_message: Message, state: FSMContext, month: str):
    try:
        path = create_report(month)
    except Exception as e:
        logging.exception('Report generation failed')
        return await target_message.answer(f'Не удалось сформировать отчёт: {e}')
    await state.clear()
    year, mon = map(int, month.split('-'))
    next_month = date(year + (mon == 12), mon % 12 + 1, 1).isoformat()
    with db() as con:
        count = con.execute(
            "SELECT COUNT(*) FROM expenses WHERE spent_on>=? AND spent_on<?",
            (f'{month}-01', next_month),
        ).fetchone()[0]
    await target_message.answer_document(
        FSInputFile(path),
        caption=(
            f'Отчёт за {month}. Операций: {count}. '
            'Суммы в рублях рассчитаны по курсу, сохранённому при внесении каждого расхода.'
        ),
    )

async def buy_date(message: Message, state: FSMContext):
    if not await guard_message(message): return
    try: bought_on = parse_date(message.text)
    except ValueError as e: return await message.answer(str(e))
    await _save_buy_purchase(message, state, bought_on)

async def expense_amount(message: Message, state: FSMContext):
    if not await guard_message(message): return
    try: amount = parse_number(message.text)
    except ValueError as e: return await message.answer(str(e))
    await state.update_data(amount=amount); await state.set_state(ExpenseFlow.spent_on)
    await message.answer(
        'Дата расхода? Введи в формате ДД.ММ.ГГГГ или нажми кнопку:',
        reply_markup=today_keyboard('expense'),
    )


async def expense_date(message: Message, state: FSMContext):
    if not await guard_message(message): return
    try: spent_on = parse_date(message.text)
    except ValueError as e: return await message.answer(str(e))
    await _apply_expense_date(message, state, spent_on)

async def expense_description(message: Message, state: FSMContext):
    if not await guard_message(message): return
    desc = (message.text or '').strip()
    if not desc: return await message.answer('Описание не должно быть пустым. Напиши, на что потрачены деньги.')
    await state.update_data(description=desc); await state.set_state(ExpenseFlow.category)
    await message.answer('Выбери категорию:', reply_markup=category_keyboard())

async def expense_category(call: CallbackQuery, state: FSMContext):
    if not await guard_callback(call): return
    try: idx = int(call.data.split(':',1)[1]); category = CATEGORIES[idx]
    except (ValueError, IndexError): return await call.answer('Неизвестная категория', show_alert=True)
    data = await state.get_data()
    with db() as con:
        con.execute('''INSERT INTO expenses(spent_on,description,category,amount,currency,rate,total_rub)
                       VALUES(?,?,?,?,?,?,?)''',
                    (data['spent_on'], data['description'], category, data['amount'], data['currency'], data['rate'], data['total_rub']))
    await state.clear(); await call.answer()
    await call.message.edit_text(
        f"Расход сохранён: {data['amount']:,.2f} {data['currency']} — {data['total_rub']:,.2f} RUB.\n"
        f"Дата: {datetime.fromisoformat(data['spent_on']).strftime('%d.%m.%Y')}\n"
        f"{data['description']} · {category}\nКурс: {data['rate']:.4f}"
    )


def find_sheet(wb, prefix):
    for ws in wb.worksheets:
        if ws.title.startswith(prefix): return ws
    raise RuntimeError(f'В шаблоне не найден лист, начинающийся с {prefix!r}')


def copy_row_style(ws, source_row, target_row, max_col):
    if source_row == target_row: return
    for col in range(1, max_col + 1):
        src, dst = ws.cell(source_row, col), ws.cell(target_row, col)
        if src.has_style: dst._style = copy(src._style)
        if src.number_format: dst.number_format = src.number_format
        if src.alignment: dst.alignment = copy(src.alignment)
    if source_row in ws.row_dimensions:
        ws.row_dimensions[target_row].height = ws.row_dimensions[source_row].height

async def on_today(call: CallbackQuery, state: FSMContext):
    if not await guard_callback(call): return
    kind = call.data.split(':', 1)[1]
    today = datetime.now(TIMEZONE).date()
    await call.answer()
    # Убираем кнопку, чтобы по ней случайно не кликнули дважды
    await call.message.edit_reply_markup(reply_markup=None)

    if kind == 'buy':
        await _save_buy_purchase(call.message, state, today)
    elif kind == 'expense':
        await _apply_expense_date(call.message, state, today)

def create_report(month: str) -> Path:
    if not TEMPLATE_PATH.exists():
        raise FileNotFoundError(f'Не найден Excel-шаблон: {TEMPLATE_PATH}')
    year, mon = map(int, month.split('-'))
    if mon < 1 or mon > 12:
        raise ValueError('Месяц должен быть от 01 до 12.')

    start = date(year, mon, 1)
    end = date(year + (mon == 12), (mon % 12) + 1, 1)

    with db() as con:
        rows = con.execute(
            'SELECT * FROM expenses WHERE spent_on>=? AND spent_on<? ORDER BY spent_on,id',
            (start.isoformat(), end.isoformat()),
        ).fetchall()

    wb = load_workbook(TEMPLATE_PATH)
    ops = find_sheet(wb, 'Денежные операции')
    budget = find_sheet(wb, 'Бюджет')

    ops_start_row = 3      # Данные на листе операций начинаются с 3-й строки (2-я — заголовки)
    budget_start_row = 5   # Категории на листе бюджета начинаются с 5-й строки (3-я — MergedCell, 4-я — заголовки)

    # Очистка старых строк операций (не трогая заголовки во 2-й строке)
    for r in range(ops_start_row, max(ops.max_row, len(rows) + ops_start_row - 1) + 1):
        for c in range(1, 8):
            ops.cell(r, c).value = None

    # Заполнение операций и подсчёт сумм по категориям в Python
    totals_by_cat = defaultdict(float)
    for i, row in enumerate(rows, start=ops_start_row):
        if i > ops_start_row:
            copy_row_style(ops, ops_start_row, i, 7)
        d = date.fromisoformat(row['spent_on'])
        total_rub = round(row['amount'] * row['rate'], 2)
        totals_by_cat[row['category']] += total_rub

        values = [
            d,
            row['description'],
            row['category'],
            row['amount'],
            row['currency'],
            row['rate'],
            total_rub,
        ]
        for c, value in enumerate(values, start=1):
            ops.cell(i, c).value = value
        ops.cell(i, 1).number_format = 'DD.MM.YYYY'
        for c in (4, 6, 7):
            ops.cell(i, c).number_format = '#,##0.00'

    # Заполнение итогов на листе бюджета готовыми числами (без формул)
    last = budget.max_row
    total_plan = 0.0
    total_fact = 0.0
    for r in range(budget_start_row, last):
        cat = budget.cell(r, 1).value
        if cat and cat != 'Итого':
            plan = float(budget.cell(r, 2).value or 0)
            fact = round(totals_by_cat.get(cat, 0.0), 2)
            diff = round(plan - fact, 2)

            budget.cell(r, 3).value = fact
            budget.cell(r, 4).value = diff
            budget.cell(r, 3).number_format = '#,##0.00'
            budget.cell(r, 4).number_format = '#,##0.00'

            total_plan += plan
            total_fact += fact

    budget.cell(last, 2).value = round(total_plan, 2)
    budget.cell(last, 3).value = round(total_fact, 2)
    budget.cell(last, 4).value = round(total_plan - total_fact, 2)
    for c in (2, 3, 4):
        budget.cell(last, c).number_format = '#,##0.00'

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / f'finance_{month}.xlsx'
    wb.save(path)
    return path

async def report_month(message: Message, state: FSMContext):
    if not await guard_message(message): return
    month = (message.text or '').strip()
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month):
        return await message.answer('Формат месяца: ГГГГ-ММ, например 2026-12.')
    try: path = create_report(month)
    except Exception as e:
        logging.exception('Report generation failed')
        return await message.answer(f'Не удалось сформировать отчёт: {e}')
    await state.clear()
    year, mon = map(int, month.split('-'))
    next_month = date(year + (mon == 12), mon % 12 + 1, 1).isoformat()
    with db() as con:
        count = con.execute("SELECT COUNT(*) FROM expenses WHERE spent_on>=? AND spent_on<?", (f'{month}-01', next_month)).fetchone()[0]
    await message.answer_document(FSInputFile(path), caption=f'Отчёт за {month}. Операций: {count}. Суммы в рублях рассчитаны по курсу, сохранённому при внесении каждого расхода.')

async def main():
    if not TOKEN:
        raise RuntimeError('Не задан BOT_TOKEN. Создай .env по примеру .env.example или задай переменную окружения.')
    init_db()
    bot = Bot(TOKEN)

    # Синяя кнопка "Меню" слева от поля ввода
    await bot.set_my_commands([
        BotCommand(command='buy', description='Записать покупку валюты'),
        BotCommand(command='expense', description='Записать расход'),
        BotCommand(command='report', description='Сформировать отчёт за месяц'),
        BotCommand(command='rates', description='Показать последние курсы'),
        BotCommand(command='cancel', description='Отменить текущий ввод'),
    ])

    dp = Dispatcher()
    dp.message.register(cmd_myid, Command('myid'))
    dp.message.register(cmd_start, CommandStart())

    dp.message.register(cmd_buy, Command('buy'))
    dp.message.register(cmd_expense, Command('expense'))
    dp.message.register(cmd_report, Command('report'))
    dp.message.register(cmd_rates, Command('rates'))
    dp.message.register(cmd_cancel, Command('cancel'))

    # Команды и кнопки постоянного меню
    dp.message.register(cmd_buy, Command('buy'))
    dp.message.register(cmd_buy, F.text == '💵 Покупка валюты')

    dp.message.register(cmd_expense, Command('expense'))
    dp.message.register(cmd_expense, F.text == '🛒 Расход')

    dp.message.register(cmd_report, Command('report'))
    dp.message.register(cmd_report, F.text == '📊 Отчёт')

    dp.message.register(cmd_rates, Command('rates'))
    dp.message.register(cmd_rates, F.text == '💱 Курсы')

    dp.message.register(cmd_cancel, Command('cancel'))
    dp.message.register(cmd_cancel, F.text == '❌ Отмена')

    dp.callback_query.register(on_currency, F.data.startswith('cur:'))
    dp.callback_query.register(expense_category, F.data.startswith('cat:'))
    dp.callback_query.register(on_today, F.data.startswith('today:'))
    dp.callback_query.register(on_current_month, F.data == 'report:current_month')
    dp.message.register(buy_amount, BuyFlow.amount)
    dp.message.register(buy_rubles, BuyFlow.rubles)
    dp.message.register(buy_date, BuyFlow.bought_on)
    dp.message.register(expense_amount, ExpenseFlow.amount)
    dp.message.register(expense_date, ExpenseFlow.spent_on)
    dp.message.register(expense_description, ExpenseFlow.description)
    dp.message.register(report_month, ReportFlow.month)
    logging.basicConfig(level=logging.INFO)
    await dp.start_polling(bot)

if __name__ == '__main__':
    asyncio.run(main())
