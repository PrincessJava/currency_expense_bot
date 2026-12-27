import sqlite3
import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from db import db, format_total_budget_line, get_categories
from keyboards import (
    categories_menu_keyboard,
    categories_pick_keyboard,
    category_edit_choice_keyboard,
)
from states import CategoryFlow
from utils import guard_callback, guard_message, parse_number

router = Router()
logger = logging.getLogger(__name__)

def _categories_text() -> str:
    rows = get_categories()
    if not rows:
        return 'Категорий пока нет.'
    lines = [f"• {row['name']}: {row['budget']:,.2f} RUB" for row in rows]
    return (
            'Категории и бюджет:\n'
            + '\n'.join(lines)
            + '\n\n'
            + format_total_budget_line()
    )


@router.message(Command('categories'))
async def cmd_categories(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    await state.clear()
    await message.answer(_categories_text(), reply_markup=categories_menu_keyboard())


@router.callback_query(F.data.startswith('catmgr:'))
async def on_catmgr(call: CallbackQuery, state: FSMContext):
    if not await guard_callback(call):
        return
    action = call.data.split(':', 1)[1]
    await call.answer()

    if action == 'back':
        await state.clear()
        await call.message.edit_text(_categories_text(), reply_markup=categories_menu_keyboard())
    elif action == 'add':
        await state.set_state(CategoryFlow.add_name)
        await call.message.edit_text('Введи название новой категории:')
    elif action == 'edit_pick':
        if not get_categories():
            return await call.message.edit_text('Категорий пока нет.', reply_markup=categories_menu_keyboard())
        await call.message.edit_text(
            'Выбери категорию для изменения:',
            reply_markup=categories_pick_keyboard('edit'),
        )
    elif action == 'del_pick':
        if not get_categories():
            return await call.message.edit_text('Категорий пока нет.', reply_markup=categories_menu_keyboard())
        await call.message.edit_text(
            'Выбери категорию для удаления:',
            reply_markup=categories_pick_keyboard('del'),
        )


@router.callback_query(F.data.startswith('catpick:'))
async def on_catpick(call: CallbackQuery, state: FSMContext):
    if not await guard_callback(call):
        return
    _, action, cat_id_str = call.data.split(':', 2)
    cat_id = int(cat_id_str)
    with db() as con:
        row = con.execute('SELECT id, name, budget FROM categories WHERE id=?', (cat_id,)).fetchone()
    if not row:
        return await call.answer('Категория не найдена', show_alert=True)

    await call.answer()
    if action == 'edit':
        await call.message.edit_text(
            f"Категория «{row['name']}» (бюджет: {row['budget']:,.2f} RUB).\nЧто изменить?",
            reply_markup=category_edit_choice_keyboard(cat_id),
        )
    elif action == 'del':
        with db() as con:
            con.execute('DELETE FROM categories WHERE id=?', (cat_id,))
        await call.message.edit_text(
            f"Категория «{row['name']}» удалена. Старые расходы сохранены.\n\n" + _categories_text(),
            reply_markup=categories_menu_keyboard(),
            )


@router.callback_query(F.data.startswith('catedit:'))
async def on_catedit(call: CallbackQuery, state: FSMContext):
    if not await guard_callback(call):
        return
    _, field, cat_id_str = call.data.split(':', 2)
    cat_id = int(cat_id_str)
    await state.update_data(edit_cat_id=cat_id)
    await call.answer()

    if field == 'name':
        await state.set_state(CategoryFlow.edit_name)
        await call.message.edit_text('Введи новое название категории:')
    elif field == 'budget':
        await state.set_state(CategoryFlow.edit_budget)
        await call.message.edit_text('Введи новую сумму бюджета (в RUB):')


@router.message(CategoryFlow.add_name)
async def cat_add_name(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    name = (message.text or '').strip()
    if not name:
        return await message.answer('Название не должно быть пустым. Попробуй снова:')
    await state.update_data(new_cat_name=name)
    await state.set_state(CategoryFlow.add_budget)
    await message.answer(f'Введи бюджет для категории «{name}» (в RUB):')


@router.message(CategoryFlow.add_budget)
async def cat_add_budget(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    try:
        budget = parse_number(message.text)
    except ValueError as e:
        return await message.answer(str(e))
    data = await state.get_data()
    name = data['new_cat_name']
    try:
        with db() as con:
            con.execute('INSERT INTO categories(name, budget) VALUES(?, ?)', (name, budget))
        await state.clear()
        await message.answer(
            f'Категория «{name}» добавлена ({budget:,.2f} RUB).\n\n' + _categories_text(),
            reply_markup=categories_menu_keyboard(),
            )
    except sqlite3.IntegrityError:
        await state.clear()
        await message.answer(
            f'Категория «{name}» уже существует.\n\n' + _categories_text(),
            reply_markup=categories_menu_keyboard(),
            )


@router.message(CategoryFlow.edit_name)
async def cat_edit_name(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    new_name = (message.text or '').strip()
    if not new_name:
        return await message.answer('Название не должно быть пустым. Попробуй снова:')
    data = await state.get_data()
    cat_id = data['edit_cat_id']
    try:
        with db() as con:
            con.execute('UPDATE categories SET name=? WHERE id=?', (new_name, cat_id))
            logger.info('Категория изменена: id=%s, новое значение (user=%s)', cat_id, message.from_user.id)
        await state.clear()
        await message.answer(
            f'Название обновлено на «{new_name}».\n\n' + _categories_text(),
            reply_markup=categories_menu_keyboard(),
            )
    except sqlite3.IntegrityError:
        await message.answer(f'Категория «{new_name}» уже существует. Введи другое название:')


@router.message(CategoryFlow.edit_budget)
async def cat_edit_budget(message: Message, state: FSMContext):
    if not await guard_message(message):
        return
    try:
        new_budget = parse_number(message.text)
    except ValueError as e:
        return await message.answer(str(e))
    data = await state.get_data()
    cat_id = data['edit_cat_id']
    with db() as con:
        con.execute('UPDATE categories SET budget=? WHERE id=?', (new_budget, cat_id))
        logger.info('Категория изменена: id=%s, новое значение (user=%s)', cat_id, message.from_user.id)
    await state.clear()
    await message.answer(
        f'Бюджет обновлён ({new_budget:,.2f} RUB).\n\n' + _categories_text(),
        reply_markup=categories_menu_keyboard(),
        )


@router.message(Command('add_category'))
async def cmd_add_category(message: Message):
    if not await guard_message(message):
        return
    raw = (message.text or '').partition(' ')[2].strip()
    parts = raw.rsplit(maxsplit=1)
    if len(parts) < 2:
        return await message.answer('Использование: /add_category Название 5000')
    name, budget_raw = parts[0].strip(), parts[1].strip()
    try:
        budget = parse_number(budget_raw)
    except ValueError:
        return await message.answer(
            'Сумма бюджета должна быть положительным числом. Например: /add_category Спорт 8000'
        )
    try:
        with db() as con:
            con.execute('INSERT INTO categories(name, budget) VALUES(?, ?)', (name, budget))
            logger.info('Категория добавлена: name=%r, budget=%.2f (user=%s)', name, budget, message.from_user.id)
        await message.answer(
            f'Категория «{name}» добавлена (бюджет: {budget:,.2f} RUB).\n'
            + format_total_budget_line()
        )
    except sqlite3.IntegrityError:
        await message.answer(f'Категория «{name}» уже существует.')


@router.message(Command('edit_category'))
async def cmd_edit_category(message: Message):
    if not await guard_message(message):
        return
    raw = (message.text or '').partition(' ')[2].strip()
    parts = [p.strip() for p in raw.split('|')]
    if len(parts) != 3 or not parts[0] or not parts[1]:
        return await message.answer(
            'Использование:\n/edit_category Старое название | Новое название | Сумма\n'
            'Пример: /edit_category Еда вне дома | Кафе | 30000'
        )
    old_name, new_name, budget_raw = parts
    try:
        new_budget = parse_number(budget_raw)
    except ValueError:
        return await message.answer('Сумма бюджета должна быть положительным числом.')
    try:
        with db() as con:
            cur = con.execute(
                'UPDATE categories SET name=?, budget=? WHERE name=?',
                (new_name, new_budget, old_name),
            )
        if not cur.rowcount:
            return await message.answer(f'Категория «{old_name}» не найдена.')
        await message.answer(
            f'Категория обновлена: «{new_name}» — {new_budget:,.2f} RUB.\n'
            + format_total_budget_line()
        )
    except sqlite3.IntegrityError:
        await message.answer(f'Категория с названием «{new_name}» уже существует.')


@router.message(Command('del_category'))
async def cmd_del_category(message: Message):
    if not await guard_message(message):
        return
    name = (message.text or '').partition(' ')[2].strip()
    if not name:
        return await message.answer('Использование: /del_category Название')
    with db() as con:
        cur = con.execute('DELETE FROM categories WHERE name=?', (name,))
        logger.info('Категория удалена: name=%r (user=%s)', name, message.from_user.id)
    if cur.rowcount:
        await message.answer(
            f'Категория «{name}» удалена. Старые расходы сохранены.\n'
            + format_total_budget_line()
        )
    else:
        await message.answer(f'Категория «{name}» не найдена.')
