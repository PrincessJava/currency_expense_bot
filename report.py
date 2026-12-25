from collections import defaultdict
from copy import copy
from datetime import date
from pathlib import Path

from openpyxl import load_workbook

import config
from db import db, get_categories


def find_sheet(wb, prefix):
    for ws in wb.worksheets:
        if ws.title.startswith(prefix):
            return ws
    raise RuntimeError(f'В шаблоне не найден лист, начинающийся с {prefix!r}')


def copy_row_style(ws, source_row, target_row, max_col):
    if source_row == target_row:
        return
    for col in range(1, max_col + 1):
        src, dst = ws.cell(source_row, col), ws.cell(target_row, col)
        if src.has_style:
            dst._style = copy(src._style)
        if src.number_format:
            dst.number_format = src.number_format
        if src.alignment:
            dst.alignment = copy(src.alignment)
    if source_row in ws.row_dimensions:
        ws.row_dimensions[target_row].height = ws.row_dimensions[source_row].height


def create_report(month: str) -> Path:
    if not config.TEMPLATE_PATH.exists():
        raise FileNotFoundError(f'Не найден Excel-шаблон: {config.TEMPLATE_PATH}')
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

    wb = load_workbook(config.TEMPLATE_PATH)
    ops = find_sheet(wb, 'Денежные операции')
    budget = find_sheet(wb, 'Бюджет')

    ops_start_row = 3      # 2-я строка — заголовки
    budget_start_row = 5   # 3-я строка — MergedCell, 4-я — заголовки

    # Очистка старых строк операций
    for r in range(ops_start_row, max(ops.max_row, len(rows) + ops_start_row - 1) + 1):
        for c in range(1, 8):
            ops.cell(r, c).value = None

    # Заполнение операций и подсчёт сумм по категориям
    totals_by_cat = defaultdict(float)
    for i, row in enumerate(rows, start=ops_start_row):
        if i > ops_start_row:
            copy_row_style(ops, ops_start_row, i, 7)
        d = date.fromisoformat(row['spent_on'])
        total_rub = round(row['amount'] * row['rate'], 2)
        totals_by_cat[row['category']] += total_rub

        values = [
            d.strftime('%d.%m.%Y'),
            row['description'],
            row['category'],
            row['amount'],
            row['currency'],
            row['rate'],
            total_rub,
        ]
        for c, value in enumerate(values, start=1):
            ops.cell(i, c).value = value
        ops.cell(i, 1).number_format = '@'
        for c in (4, 6, 7):
            ops.cell(i, c).number_format = '#,##0.00'

    # Заполнение листа бюджета напрямую из таблицы categories
    categories = get_categories()
    old_last = budget.max_row
    for r in range(budget_start_row, max(old_last, budget_start_row + len(categories)) + 1):
        for c in range(1, 5):
            budget.cell(r, c).value = None

    total_plan = 0.0
    total_fact = 0.0
    for idx, cat_row in enumerate(categories):
        r = budget_start_row + idx
        if r > budget_start_row:
            copy_row_style(budget, budget_start_row, r, 4)
        cat = cat_row['name']
        plan = float(cat_row['budget'])
        fact = round(totals_by_cat.get(cat, 0.0), 2)
        diff = round(plan - fact, 2)

        budget.cell(r, 1).value = cat
        budget.cell(r, 2).value = plan
        budget.cell(r, 3).value = fact
        budget.cell(r, 4).value = diff
        for c in (2, 3, 4):
            budget.cell(r, c).number_format = '#,##0.00'

        total_plan += plan
        total_fact += fact

    last = budget_start_row + len(categories)
    budget.cell(last, 1).value = 'Итого'
    budget.cell(last, 2).value = round(total_plan, 2)
    budget.cell(last, 3).value = round(total_fact, 2)
    budget.cell(last, 4).value = round(total_plan - total_fact, 2)
    for c in (2, 3, 4):
        budget.cell(last, c).number_format = '#,##0.00'

    config.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = config.REPORT_DIR / f'finance_{month}.xlsx'
    wb.save(path)
    return path
