from aiogram.fsm.state import State, StatesGroup


class BuyFlow(StatesGroup):
    currency = State()
    amount = State()
    rubles = State()
    bought_on = State()


class ExpenseFlow(StatesGroup):
    currency = State()
    amount = State()
    spent_on = State()
    description = State()
    category = State()


class CategoryFlow(StatesGroup):
    add_name = State()
    add_budget = State()
    edit_name = State()
    edit_budget = State()


class ReportFlow(StatesGroup):
    month = State()
