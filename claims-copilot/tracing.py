"""One place that creates the Langfuse client, with PHI masking always switched on.

Every script imports get_langfuse() from here instead of calling Langfuse() itself. That way no code path can
forget the mask: names, member IDs, birth dates, SSNs, phones and emails are replaced *inside our process*, before the SDK
batches anything up and sends it over the network.

Even our synthetic data is masked. The habit is the point: the day a real claim flows through, it's already safe.
"""
import dataclasses
import hashlib
import hmac
import os
import re
import secrets
import threading
from collections import Counter, OrderedDict

from langfuse import Langfuse

from claimstream_facts import MEMBERS

REDACTED = "[REDACTED]"

# Dict keys whose value is always PHI, wherever they appear (tool output, metadata, inputs).
PHI_KEYS = {"member", "name", "member_id", "dob", "date_of_birth", "ssn", "phone", "email", "address"}

# Member IDs look like M-1001 and can have up to 12 digits.
MEMBER_ID = re.compile(r"(?i)\bM-\d+\b")

# What a person may type that no answer needs. Claim ids (CLM-261234001) and member ids (M-123456789) can look like a
# Social Security or phone number, so digits right after "M-" are left alone; so are amounts.
_START = r"(?<![\w$.])(?<![Mm]-)"
_END = r"(?!\w|[-.]\d)"
SSN = re.compile(_START + r"\d{3}([-–—. ]?)\d{2}\1\d{4}" + _END)
PHONE = re.compile(_START + r"(?:(?:\+?1[-–. ]?)?\(?\d{3}\)?[-–. ]?\d{3}[-–. ]?\d{4}|\d{3}[-–]\d{4})" + _END)
NPI_LABEL = re.compile(r"(?i)\bnpi\W{0,3}(?:(?:is|number|no)\W{0,3}){0,2}$")  # providers' public 10-digit number
EMAIL = re.compile(r"[\w.+%-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+")

# A date right after a birth label: 'DOB 1985-03-14', 'born March 14, 1985', '"dob": "1985-03-14"'.
# Dates of service are NOT PHI on their own here and stay readable, which is why we only mask labelled dates.
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DATE = (r"(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
         rf"|{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}|\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH},?\s+\d{{4}})")
DOB = re.compile(rf"(?i)\b(dob|d\.o\.b|date[ _]of[ _]birth|birth[ _]?da(?:y|te)|born)"
                 rf"(\W{{0,6}}(?:(?:is|was|on|in)\W{{1,3}}){{0,2}}){_DATE}")


def remove_identifiers(text):
    """Takes out Social Security numbers, phone numbers, email addresses and birth dates. Used on everything a member
    types, before Claude sees it. Names and member ids stay: a question can need them, and mask_phi hides them in
    traces."""
    text = DOB.sub(lambda m: f"{m.group(1)}{m.group(2)}[DOB]", text)
    text = EMAIL.sub("[EMAIL]", text)
    text = SSN.sub("[SSN]", text)
    return PHONE.sub(lambda m: m.group() if NPI_LABEL.search(text[max(0, m.start() - 30):m.start()]) else "[PHONE]",
                     text)


# Names come from the member roster: full names, then first and last names alone ("Maria's deductible").
# A real system would use an entity recogniser (e.g. Microsoft Presidio); a roster is enough for synthetic data.
# The sample members are known from the start; members of the live service are added when they sign in (remember_name).
MAX_LIVE_NAMES = 1000
_live_names = OrderedDict()  # least recently used first
_live_words = Counter()  # each word of those names; a lookup, so masking stays fast however many there are
_names_lock = threading.Lock()

_names = {part for m in MEMBERS.values() for part in [m["name"], *m["name"].split()]}
MEMBER_NAME = re.compile(r"\b(" + "|".join(sorted(map(re.escape, _names), key=len, reverse=True)) + r")\b", re.IGNORECASE)


def _words(name):
    return {word.lower() for word in re.findall(r"\w+", name) if len(word) > 1}


def remember_name(name):
    """Mask this member's name in every trace from now on."""
    with _names_lock:
        if name not in _live_names:
            _live_words.update(_words(name))
        _live_names[name] = True
        _live_names.move_to_end(name)
        if len(_live_names) > MAX_LIVE_NAMES:
            forgotten, _ = _live_names.popitem(last=False)
            _live_words.subtract(_words(forgotten))


def _mask_names(text):
    text = MEMBER_NAME.sub("[NAME]", text)
    return re.sub(r"\w+", lambda m: "[NAME]" if _live_words[m.group().lower()] > 0 else m.group(), text)


def mask_phi(*, data, **kwargs):
    """Langfuse calls this on every input, output and metadata value before it leaves the process."""
    if isinstance(data, dict):
        return {k: REDACTED if str(k).lower() in PHI_KEYS else mask_phi(data=v) for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        return [mask_phi(data=v) for v in data]
    if isinstance(data, str):
        return _mask_names(remove_identifiers(MEMBER_ID.sub("[MEMBER_ID]", data)))
    if data is None or isinstance(data, (bool, int, float)):
        return data  # nothing to hide
    # Objects: LangChain messages (pydantic) and LangGraph updates (dataclasses) arrive as objects, not dicts.
    # Turn them into plain data and mask that. Anything else is masked as text: for PHI we fail closed.
    if hasattr(data, "model_dump"):
        return mask_phi(data=data.model_dump())
    if dataclasses.is_dataclass(data) and not isinstance(data, type):
        return mask_phi(data={f.name: getattr(data, f.name) for f in dataclasses.fields(data)})
    return mask_phi(data=str(data))


# Secret salt for user aliases (USER_ID_SALT in .env). There are only about a million member ids, so with a known salt
# anyone could hash them all and reverse the aliases. If traces really leave this process (a Langfuse key is set) the
# salt is required; offline, a random one per run is enough.
# docker compose passes settings nobody filled in as "". The SDK takes an empty key as a real one: it would switch
# tracing on, and without our mask. Blank means not set.
for _name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"):
    if not os.getenv(_name):
        os.environ.pop(_name, None)

if os.getenv("LANGFUSE_PUBLIC_KEY") and not os.getenv("USER_ID_SALT"):
    raise RuntimeError("USER_ID_SALT must be set to a long random string before traces are sent to Langfuse")
_USER_ID_SALT = (os.getenv("USER_ID_SALT") or secrets.token_hex(32)).encode()


def leaves_this_process():
    """Traces go somewhere only when a Langfuse key is set."""
    return bool(os.getenv("LANGFUSE_PUBLIC_KEY"))


def pseudonymous_user_id(member_id):
    """A stable alias for a member, e.g. M-1001 -> 'u-3f9a1c2b7d4e'. Same member, same alias, so Langfuse can group
    a member's traces and costs. Without the salt nobody can turn the alias back into the member ID."""
    if not member_id:
        return None
    return "u-" + hmac.new(_USER_ID_SALT, member_id.strip().upper().encode(), hashlib.sha256).hexdigest()[:12]


def get_langfuse(**overrides) -> Langfuse:
    """The Langfuse client for this app. Keys and URL come from the environment (.env), never from code.

    Langfuse keeps one set of settings per public key, and the FIRST client created for a key wins, mask included.
    @observe, get_client() and LangChain's CallbackHandler all reuse it.
    """
    return Langfuse(mask=mask_phi, **overrides)


# Register the masked client the moment this module is imported. If @observe or get_client() ran first, they would
# create an unmasked client for the same key, and a later get_langfuse() could not add the mask back.
# With no key there is nothing to send (offline runs), so there is nothing to protect yet.
if os.getenv("LANGFUSE_PUBLIC_KEY"):
    get_langfuse()
