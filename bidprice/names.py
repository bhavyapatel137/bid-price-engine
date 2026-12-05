"""Company-name matching. GeM prints the same seller many ways
("M/S ABC TRADERS PVT. LTD.", "Abc Traders Private Limited")."""
import re

_SUFFIX = re.compile(
    r"\b(m\s*/\s*s|messrs|pvt|private|ltd|limited|llp|inc|co|company|corporation|corp|"
    r"the|and|&)\b\.?",
    re.I,
)


def norm_name(s: str | None) -> str:
    if not s:
        return ""
    s = s.lower()
    s = re.sub(r"\(.*?\)", " ", s)          # "(MSE Category: Micro)"
    s = _SUFFIX.sub(" ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def same_company(a: str | None, b: str | None) -> bool:
    na, nb = norm_name(a), norm_name(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    # one is a prefix of the other and long enough to be specific
    short, long_ = sorted((na, nb), key=len)
    return len(short) >= 8 and long_.startswith(short)
