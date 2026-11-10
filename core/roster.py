"""Roster check: does a signup's name match the MAAS roster entry for each lot they claim?

Rules (agreed Nov 2026):
- The lot does most of the work; the name only has to confirm the person belongs to it.
- Surname must match a name on the lot's entry. Case, accents, apostrophes, hyphens and spaces
  are ignored; one typo is allowed for surnames of 5+ letters.
- First name matches a (different) name on the entry exactly, as a nickname (NicknameGroup),
  as a shortened form (Chris / Christopher), against an initial (L.), with one typo (5+ letters),
  or the entry lists no first names at all (trusts).
- Surname only -> manual approval, with the reason. At least one claimed lot must fully match;
  lots that don't match are left off the account and listed for the office.
- At most AUTO_APPROVE_PER_LOT approved accounts per lot before new ones go to manual.
"""
import re
import unicodedata
from dataclasses import dataclass, field

from .models import Lot, Member, NicknameGroup, RosterEntry

AUTO_APPROVE_PER_LOT = 4
NOISE = {"family", "trust", "living", "revocable", "estate", "of", "the", "and", "ii", "iii", "iv", "jr", "sr"}


def norm(text):
    text = unicodedata.normalize("NFKD", text or "")
    return re.sub(r"[^a-z]", "", text.encode("ascii", "ignore").decode().lower())


def typo1(a, b):
    """True if a and b differ by one typo: an inserted, deleted or changed letter, or two
    neighbouring letters swapped (Halvreson / Halverson)."""
    if a == b:
        return True
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]:
            return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = j = edits = 0
    while i < len(a) and j < len(b):
        if a[i] != b[j]:
            edits += 1
            if edits > 1:
                return False
            if len(a) == len(b):
                i += 1
            j += 1
        else:
            i += 1
            j += 1
    return edits + (len(b) - j) <= 1


@dataclass
class Token:
    text: str               # normalized letters
    initial: bool           # a lone letter like the "L" in "James & L. Whitcombe"
    words: frozenset        # which words of the entry this form comes from


def entry_tokens(members):
    """All name parts of a roster entry, plus joined/split forms of multi-part surnames."""
    raw = re.findall(r"[A-Za-z][A-Za-z'.\-]*", members.replace("&", " "))
    tokens, words = [], []
    for w in raw:
        n = norm(w)
        if not n or n in NOISE:
            continue
        i = len(words)
        words.append(n)
        tokens.append(Token(n, len(n) == 1, frozenset({i})))
        for piece in w.split("-"):               # Hartwell-Pryce -> hartwell, pryce too
            p = norm(piece)
            if p and p != n and len(p) > 1:
                tokens.append(Token(p, False, frozenset({i})))
    for i in range(len(words) - 1):              # Vander Kolk -> vanderkolk
        tokens.append(Token(words[i] + words[i + 1], False, frozenset({i, i + 1})))
    return tokens


def _nicknames():
    groups = [g.name_set() for g in NicknameGroup.objects.all()]
    lookup = {}
    for g in groups:
        for n in g:
            lookup.setdefault(n, set()).update(g)
    return lookup


def surname_matches(typed, candidate):
    if not typed or not candidate:
        return False
    if typed == candidate:
        return True
    return len(candidate) >= 5 and typo1(typed, candidate)   # the roster's spelling sets the 5-letter minimum


def first_matches(typed, candidate, nick):
    if candidate.initial:
        return typed[:1] == candidate.text
    c = candidate.text
    if typed == c or c in nick.get(typed, ()):
        return True
    shorter, longer = sorted((typed, c), key=len)
    if len(shorter) >= 3 and longer.startswith(shorter):
        return True
    return len(c) >= 5 and typo1(typed, c)


@dataclass
class LotResult:
    lot: str
    level: str          # "full", "surname", "none", "not_on_roster"
    detail: str
    entry: RosterEntry = None


def match_name(first, last, entry, nick=None):
    """Return (level, detail) for one roster entry."""
    nick = _nicknames() if nick is None else nick
    tokens = entry_tokens(entry.members)
    typed_last_forms = {norm(last)} | {norm(p) for p in re.split(r"[-\s]", last or "") if norm(p)}
    typed_first = norm(first.split()[0]) if first and first.split() else ""

    for t in tokens:
        if t.initial or not any(surname_matches(f, t.text) for f in typed_last_forms):
            continue
        others = [o for o in tokens if not (o.words & t.words) and len(o.words) == 1]
        how = "exact" if t.text in typed_last_forms else "one-letter difference"
        if not others:
            return "full", f"surname matched ({how}); entry lists no first names"
        hit = next((o for o in others if typed_first and first_matches(typed_first, o, nick)), None)
        if hit:
            return "full", f"surname matched ({how}), first name '{first}' matched '{hit.text}'"
        return "surname", f"surname matched ({how}), but first name '{first}' didn't match the entry"
    return "none", f"surname '{last}' not on the entry"


def check_member(member):
    """Run the roster check for a member's claimed lots.

    Returns (approve, note, matched_lots). Approves when at least one claimed lot fully matches
    (and isn't over the per-lot account limit). Only matched lots should stay on the account;
    the note lists the ones that didn't match, for the office."""
    user = member.user
    nick = _nicknames()
    rank = {"full": 2, "surname": 1, "none": 0, "not_on_roster": -1}
    results = []
    for lot in member.lots.all():
        entries = list(RosterEntry.objects.filter(lot=lot.number))
        if not entries:
            results.append(LotResult(lot.number, "not_on_roster", "lot isn't on the roster"))
            continue
        best = None
        for e in entries:
            level, detail = match_name(user.first_name, user.last_name, e, nick)
            if best is None or rank[level] > rank[best.level]:
                best = LotResult(lot.number, level, detail, e)
        results.append(best)

    def line(r, extra=""):
        who = f' ("{r.entry.members}", {r.entry.membership})' if r.entry else ""
        return f"Lot {r.lot}{who}: {r.detail}{extra}"

    matched, unmatched = [], []
    for r in results:
        if r.level != "full":
            unmatched.append(line(r))
            continue
        taken = (Member.objects.filter(status=Member.Status.APPROVED, lots__number=r.lot)
                 .exclude(pk=member.pk).distinct().count())
        if taken >= AUTO_APPROVE_PER_LOT:
            unmatched.append(line(r, f"; but the lot already has {taken} approved accounts, so a person should check"))
        else:
            matched.append(r)

    if matched:
        note = "Matched the roster: approved automatically.\n" + "\n".join(line(r) for r in matched)
        if unmatched:
            note += "\nNot added to the account (didn't match):\n" + "\n".join(unmatched)
    else:
        note = "Needs manual approval.\n" + "\n".join(unmatched)
    return bool(matched), note, [r.lot for r in matched]


def still_matches(member, lot):
    """After a roster change: does this member's name still match an entry on this lot?"""
    nick = _nicknames()
    return any(match_name(member.user.first_name, member.user.last_name, e, nick)[0] == "full"
               for e in RosterEntry.objects.filter(lot=lot))
