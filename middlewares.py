import logging
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

logger = logging.getLogger('events')


class LoggingMiddleware(BaseMiddleware):
    async def __call__(
            self,
            handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
            event: TelegramObject,
            data: Dict[str, Any],
    ) -> Any:
        user = getattr(event, 'from_user', None)
        user_info = f'{user.id} ({user.first_name or user.username or "?"})' if user else 'unknown'

        if isinstance(event, Message):
            logger.info('MSG от %s: %r', user_info, event.text or '<no text>')
        elif isinstance(event, CallbackQuery):
            logger.info('CB  от %s: %s', user_info, event.data)

        try:
            return await handler(event, data)
        except Exception:
            logger.exception('Ошибка при обработке события от %s', user_info)
            raise
