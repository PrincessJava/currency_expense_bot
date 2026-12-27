import logging
import re
from datetime import date, datetime

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, Message

import config
from db import db
from keyboards import current_month_keyboard
from report import create_report
from states import ReportFlow
from utils import guard_callback, guard_message

router = Router()
logger = logging.getLogger(__name__)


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
            'SELECT COUNT(*) FROM expenses WHERE spent_on>=? AND spent_on<?',
            (f'{month}-01', next_month),
        ).fetchone()[0]
        logger.info('Отчёт сформирован: month=%s, операций=%d, файл=%s', month, count, path.name)
        await target_message.answer_document(
            FSInputFile(path),
            caption=(
                f'Отчёт за {month}. Операций: {count}. '
                'Суммы в рублях рассчитаны по курсу, сохранённому при внесении каждого расхода.'
            ),
        )


@router.message(Command('report'))
async def cmd_report(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    await state.clear()
    await state.set_state(ReportFlow.month)
    now = datetime.now(config.TIMEZONE).strftime('%Y-%m')
    await message.answer(
        f'За какой месяц собрать отчёт? Введи ГГГГ-ММ (например, {now}) или нажми кнопку:',
        reply_markup=current_month_keyboard(),
    )


@router.message(ReportFlow.month)
async def report_month(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    month = (message.text or '').strip()
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month):
        return await message.answer(
            'Формат месяца: ГГГГ-ММ, например 2026-12.',
            reply_markup=current_month_keyboard(),
        )
    await _send_report(message, state, month)


@router.callback_query(F.data == 'report:current_month')
async def on_current_month(call: CallbackQuery, state: FSMContext):
    if not await guard_callback(call):
        return
    month = datetime.now(config.TIMEZONE).strftime('%Y-%m')
    await call.answer()
    await call.message.edit_reply_markup(reply_markup=None)
    await _send_report(call.message, state, month)
