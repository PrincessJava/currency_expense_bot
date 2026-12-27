from datetime import date, datetime

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

import config
import logging
from db import db
from keyboards import category_keyboard, currency_keyboard, today_keyboard
from states import ExpenseFlow
from utils import guard_callback, guard_message, parse_date, parse_number
logger = logging.getLogger(__name__)

router = Router()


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


@router.message(Command('expense'))
async def cmd_expense(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    await state.clear()
    await state.set_state(ExpenseFlow.currency)
    await message.answer('В какой валюте списали деньги?', reply_markup=currency_keyboard())


@router.message(ExpenseFlow.amount)
async def expense_amount(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    try:
        amount = parse_number(message.text)
    except ValueError as e:
        return await message.answer(str(e))
    await state.update_data(amount=amount)
    await state.set_state(ExpenseFlow.spent_on)
    await message.answer(
        'Дата расхода? Введи в формате ДД.ММ.ГГГГ или нажми кнопку:',
        reply_markup=today_keyboard('expense'),
    )


@router.message(ExpenseFlow.spent_on)
async def expense_date(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    try:
        spent_on = parse_date(message.text)
    except ValueError as e:
        return await message.answer(str(e))
    await _apply_expense_date(message, state, spent_on)


@router.callback_query(F.data == 'today:expense')
async def on_today_expense(call: CallbackQuery, state: FSMContext):
    if not await guard_callback(call):
        return
    today = datetime.now(config.TIMEZONE).date()
    await call.answer()
    await call.message.edit_reply_markup(reply_markup=None)
    await _apply_expense_date(call.message, state, today)


@router.message(ExpenseFlow.description)
async def expense_description(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    desc = (message.text or '').strip()
    if not desc:
        return await message.answer('Описание не должно быть пустым. Напиши, на что потрачены деньги.')
    await state.update_data(description=desc)
    await state.set_state(ExpenseFlow.category)
    await message.answer('Выбери категорию:', reply_markup=category_keyboard())


@router.callback_query(F.data.startswith('cat:'))
async def expense_category(call: CallbackQuery, state: FSMContext):
    if not await guard_callback(call):
        return
    try:
        cat_id = int(call.data.split(':', 1)[1])
    except (ValueError, IndexError):
        return await call.answer('Неизвестная категория', show_alert=True)

    with db() as con:
        row = con.execute('SELECT name FROM categories WHERE id=?', (cat_id,)).fetchone()
    if not row:
        return await call.answer('Категория не найдена (возможно, удалена)', show_alert=True)

    category = row['name']
    data = await state.get_data()
    with db() as con:
        con.execute(
            '''INSERT INTO expenses(spent_on,description,category,amount,currency,rate,total_rub)
               VALUES(?,?,?,?,?,?,?)''',
            (
                data['spent_on'],
                data['description'],
                category,
                data['amount'],
                data['currency'],
                data['rate'],
                data['total_rub'],
            ),
        )
    logger.info(
        'Расход: user=%s, %.2f %s (%.2f RUB), категория=%r, описание=%r, дата=%s',
        call.from_user.id, data['amount'], data['currency'],
        data['total_rub'], category, data['description'], data['spent_on'],
    )
    await state.clear()
    await call.answer()

    formatted_date = datetime.fromisoformat(data['spent_on']).strftime('%d.%m.%Y')
    summary_text = (
        f"Расход сохранён: {data['amount']:,.2f} {data['currency']} — {data['total_rub']:,.2f} RUB.\n"
        f"Дата: {formatted_date}\n"
        f"{data['description']} · {category}\nКурс: {data['rate']:.4f}"
    )
    await call.message.edit_text(summary_text)

    # Уведомляем остальных участников из ALLOWED_USER_IDS
    author_id = str(call.from_user.id)
    author_name = call.from_user.first_name or call.from_user.username or f'ID {author_id}'
    notify_text = (
        f"💸 {author_name} добавил(а) расход:\n"
        f"{data['amount']:,.2f} {data['currency']} — {data['total_rub']:,.2f} RUB\n"
        f"Дата: {formatted_date}\n"
        f"{data['description']} · {category}"
    )
    for uid in config.ALLOWED_USER_IDS:
        if uid == author_id:
            continue
        try:
            await call.bot.send_message(chat_id=int(uid), text=notify_text)
        except Exception as e:
            logging.warning('Не удалось отправить уведомление пользователю %s: %s', uid, e)

