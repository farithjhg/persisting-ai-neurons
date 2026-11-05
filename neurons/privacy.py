"""Masking of personal data in what people type.

Applied before a message is understood or stored, so neither the LLM nor any file on disk ever holds the
original. Masked: payment card numbers (only Luhn-valid ones, so quantities, prices and other numbers are left
alone), phone numbers and email addresses.

Masking errs on the side of privacy: a long number that looks like a phone number (a booking reference, say) is
masked too, while ordinary quantities, prices, times and dates are left alone.

Known limits:
- A card glued to other digits with no separator at all ("99994111111111111111") is not found.
- Long grouped numbers sometimes contain a Luhn-valid span and are masked as [card]; a long number typed right
  next to a card can be masked together with it. Both err on the side of privacy.
"""

import re

# The left anchor keeps this linear: a match can't start in the middle of a run of word characters.
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# A run of digit groups separated by a dash or dot and/or up to three spaces, tabs or newlines
# ("4111 1111 1111 1111 123", "4111 - 1111 - 1111 - 1111"). The lookahead requires a separator between groups.
DIGIT_RUN = re.compile(r"(?<!\d)\d+(?:(?=[\s.-])\s{0,3}[.-]?\s{0,3}\d+)*")
GROUP = re.compile(r"\d+")
# Optional +country code and (area code), then 6-14 more digits grouped by spaces, dots or dashes.
# The lookarounds stop it from matching a slice of a longer number.
PHONE = re.compile(r"(?<![\w+])(?<!\d[ .-])(?:\+\d{1,3}[ .-]?)?(?:\(\d{2,4}\)[ .-]?)?\d(?:[ .-]?\d){5,13}"
                   r"(?![\w])(?![ .-]?\d)")
# Dates and year ranges that are shaped like phone numbers but aren't.
NOT_A_PHONE = re.compile(r"\d{4}[.-]\d{2}[.-]\d{2}|\d{2}[.-]\d{2}[.-]\d{4}|(?:19|20)\d{2}-(?:19|20)\d{2}")


_DOUBLED = [0, 2, 4, 6, 8, 1, 3, 5, 7, 9]  # a digit doubled, with its two digits summed


def _luhn(digits):
    rev = digits[::-1]
    return (sum(map(int, rev[0::2])) + sum(_DOUBLED[int(c)] for c in rev[1::2])) % 10 == 0


# How card numbers are written: one block, 4-4-4-4, Amex 4-6-5, Diners 4-6-4, 19 digits as 4-4-4-4-3.
CARD_LAYOUTS = {(4, 4, 4, 4), (4, 6, 5), (4, 6, 4), (4, 4, 4, 4, 3)}


def _cards(m):
    """Mask every card number inside a run of digit groups.

    A candidate is a span of whole groups with 13-19 digits that passes the Luhn check. Overlapping
    candidates form a cluster, and the whole cluster is masked, so no digit of a card survives whatever is
    typed around it. One refinement keeps quantities and other short numbers: when a cluster contains a candidate in
    a standard card layout, short groups (1-3 digits) that only the other candidates reach are left alone
    ("4111 1111 1111 1111 2 items" keeps its "2")."""
    run = m.group(0)
    groups = [(g.start(), g.end()) for g in GROUP.finditer(run)]
    sizes = [e - s for s, e in groups]
    candidates = []
    for i in range(len(groups)):
        digits = ""
        for j in range(i, len(groups)):
            digits += run[groups[j][0]:groups[j][1]]
            if len(digits) > 19:
                break
            if len(digits) >= 13 and _luhn(digits):
                candidates.append((i, j))
    clusters = []  # [first group, last group, candidates]
    for i, j in sorted(candidates):
        if clusters and i <= clusters[-1][1]:
            clusters[-1][1] = max(clusters[-1][1], j)
            clusters[-1][2].append((i, j))
        else:
            clusters.append([i, j, [(i, j)]])
    out, pos = [], 0
    for first, last, members in clusters:
        standard = [(i, j) for i, j in members if i == j or tuple(sizes[i:j + 1]) in CARD_LAYOUTS]
        if standard:
            core_first = min(i for i, _ in standard)
            core_last = max(j for _, j in standard)
            outside = list(range(first, core_first)) + list(range(core_last + 1, last + 1))
            if all(sizes[k] <= 3 for k in outside):
                first, last = core_first, core_last
        out += [run[pos:groups[first][0]], "[card]"]
        pos = groups[last][1]
    out.append(run[pos:])
    return "".join(out)


def _phone(m):
    text = m.group(0)
    if NOT_A_PHONE.fullmatch(text):
        return text
    return "[phone]" if 7 <= len(re.sub(r"\D", "", text)) <= 15 else text


def mask(text):
    """Replace card numbers, phone numbers and email addresses with [card], [phone] and [email]."""
    text = EMAIL.sub("[email]", text)
    text = DIGIT_RUN.sub(_cards, text)
    return PHONE.sub(_phone, text)
