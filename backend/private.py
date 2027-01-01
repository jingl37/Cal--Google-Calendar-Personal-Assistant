"""Details Nico never remembers: card, phone and ID numbers, addresses, passwords.

An address may be an event's location, and that is the only place it is kept.
"""

import re

_STREET = (r"street|st|avenue|ave|road|rd|boulevard|blvd|drive|dr|lane|ln|court|ct|crescent|cres|way|place|pl|parkway|pkwy|"
           r"terrace|highway|hwy|square|sq")
_NOT_A_HOUSE = r"(?!(?:min|hour|hr|h\b|day|week|month|year|time|km|mile|mi\b|m\b|am\b|pm\b|lap|people|friend|kid)\w*)"

_NUMBERS = [
    r"(?<!\w)(?:\d[ -]?){12,18}\d(?!\d)",  # cards and bank accounts
    r"(?<!\w)\+\d[\d ().-]{6,}\d",  # phones, with a country code
    r"(?<!\w)(?:1[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}(?!\d)",  # and without
    r"(?<![\w-])\d{3}[-.]\d{4}(?![\d-])",
    r"(?<![\w-])\d{3}[ -]\d{2,3}[ -]\d{3,4}(?![\d-])",  # SIN, SSN
    r"(?<!\w)\d{8,}(?!\w)",
    # "my locker code is 4471", "password: hunter2"
    r"\b(?:password|passcode|passphrase|pin|cvv|cvc|(?<!zip )(?<!postal )(?<!dress )code)\b(?: number)?\s*(?:is|:|=)\s*\S+",
    r"\b(?:passport|licen[cs]e|sin|ssn|student|health card|insurance|account|card)(?: (?:number|no\.?|id|#))?\s*(?:is|:|=|#)\s*(?=\S*\d)\S+",
]
_PLACES = [
    rf"(?<![\w:.])\d{{1,6}}[a-z]?\s+{_NOT_A_HOUSE}(?:[\w.'’-]+\s+){{1,4}}?(?:{_STREET})\b\.?",
    r"\bp\.?\s?o\.? box \d+",
    r"\b[a-z]\d[a-z][ -]?\d[a-z]\d\b",  # Canadian postal code
    r"\baddress(?: is|:)\s*.+",
    r"\b[\w.+-]+@[\w-]+\.[\w.]+",
]
NUMBERS = re.compile("|".join(_NUMBERS), re.I)
ANY = re.compile("|".join(_NUMBERS + _PLACES), re.I)


def may_remember(fact: str) -> bool:
    return not ANY.search(fact)


def without(text: str) -> str:
    """A title with those details cut out, so "Dentist 416-555-0199" is still "Dentist"."""
    return ANY.sub(" ", text)


def hide_numbers(text: str) -> str:
    """For the saved chat. Addresses stay, because the next message may need one as a location."""
    return NUMBERS.sub("[number not saved]", text)
