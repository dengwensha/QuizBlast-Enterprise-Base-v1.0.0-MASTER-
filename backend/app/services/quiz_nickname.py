"""Bounded validation for new Quiz identities; never rewrite stored names."""
import unicodedata


def nickname_key(name):
    # Compatibility equivalence is only a collision check, not a display rewrite.
    return unicodedata.normalize('NFKC', name).casefold()


def valid_new_nickname(raw):
    name = raw.strip()
    if not 1 <= len(name) <= 24:
        return False
    for char in raw:
        code = ord(char)
        category = unicodedata.category(char)
        if category.startswith('C') or category in {'Zl', 'Zp'}:
            return False
        # Additional invisible marks/fillers outside Unicode category Cf.
        if (code in {0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x3164, 0xFFA0}
                or 0x180B <= code <= 0x180D or code == 0x180F
                or 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF):
            return False
    if not any(unicodedata.category(char)[0] in {'L', 'N', 'P', 'S'} for char in name):
        return False
    return nickname_key(name) not in {'host', 'display'}
