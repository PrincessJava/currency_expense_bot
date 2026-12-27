from datetime import date, datetime

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

import config
import logging
from db import db
from keyboards import currency_keyboard, today_keyboard
from states import BuyFlow
from utils import guard_callback, guard_message, parse_date, parse_number

router = Router()
logger = logging.getLogger(__name__)

async def _save_buy_purchase(target_message: Message, state: FSMContext, bought_on: date):
    data = await state.get_data()
    rate = data['rubles'] / data['amount']
    code = data['currency']
    with db() as con:
        con.execute(
            'INSERT INTO currency_purchases(currency,amount,rubles,rate,bought_on) VALUES(?,?,?,?,?)',
            (code, data['amount'], data['rubles'], rate, bought_on.isoformat()),
        )
    logger.info(
        'Покупка валюты: user=%s, %.2f %s за %.2f RUB (курс %.4f, дата %s)',
        target_message.chat.id, data['amount'], code, data['rubles'], rate, bought_on.isoformat(),
    )
    await state.clear()
    await target_message.answer(
        f'Покупка сохранена: {data["amount"]:,.2f} {code} за {data["rubles"]:,.2f} RUB.\n'
        f'Курс: {rate:.4f} RUB за 1 {code}.\n'
        f'Дата: {bought_on.strftime("%d.%m.%Y")}'
    )


@router.message(Command('buy'))
async def cmd_buy(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    await state.clear()
    await state.set_state(BuyFlow.currency)
    await message.answer('Какая валюта была куплена?', reply_markup=currency_keyboard())


@router.message(BuyFlow.amount)
async def buy_amount(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    try:
        amount = parse_number(message.text)
    except ValueError as e:
        return await message.answer(str(e))
    await state.update_data(amount=amount)
    await state.set_state(BuyFlow.rubles)
    await message.answer('Сколько рублей всего потрачено на эту покупку валюты?')


@router.message(BuyFlow.rubles)
async def buy_rubles(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    try:
        rubles = parse_number(message.text)
    except ValueError as e:
        return await message.answer(str(e))
    await state.update_data(rubles=rubles)
    await state.set_state(BuyFlow.bought_on)
    await message.answer(
        'Дата покупки валюты? Введи в формате ДД.ММ.ГГГГ или нажми кнопку:',
        reply_markup=today_keyboard('buy'),
    )


@router.message(BuyFlow.bought_on)
async def buy_date(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    try:
        bought_on = parse_date(message.text)
    except ValueError as e:
        return await message.answer(str(e))
    await _save_buy_purchase(message, state, bought_on)


@router.callback_query(F.data == 'today:buy')
async def on_today_buy(call: CallbackQuery, state: FSMContext):
    if not await guard_callback(call):
        return
    today = datetime.now(config.TIMEZONE).date()
    await call.answer()
    await call.message.edit_reply_markup(reply_markup=None)
    await _save_buy_purchase(call.message, state, today)
