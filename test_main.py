import asyncio
from datetime import date, datetime
from unittest.mock import AsyncMock, MagicMock

import openpyxl
import pytest

import config
import db
import keyboards
import report
import states
import utils
from handlers import buy, categories, common, expense, report as report_handler


# ---------- Вспомогательные фикстуры ----------

@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    """Изолирует БД, шаблон Excel и папку отчётов во временной директории."""
    db_path = tmp_path / "test_finance.sqlite3"
    template_path = tmp_path / "template.xlsx"
    report_dir = tmp_path / "reports"

    monkeypatch.setattr(config, "DB_PATH", db_path)
    monkeypatch.setattr(config, "TEMPLATE_PATH", template_path)
    monkeypatch.setattr(config, "REPORT_DIR", report_dir)

    db.init_db()
    return db_path, template_path, report_dir


@pytest.fixture
def sample_template(isolated_env):
    """Создаёт минимальный Excel-шаблон, повторяющий структуру реального template.xlsx."""
    _, template_path, _ = isolated_env
    wb = openpyxl.Workbook()

    ops = wb.active
    ops.title = "Денежные операции"
    ops.append([None] * 7)
    ops.append(["Дата", "Описание", "Категория", "Сумма", "Валюта", "Курс", "Итого RUB"])
    ops.append(["01.01.2026", "Старый пример", "Прочее", 100, "THB", 3.0, 300.0])

    budget = wb.create_sheet("Бюджет")
    budget.append([None] * 4)
    budget.append([None] * 4)
    budget.append(["Итог по категориям", None, None, None])
    budget.merge_cells("A3:D3")
    budget.append(["Категория", "План", "Факт", "Разница"])
    budget.append(["Еда вне дома", 10000, 0, 10000])
    budget.append(["Продуктовый", 15000, 0, 15000])
    budget.append(["Итого", 0, 0, 0])

    wb.save(template_path)
    return template_path


def make_message(text: str = "", user_id: int = 12345):
    msg = AsyncMock()
    msg.text = text
    msg.from_user = MagicMock(id=user_id)
    msg.answer = AsyncMock()
    msg.answer_document = AsyncMock()
    return msg


def make_callback(data: str, user_id: int = 12345):
    call = AsyncMock()
    call.data = data
    call.from_user = MagicMock(id=user_id)
    call.answer = AsyncMock()
    call.message = AsyncMock()
    call.message.edit_text = AsyncMock()
    call.message.edit_reply_markup = AsyncMock()
    call.message.answer = AsyncMock()
    call.message.answer_document = AsyncMock()
    return call


def make_state(initial_data=None, current_state=None):
    data = dict(initial_data or {})
    state = AsyncMock()

    async def get_data():
        return dict(data)

    async def update_data(**kwargs):
        data.update(kwargs)

    async def get_state():
        return current_state

    async def set_state(new_state):
        nonlocal current_state
        current_state = getattr(new_state, "state", new_state)

    async def clear():
        nonlocal current_state
        data.clear()
        current_state = None

    state.get_data.side_effect = get_data
    state.update_data.side_effect = update_data
    state.get_state.side_effect = get_state
    state.set_state.side_effect = set_state
    state.clear.side_effect = clear
    return state


# ---------- Тесты парсинга ----------

@pytest.mark.parametrize(
    "raw, expected",
    [
        ("23.12.2026", date(2026, 12, 23)),
        ("2026-12-23", date(2026, 12, 23)),
        ("23/12/2026", date(2026, 12, 23)),
        ("  01.02.2026  ", date(2026, 2, 1)),
    ],
)
def test_parse_date_valid(raw, expected):
    assert utils.parse_date(raw) == expected


@pytest.mark.parametrize("raw", ["2026.12.23", "32.12.2026", "abc", ""])
def test_parse_date_invalid(raw):
    with pytest.raises(ValueError, match="Дата должна быть в формате"):
        utils.parse_date(raw)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("1250", 1250.0),
        ("1250,50", 1250.5),
        (" 1 250.75 ", 1250.75),
        ("0.01", 0.01),
    ],
)
def test_parse_number_valid(raw, expected):
    assert utils.parse_number(raw) == expected


@pytest.mark.parametrize("raw", ["0", "-10", "abc", ""])
def test_parse_number_invalid(raw):
    with pytest.raises(ValueError, match="положительное число"):
        utils.parse_number(raw)


# ---------- Тесты доступа ----------

def test_user_allowed_empty_allowlist(monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", set())
    assert utils.user_allowed(111) is True


def test_user_allowed_with_allowlist(monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", {"111", "222"})
    assert utils.user_allowed(111) is True
    assert utils.user_allowed(333) is False


# ---------- Тесты клавиатур ----------

def test_currency_keyboard(isolated_env):
    kb = keyboards.currency_keyboard()
    buttons = [btn for row in kb.inline_keyboard for btn in row]
    assert len(buttons) == len(config.DEFAULT_CURRENCIES)
    assert {b.callback_data for b in buttons} == {"cur:THB", "cur:KZT", "cur:USD"}


def test_category_keyboard(isolated_env):
    kb = keyboards.category_keyboard()
    buttons = [btn for row in kb.inline_keyboard for btn in row]
    cats = db.get_categories()
    assert len(buttons) == len(cats)
    assert buttons[0].callback_data == f"cat:{cats[0]['id']}"
    assert buttons[-1].text == cats[-1]["name"]


def test_categories_pick_keyboard(isolated_env):
    kb = keyboards.categories_pick_keyboard("del")
    buttons = [btn for row in kb.inline_keyboard for btn in row]
    assert buttons[-1].text == "⬅️ Назад"
    assert buttons[-1].callback_data == "catmgr:back"


# ---------- Тесты БД и справочников ----------

def test_init_db_creates_tables_and_seeds(isolated_env):
    with db.db() as con:
        tables = {
            row["name"]
            for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    assert {"currencies", "categories", "currency_purchases", "expenses"}.issubset(tables)
    assert len(db.get_currencies()) == len(config.DEFAULT_CURRENCIES)
    assert len(db.get_categories()) == len(config.DEFAULT_CATEGORIES)


def test_categories_crud_and_total_budget(isolated_env, monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", set())
    initial_total = db.get_total_budget()

    # Добавление
    msg_add = make_message("/add_category Спорт 8000")
    asyncio.run(categories.cmd_add_category(msg_add))
    assert db.get_total_budget() == pytest.approx(initial_total + 8000.0)
    assert "Общий бюджет" in msg_add.answer.call_args.args[0]

    # Редактирование названия и суммы
    msg_edit = make_message("/edit_category Спорт | Фитнес | 10000")
    asyncio.run(categories.cmd_edit_category(msg_edit))
    assert db.get_total_budget() == pytest.approx(initial_total + 10000.0)
    names = [r["name"] for r in db.get_categories()]
    assert "Фитнес" in names
    assert "Спорт" not in names

    # Удаление
    msg_del = make_message("/del_category Фитнес")
    asyncio.run(categories.cmd_del_category(msg_del))
    assert db.get_total_budget() == pytest.approx(initial_total)


def test_currencies_crud(isolated_env, monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", set())
    asyncio.run(common.cmd_add_currency(make_message("/add_currency EUR Евро (EUR)")))
    codes = {r["code"] for r in db.get_currencies()}
    assert "EUR" in codes

    asyncio.run(common.cmd_del_currency(make_message("/del_currency EUR")))
    codes = {r["code"] for r in db.get_currencies()}
    assert "EUR" not in codes


def test_find_sheet_found_and_missing():
    wb = openpyxl.Workbook()
    wb.active.title = "Денежные операции 2026"
    assert report.find_sheet(wb, "Денежные операции").title == "Денежные операции 2026"
    with pytest.raises(RuntimeError, match="не найден лист"):
        report.find_sheet(wb, "Несуществующий")


def test_create_report_missing_template(isolated_env):
    with pytest.raises(FileNotFoundError):
        report.create_report("2026-12")


def test_create_report_invalid_month(sample_template):
    with pytest.raises(ValueError, match="Месяц должен быть"):
        report.create_report("2026-13")


def test_create_report_success(sample_template):
    with db.db() as con:
        con.execute("DELETE FROM categories")
        con.executemany(
            "INSERT INTO categories(name, budget) VALUES(?, ?)",
            [("Еда вне дома", 10000.0), ("Продуктовый", 15000.0)],
        )
        con.execute(
            "INSERT INTO expenses(spent_on, description, category, amount, currency, rate, total_rub) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("2026-12-10", "Обед", "Еда вне дома", 500.0, "THB", 2.8, 1400.0),
        )
        con.execute(
            "INSERT INTO expenses(spent_on, description, category, amount, currency, rate, total_rub) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("2026-11-30", "Не должен попасть", "Прочее", 100.0, "THB", 2.8, 280.0),
        )

    report_path = report.create_report("2026-12")
    assert report_path.exists()
    assert report_path.name == "finance_2026-12.xlsx"

    wb = openpyxl.load_workbook(report_path)
    ops = wb["Денежные операции"]
    assert ops.cell(2, 1).value == "Дата"
    assert ops.cell(3, 1).value == "10.12.2026"
    assert ops.cell(3, 2).value == "Обед"
    assert ops.cell(3, 3).value == "Еда вне дома"
    assert ops.cell(3, 4).value == 500.0
    assert ops.cell(3, 5).value == "THB"
    assert ops.cell(3, 6).value == 2.8
    assert ops.cell(3, 7).value == 1400.0

    budget = wb["Бюджет"]
    assert budget.cell(5, 1).value == "Еда вне дома"
    assert budget.cell(5, 3).value == 1400.0
    assert budget.cell(5, 4).value == 8600.0
    assert budget.cell(6, 3).value == 0.0
    assert budget.cell(7, 1).value == "Итого"
    assert budget.cell(7, 2).value == 25000.0
    assert budget.cell(7, 3).value == 1400.0
    assert budget.cell(7, 4).value == 23600.0


# ---------- Тесты обработчиков (async) ----------

def test_guard_message_denied(monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", {"999"})
    msg = make_message(user_id=123)
    assert asyncio.run(utils.guard_message(msg)) is False
    msg.answer.assert_awaited_once()


def test_guard_callback_denied(monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", {"999"})
    call = make_callback("cur:THB", user_id=123)
    assert asyncio.run(utils.guard_callback(call)) is False
    call.answer.assert_awaited_once_with("Нет доступа", show_alert=True)


def test_cmd_myid_works_without_allowlist(monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", {"999"})
    msg = make_message(user_id=777)
    asyncio.run(common.cmd_myid(msg))
    assert "777" in msg.answer.call_args.args[0]


def test_buy_flow_saves_purchase(isolated_env, monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", set())
    state = make_state(current_state=states.BuyFlow.currency.state)

    call = make_callback("cur:THB")
    asyncio.run(common.on_currency(call, state))
    call.answer.assert_awaited_once()

    asyncio.run(buy.buy_amount(make_message("1000"), state))
    asyncio.run(buy.buy_rubles(make_message("2800"), state))
    asyncio.run(buy.buy_date(make_message("20.12.2026"), state))

    with db.db() as con:
        row = con.execute("SELECT * FROM currency_purchases").fetchone()
    assert row is not None
    assert row["currency"] == "THB"
    assert row["amount"] == 1000.0
    assert row["rubles"] == 2800.0
    assert row["rate"] == pytest.approx(2.8)
    assert row["bought_on"] == "2026-12-20"


def test_on_today_buy(isolated_env, monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", set())
    state = make_state({"currency": "THB", "amount": 500.0, "rubles": 1400.0})
    call = make_callback("today:buy")
    asyncio.run(buy.on_today_buy(call, state))

    expected_date = datetime.now(config.TIMEZONE).date().isoformat()
    with db.db() as con:
        row = con.execute("SELECT * FROM currency_purchases").fetchone()
    assert row is not None
    assert row["bought_on"] == expected_date


def test_expense_flow_without_purchase(isolated_env, monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", set())
    state = make_state({"currency": "USD", "amount": 50.0})
    msg = make_message("20.12.2026")
    asyncio.run(expense.expense_date(msg, state))
    assert "Не нашла покупку USD" in msg.answer.call_args.args[0]


def test_expense_flow_saves_expense(isolated_env, monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", set())
    with db.db() as con:
        con.execute(
            "INSERT INTO currency_purchases(currency, amount, rubles, rate, bought_on) "
            "VALUES (?, ?, ?, ?, ?)",
            ("THB", 1000.0, 2800.0, 2.8, "2026-12-01"),
        )
    cat = db.get_categories()[1]

    state = make_state(current_state=states.ExpenseFlow.currency.state)
    asyncio.run(common.on_currency(make_callback("cur:THB"), state))
    asyncio.run(expense.expense_amount(make_message("200"), state))
    asyncio.run(expense.expense_date(make_message("15.12.2026"), state))
    asyncio.run(expense.expense_description(make_message("Кофе"), state))
    asyncio.run(expense.expense_category(make_callback(f"cat:{cat['id']}"), state))

    with db.db() as con:
        row = con.execute("SELECT * FROM expenses").fetchone()
    assert row is not None
    assert row["description"] == "Кофе"
    assert row["category"] == cat["name"]
    assert row["total_rub"] == pytest.approx(560.0)


def test_cmd_rates(isolated_env, monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", set())
    with db.db() as con:
        con.execute(
            "INSERT INTO currency_purchases(currency, amount, rubles, rate, bought_on) "
            "VALUES (?, ?, ?, ?, ?)",
            ("THB", 1000.0, 2900.0, 2.9, "2026-12-10"),
        )
    msg = make_message()
    asyncio.run(common.cmd_rates(msg))
    text = msg.answer.call_args.args[0]
    assert "THB: 2.9000 RUB" in text
    assert "KZT: пока нет покупок" in text


def test_report_month_invalid_format(monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", set())
    msg = make_message("12-2026")
    asyncio.run(report_handler.report_month(msg, make_state()))
    assert "Формат месяца" in msg.answer.call_args.args[0]


def test_report_month_success(sample_template, monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", set())
    with db.db() as con:
        con.execute(
            "INSERT INTO expenses(spent_on, description, category, amount, currency, rate, total_rub) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("2026-12-05", "Такси", "Байк", 150.0, "THB", 2.8, 420.0),
        )
    msg = make_message("2026-12")
    asyncio.run(report_handler.report_month(msg, make_state()))
    msg.answer_document.assert_awaited_once()
    caption = msg.answer_document.call_args.kwargs["caption"]
    assert "2026-12" in caption
    assert "Операций: 1" in caption


def test_on_current_month(sample_template, monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", set())
    call = make_callback("report:current_month")
    asyncio.run(report_handler.on_current_month(call, make_state()))
    call.message.answer_document.assert_awaited_once()


def test_create_report_with_real_template(tmp_path, monkeypatch):
    """Проверяет create_report на реальном template.xlsx с объединёнными ячейками."""
    db_path = tmp_path / "real_test.sqlite3"
    report_dir = tmp_path / "reports"
    real_template = config.BASE_DIR / "template.xlsx"

    monkeypatch.setattr(config, "DB_PATH", db_path)
    monkeypatch.setattr(config, "TEMPLATE_PATH", real_template)
    monkeypatch.setattr(config, "REPORT_DIR", report_dir)
    db.init_db()

    with db.db() as con:
        con.execute(
            "INSERT INTO expenses(spent_on, description, category, amount, currency, rate, total_rub) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("2026-12-10", "Обед", "Еда вне дома", 500.0, "THB", 2.8, 1400.0),
        )

    report_path = report.create_report("2026-12")
    wb = openpyxl.load_workbook(report_path)

    ops = wb["Денежные операции"]
    assert ops.cell(2, 1).value == "Дата"
    assert ops.cell(3, 1).value == "10.12.2026"
    assert ops.cell(3, 2).value == "Обед"
    assert ops.cell(3, 7).value == 1400.0

    budget = wb["Бюджет"]
    assert budget.cell(3, 1).value == "Итог по категориям"
    assert budget.cell(4, 1).value == "Категория"
    assert budget.cell(6, 3).value == 1400.0   # 'Еда вне дома'
    assert budget.cell(6, 4).value == 23600.0  # 25000 - 1400
    assert budget.cell(17, 3).value == 1400.0  # 'Итого' факт

def test_expense_notifies_other_users(isolated_env, monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", {"111", "222"})
    with db.db() as con:
        con.execute(
            "INSERT INTO currency_purchases(currency, amount, rubles, rate, bought_on) "
            "VALUES (?, ?, ?, ?, ?)",
            ("THB", 1000.0, 2800.0, 2.8, "2026-12-01"),
        )
    cat = db.get_categories()[0]
    state = make_state({
        "currency": "THB",
        "amount": 100.0,
        "spent_on": "2026-12-15",
        "rate": 2.8,
        "total_rub": 280.0,
        "description": "Кофе",
    })
    call = make_callback(f"cat:{cat['id']}", user_id=111)
    call.from_user.first_name = "Рита"
    call.bot = AsyncMock()

    asyncio.run(expense.expense_category(call, state))

    call.bot.send_message.assert_awaited_once()
    assert call.bot.send_message.call_args.kwargs["chat_id"] == 222
    assert "Рита" in call.bot.send_message.call_args.kwargs["text"]
