"""Controlled user-requested updates to reminders and response style."""
from langchain_core.tools import tool
from penny.proactive.memory import Autonomy


def memory_tools(db, account_id):
    store = Autonomy(db, account_id)

    # LangGraph runs async tools on the event-loop thread that owns the SQLite
    # connection; synchronous tools would be dispatched to a worker thread.
    @tool
    async def create_financial_reminder(description: str, due_at: str) -> dict:
        """Save an explicit personal-finance reminder; due_at is local YYYY-MM-DD or YYYY-MM-DDTHH:MM. Never use for nonfinancial requests."""
        return store.add_reminder(description, due_at)

    @tool
    async def list_financial_reminders() -> list[dict]:
        """List the user's pending personal-finance reminders."""
        return store.reminders()

    @tool
    async def cancel_financial_reminder(reminder_id: str) -> dict:
        """Cancel a reminder only when explicitly requested by the user."""
        return {'cancelled': store.cancel_reminder(reminder_id)}

    @tool
    async def update_financial_reminder(reminder_id: str, description: str, due_at: str) -> dict:
        """Change a pending reminder when explicitly requested. Use YYYY-MM-DD or YYYY-MM-DDTHH:MM local time."""
        from datetime import datetime
        parsed = datetime.fromisoformat(due_at)
        value = description.strip()
        if not value or len(value) > 500 or parsed.tzinfo is not None:
            raise ValueError('Invalid reminder description or local date')
        with db.connection:
            result = db.connection.execute("UPDATE autonomy_reminders SET description=?,due_at=? WHERE reminder_id=? AND account_id=? AND status='pending'", (value, parsed.isoformat(), reminder_id, account_id))
        return {'updated': bool(result.rowcount), 'description': value, 'due_at': parsed.isoformat()}

    @tool
    async def set_response_preference(preference: str) -> dict:
        """Save an explicitly requested response-style preference, such as a friendly or formal tone."""
        value = preference.strip()
        if not value or len(value) > 500:
            raise ValueError('Preference must contain 1-500 characters')
        store.update(response_preference=value)
        return {'preference': value}

    return [create_financial_reminder, list_financial_reminders, cancel_financial_reminder, update_financial_reminder, set_response_preference]
