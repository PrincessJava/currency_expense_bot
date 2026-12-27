import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.types import BotCommand, FSInputFile

import config
from db import init_db, backup_db
from handlers import buy, categories, common, expense, report
from middlewares import LoggingMiddleware

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)-7s | %(name)s | %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
)

async def main():
    if not config.TOKEN:
        raise RuntimeError(
            'Не задан BOT_TOKEN. Создай .env по примеру .env.example или задай переменную окружения.'
        )
    # 1. Снимаем бэкап ДО init_db() и любых миграций
    backup_path = backup_db(keep=10)
    if backup_path:
        logging.info('Создан бэкап БД перед стартом: %s', backup_path)

    init_db()
    bot = Bot(config.TOKEN)

    # 2. Отправляем дамп строго на твой BACKUP_CHAT_ID
    if backup_path and config.BACKUP_CHAT_ID:
        try:
            await bot.send_document(
                chat_id=int(config.BACKUP_CHAT_ID),
                document=FSInputFile(backup_path),
                caption=f'Автобэкап БД перед стартом ({backup_path.name})',
            )
        except Exception as e:
            logging.warning('Не удалось отправить бэкап в Telegram: %s', e)

    await bot.set_my_commands([
        BotCommand(command='buy', description='Записать покупку валюты'),
        BotCommand(command='expense', description='Записать расход'),
        BotCommand(command='report', description='Сформировать отчёт за месяц'),
        BotCommand(command='rates', description='Показать последние курсы'),
        BotCommand(command='categories', description='Показать категории и бюджет'),
        BotCommand(command='cancel', description='Отменить текущий ввод'),
    ])

    dp = Dispatcher()
    dp.message.middleware(LoggingMiddleware())
    dp.callback_query.middleware(LoggingMiddleware())
    dp.include_router(common.router)
    dp.include_router(buy.router)
    dp.include_router(expense.router)
    dp.include_router(categories.router)
    dp.include_router(report.router)

    logging.basicConfig(level=logging.INFO)
    await dp.start_polling(bot)


if __name__ == '__main__':
    asyncio.run(main())
