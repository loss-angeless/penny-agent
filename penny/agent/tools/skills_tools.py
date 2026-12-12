"""Read bundled skill instructions through a strict name allowlist."""
from pathlib import Path
from langchain_core.tools import tool


@tool
def read_skill(name: str) -> str:
    """Read instructions for budget, report, comparison, transactions, documents or reminders."""
    if name not in {'budget', 'report', 'comparison', 'transactions', 'documents', 'reminders'}:
        raise ValueError('Unknown skill')
    return (Path(__file__).resolve().parents[1] / 'skills' / (name + '.md')).read_text(encoding='utf-8')
