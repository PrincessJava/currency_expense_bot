import sqlite3
import logging

from aiogram import Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from db import db, get_currencies
from states import BuyFlow, ExpenseFlow
from utils import guard_callback, guard_message

router = Router()
logger = logging.getLogger(__name__)

@router.message(Command('myid'))
async def cmd_myid(message: Message):
    await message.answer(
        f'Твой Telegram user_id: {message.from_user.id}\n'
        'Передай это число владельцу бота для добавления в ALLOWED_USER_IDS.'
    )


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    await state.clear()
    await message.answer(
        'Привет! Я помогу учитывать покупки валюты и расходы, а также собирать Excel-отчёт.\n\n'
        '/buy — записать покупку валюты\n'
        '/expense — записать расход\n'
        '/report — сформировать отчёт за месяц\n'
        '/rates — показать последние курсы\n'
        '/categories — показать категории и бюджет\n'
        '/cancel — отменить текущий ввод'
    )


@router.message(Command('rates'))
async def cmd_rates(message: Message):
    if not await guard_message(message):
        return
    lines = []
    currencies = get_currencies()
    with db() as con:
        for cur in currencies:
            code = cur['code']
            row = con.execute(
                'SELECT rate, bought_on, amount, rubles FROM currency_purchases '
                'WHERE currency=? ORDER BY bought_on DESC, id DESC LIMIT 1',
                (code,),
            ).fetchone()
            if row:
                lines.append(f"{code}: {row['rate']:.4f} RUB за 1 {code} (покупка {row['bought_on']})")
            else:
                lines.append(f'{code}: пока нет покупок')
    await message.answer('Последние зарегистрированные курсы:\n' + '\n'.join(lines))


@router.message(Command('cancel'))
async def cmd_cancel(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    await state.clear()
    await message.answer('Ввод отменён.')


@router.message(Command('add_currency'))
async def cmd_add_currency(message: Message):
    if not await guard_message(message):
        return
    parts = (message.text or '').split(maxsplit=2)
    if len(parts) < 2:
        return await message.answer('Использование: /add_currency EUR Евро (EUR)')
    code = parts[1].upper()
    label = parts[2].strip() if len(parts) >= 3 else code
    try:
        with db() as con:
            con.execute('INSERT INTO currencies(code, label) VALUES(?, ?)', (code, label))
            logger.info('Валюта добавлена: %s (%s) user=%s', code, label, message.from_user.id)
        await message.answer(f'Валюта {code} («{label}») добавлена.')
    except sqlite3.IntegrityError:
        await message.answer(f'Валюта {code} уже существует.')


@router.message(Command('del_currency'))
async def cmd_del_currency(message: Message):
    if not await guard_message(message):
        return
    code = (message.text or '').partition(' ')[2].strip().upper()
    if not code:
        return await message.answer('Использование: /del_currency EUR')
    with db() as con:
        cur = con.execute('DELETE FROM currencies WHERE code=?', (code,))
    if cur.rowcount:
        logger.info('Валюта удалена: %s user=%s', code, message.from_user.id)
        await message.answer(f'Валюта {code} удалена. Старые покупки и расходы сохранены.')
    else:
        await message.answer(f'Валюта {code} не найдена.')


@router.callback_query(lambda call: call.data and call.data.startswith('cur:'))
async def on_currency(call: CallbackQuery, state: FSMContext):
    if not await guard_callback(call):
        return
    code = call.data.split(':', 1)[1]
    valid_codes = {row['code'] for row in get_currencies()}
    if code not in valid_codes:
        return await call.answer('Неизвестная валюта', show_alert=True)
    current = await state.get_state()
    await state.update_data(currency=code)
    if current == BuyFlow.currency.state:
        await state.set_state(BuyFlow.amount)
        await call.message.edit_text(f'Сколько {code} куплено? Введи сумму.')
    elif current == ExpenseFlow.currency.state:
        await state.set_state(ExpenseFlow.amount)
        await call.message.edit_text(f'Сколько {code} списано? Введи сумму.')
    await call.answer()
