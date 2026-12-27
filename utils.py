from datetime import date, datetime

from aiogram.types import CallbackQuery, Message

import config
import logging

logger = logging.getLogger('auth')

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


def user_allowed(user_id: int) -> bool:
    return not config.ALLOWED_USER_IDS or str(user_id) in config.ALLOWED_USER_IDS


async def guard_message(message: Message) -> bool:
    if not user_allowed(message.from_user.id):
        await message.answer(
            'У этого бота нет доступа для твоего аккаунта. '
            'Попроси владельца добавить твой ID в ALLOWED_USER_IDS.'
        )
        logger.warning('Отказ в доступе: user_id=%s', message.from_user.id)
        return False
    return True


async def guard_callback(call: CallbackQuery) -> bool:
    if not user_allowed(call.from_user.id):
        await call.answer('Нет доступа', show_alert=True)
        logger.warning('Отказ в доступе: user_id=%s', call.from_user.id)
        return False
    return True
