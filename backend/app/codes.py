"""Fault-code handling: technicians type codes many ways ("F0001", "f1", "OC", "fault 0001")."""
import re

# Short family names a technician might type, with the words the manuals use.
FAMILIES = {
    "oc": "overcurrent over-current over current",
    "ov": "overvoltage over-voltage over voltage",
    "lv": "undervoltage low-voltage low voltage",
    "uv": "undervoltage low-voltage low voltage",
    "oh": "overtemperature over-heat overheat",
    "ol": "overload over-load",
    "gff": "ground fault earth fault",
}
CONTEXT = {"fault", "error", "alarm", "code", "warning", "trip"}
# Words that look like short codes but are ordinary English.
STOP = {"a", "an", "the", "is", "it", "on", "off", "in", "of", "to", "and", "or", "no", "not", "run", "set", "low", "high",
        "do", "at", "my", "can", "fan", "stop", "vfd", "motor", "drive", "pump", "what", "how", "why"}


def norm(code: str) -> str:
    """Lowercase, drop punctuation and leading zeros: "F0001" -> "f1", "0001" -> "1"."""
    code = re.sub(r"[^a-z0-9]", "", code.lower())
    return re.sub(r"^([a-z]*)0+(?=\d)", r"\1", code)


def expand(query: str) -> str:
    """Add the manual's wording for family codes, to help keyword and vector search."""
    extra = [FAMILIES[w] for w in re.findall(r"[a-z]+", query.lower()) if w in FAMILIES]
    return " ".join([query, *extra])


def match(query: str, known: set[str]) -> set[str]:
    """Which of the known (normalised) codes does the query refer to?"""
    words = re.findall(r"[A-Za-z0-9]+(?:-\d+)?", query)
    found: set[str] = set()
    for i, word in enumerate(words):
        low = word.lower()
        n = norm(word)
        if low in STOP:
            continue
        previous = {w.lower() for w in words[max(0, i - 2):i]}
        if word.isdigit():
            # A bare number is a code only if written like one ("0001") or introduced as one.
            if (word.startswith("0") and len(word) >= 3) or previous & CONTEXT:
                found |= {n} & known
            continue
        if n in known:
            found.add(n)
        elif re.fullmatch(r"f\d+", n) and n[1:] in known:  # "F0001" for a table listing "0001"
            found.add(n[1:])
        if low in FAMILIES:
            found |= {k for k in known if k.startswith(low) and len(k) <= len(low) + 2}
    return found
