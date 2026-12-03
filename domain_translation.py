"""Catalog-trained deterministic translation memory, terminology and safe EN upgrades.

No new API keys or runtime dependencies. The entries in the TSVs are reviewed
translations of actual catalog terminology, not unverified machine translations.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
_ARABIC = re.compile(r"[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufeff]")
_MARKS = re.compile(r"[\u064b-\u065f\u0670\u0640]")
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_PREFIX = re.compile(r"^\s*((?:[-•*–—]|\d{1,2}[.)-])\s*)")
_SUFFIX = re.compile(r"([.:،؛!؟]+)$")


def normalize(value):
    value = str(value or "").translate(_DIGITS)
    value = _MARKS.sub("", value)
    value = value.translate(str.maketrans("أإآى", "اااي"))
    return re.sub(r"\s+", " ", value).strip().casefold()


def load_rows(name):
    rows = {}
    for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        ar, en = line.split("\t", 1)
        key = normalize(ar)
        if key in rows and rows[key] != en.strip():
            raise ValueError(f"Conflicting translation for {ar!r}")
        if _ARABIC.search(en):
            raise ValueError(f"Non-English translation for {ar!r}")
        rows[key] = en.strip()
    return rows


MEMORY = load_rows("ios-translation-memory.tsv")
PHRASES = load_rows("ios-translation-glossary.tsv")

# Restricted resource names let new variants use the same game vocabulary
# without creating speculative meanings for arbitrary Arabic nouns.
_RESOURCES = {
    "عملات": "coins", "عملات معدنية": "coins", "عملة": "coins",
    "نقود": "money", "أموال": "money", "ذهب": "gold", "جواهر": "gems",
    "ألماس": "diamonds", "ماس": "diamonds", "أحجار كريمة": "gems",
    "فضة": "silver", "ذخيرة": "ammo", "طاقة": "energy",
    "أرواح": "lives", "حياة": "lives", "صحة": "health", "حركات": "moves",
    "معززات": "boosters", "تعزيزات": "boosters", "نجوم": "stars",
    "مفاتيح": "keys", "نيترو": "nitro", "موارد": "resources",
    "وقود": "fuel", "تلميحات": "hints", "متانة": "durability",
    "عناصر": "items", "مهارات": "skills", "نقاط حياة": "HP",
    "نقاط خبرة": "XP", "قفزات": "jumps", "وقت": "time",
}
_RESOURCES = {normalize(k): v for k, v in _RESOURCES.items()}
_UNLIMITED = re.compile(r"^(.+?) (?:غير محدود(?:ة)?|لا نهائي(?:ة)?|بلا حدود)$")


def _parts(line):
    line = line.strip().translate(_DIGITS)
    marker = _PREFIX.match(line)
    prefix = marker.group(1).rstrip() + " " if marker else ""
    if marker:
        line = line[marker.end():].strip()
    suffix = _SUFFIX.search(line)
    punct = suffix.group(1) if suffix else ""
    if suffix:
        line = line[:suffix.start()].rstrip()
    return prefix, line, punct


def reviewed_line(line):
    if not line.strip():
        return ""
    prefix, body, punct = _parts(line)
    key = normalize(body)
    translated = MEMORY.get(key)
    if translated is None:
        match = _UNLIMITED.fullmatch(key)
        if match and match.group(1) in _RESOURCES:
            translated = "Unlimited " + _RESOURCES[match.group(1)]
    if translated is None:
        return None
    # Preserve bullet/number prefixes and sentence/list punctuation.
    return prefix + translated + punct.translate(str.maketrans("،؛؟", ",;?"))


def memory_translate(text, fallback):
    """Use trusted lines offline; keep contiguous unknown lines together."""
    out, pending = [], []
    def flush():
        if pending:
            out.append(fallback("\n".join(pending)))
            pending.clear()
    for line in text.split("\n"):
        translated = reviewed_line(line)
        if translated is None:
            pending.append(line)
        else:
            flush()
            out.append(translated)
    flush()
    return "\n".join(out).strip()


def upgrade_cached(source, english):
    """Upgrade only confidently matched lines; never retranslate all apps at once.

    A full known description is regenerated offline. Partial refresh requires
    identical line counts and list structure, so an old collapsed/reordered
    translation is not accidentally associated with another feature.
    """
    ar_lines = source.split("\n")
    reviewed = [reviewed_line(line) for line in ar_lines]
    if all(line is not None for line in reviewed):
        return "\n".join(reviewed).strip()
    en_lines = english.split("\n")
    if len(ar_lines) != len(en_lines):
        return english
    for a, e in zip(ar_lines, en_lines):
        if bool(a.strip()) != bool(e.strip()):
            return english
        if bool(_PREFIX.match(a)) != bool(_PREFIX.match(e)):
            return english
        # Numbered steps must be matched by identical numbering, not position alone.
        a_mark, _, _ = _parts(a)
        e_mark, _, _ = _parts(e)
        if (a_mark[:1].isdigit() or e_mark[:1].isdigit()) and a_mark.strip() != e_mark.strip():
            return english
    return "\n".join(new if new is not None else old
                     for new, old in zip(reviewed, en_lines)).strip()


# To preserve source morphology/context, generic single-word noun/verb locks
# (e.g. "تطبيق", "تفعيل") are deliberately excluded from the old glossary.
# Only explicit technical terms or sufficiently specific existing multiword
# phrases are protected; exact full feature lines take precedence above.
def _arabic_phrase_pattern(phrase):
    # Account for common spelling variants and optional diacritics without
    # matching inside larger words. Keep prefixes/suffixes in the translated text.
    forms = {"ا": "[اأإآ]", "ي": "[يى]", "ه": "[هة]", "ة": "[هة]"}
    atoms = []
    for char in phrase:
        if char.isspace():
            atoms.append(r"\s+")
        else:
            atoms.append(forms.get(char, re.escape(char)) + r"[\u064b-\u065f\u0670\u0640]*")
    return "".join(atoms)


def compile_terminology(legacy):
    combined = {}
    for ar, en in legacy.items():
        if _ARABIC.search(ar) and len(ar.split()) >= 2:
            combined[normalize(ar)] = en
        elif not _ARABIC.search(ar):
            combined[normalize(ar)] = ar
    combined.update(PHRASES)
    # Retain explicit brand and technical acronyms; no generic English-word locks.
    combined.update({"jit": "JIT", "ipa": "IPA", "ios": "iOS", "iphone": "iPhone",
                     "ipad": "iPad", "app store": "App Store", "udid": "UDID",
                     "face id": "Face ID", "touch id": "Touch ID", "dylib": "dylib",
                     "carplay": "CarPlay", "tvos": "tvOS", "app groups": "App Groups"})
    keys = sorted(combined, key=len, reverse=True)
    patterns = [_arabic_phrase_pattern(key) for key in keys]
    literal = r"(?P<literal>https?://[^\s<>]+|@[A-Za-z0-9_]+|(?:com|org|net|io)\.[A-Za-z0-9_]+(?:\.[A-Za-z0-9_-]+)+)"
    pattern = re.compile(literal + r"|(?<!\w)(?:" + "|".join(patterns) + r")(?!\w)", re.IGNORECASE)
    return pattern, combined


def protect(text, compiled):
    pattern, terms = compiled
    tokens = {}
    def replace(match):
        raw = match.group(0)
        chosen = raw if match.group("literal") else terms.get(normalize(raw))
        if chosen is None:  # e.g. ة/ه spelling variant
            key = normalize(raw).replace("ة", "ه")
            chosen = next((en for ar, en in terms.items() if ar.replace("ة", "ه") == key), None)
        if chosen is None:
            return raw
        token = f"QQKIRATERM{len(tokens)}QQ"
        tokens[token] = chosen
        return " " + token + " "
    return pattern.sub(replace, text), tokens
