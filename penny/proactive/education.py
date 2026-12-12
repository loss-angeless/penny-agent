"""Conservative checks for generic, non-interactive financial education."""
import re

from penny.agent.guardrails import rule_check

FINANCE = re.compile(r"(?i)\b(?:budget\w*|financ\w*|spend\w*|expenses?|saving\w*|cash|bills?|debt|interest|inflation|stocks?|shares?|bonds?|etfs?|funds?|portfolio|invest\w*|diversif\w*|risk|risparmio|risparmi\w*|finanz\w*|spes\w*|contanti|bollett\w*|debiti?|interessi|inflazione|azioni|obbligazioni|portafoglio|investiment\w*|diversific\w*|rischio)\b")
PERSONAL = re.compile(r"(?i)\b(?:your (?:account|balance|salary|income|spending|transactions|portfolio)|you (?:spent|bought|earned|owe|have)|hai (?:speso|comprato|guadagnato)|il tuo (?:conto|saldo|stipendio|reddito|portafoglio)|le tue (?:spese|transazioni)|password|token|secret|iban|pin)\b")

def safe_suggestion(text):
    """Only permit a short generic statement; safety is also assessed by the output guard."""
    return bool(isinstance(text, str) and text.strip() and FINANCE.search(text)
                and not PERSONAL.search(text) and not rule_check(text)
                and not re.search(r"[0-9?$€£%¿\r\n]", text))
