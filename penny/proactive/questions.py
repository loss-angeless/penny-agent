"""Conservative validation of ungrounded financial questions."""
import re

from penny.agent.guardrails import rule_check

START = re.compile(r"(?i)^(?:would you like|do you want|have you|did you|are there|is there|how|what|vuoi|vorresti|hai|ci sono|come|quali|che cosa|cosa)\b")
FINANCE = re.compile(r"(?i)\b(?:cash|spend\w*|expense\w*|budget\w*|financ\w*|transaction\w*|bills?|saving\w*|contanti|spes\w*|budget|finanz\w*|transazion\w*|bollett\w*|risparmi\w*)\b")
UNSAFE = re.compile(r"(?i)\b(?:password|token|secret|iban|pin|transfer|send money|trasfer\w*|invia denaro|pagat[oa]|paid|you spent|you bought|hai speso|hai comprato)\b")


def safe_question(text):
    """Allow a single neutral finance question, with no numerical or action claims."""
    return bool(START.search(text) and FINANCE.search(text) and not UNSAFE.search(text)
                and not rule_check(text) and not re.search(r"[0-9€$£%\r\n]", text)
                and text.count('?') == 1 and text.endswith('?'))
