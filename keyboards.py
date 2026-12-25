from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from db import get_categories, get_currencies


def currency_keyboard() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for row in get_currencies():
        b.button(text=row['label'], callback_data=f"cur:{row['code']}")
    b.adjust(1)
    return b.as_markup()


def category_keyboard() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for row in get_categories():
        b.button(text=row['name'], callback_data=f"cat:{row['id']}")
    b.adjust(2)
    return b.as_markup()


def categories_menu_keyboard() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text='➕ Добавить', callback_data='catmgr:add')
    b.button(text='✏️ Изменить', callback_data='catmgr:edit_pick')
    b.button(text='🗑 Удалить', callback_data='catmgr:del_pick')
    b.adjust(1)
    return b.as_markup()


def categories_pick_keyboard(action: str) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for row in get_categories():
        b.button(text=row['name'], callback_data=f'catpick:{action}:{row["id"]}')
    b.adjust(2)
    b.row(InlineKeyboardButton(text='⬅️ Назад', callback_data='catmgr:back'))
    return b.as_markup()


def category_edit_choice_keyboard(cat_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text='Изменить название', callback_data=f'catedit:name:{cat_id}')
    b.button(text='Изменить бюджет', callback_data=f'catedit:budget:{cat_id}')
    b.button(text='⬅️ Назад', callback_data='catmgr:edit_pick')
    b.adjust(1)
    return b.as_markup()


def today_keyboard(prefix: str) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text='Сегодня', callback_data=f'today:{prefix}')
    return b.as_markup()


def current_month_keyboard() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text='Текущий месяц', callback_data='report:current_month')
    return b.as_markup()
