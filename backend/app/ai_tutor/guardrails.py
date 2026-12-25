"""
Guardrails applied to every model-written reply before a learner sees it (guide, section 6).

The language model is not trusted to follow its instructions. Each rule is checked on the text it returned:
no full solution below L5, no grading or mastery claims, and no rule codes that Team 2 did not report.
A reply that cannot be repaired raises `UnusableReply`, and the caller answers from the built-in templates.
"""

import re
from difflib import SequenceMatcher
from typing import Iterable, List

from ml_models.error_diagnosis import WEB_DIAGNOSTIC_RULES

RULE_CODES = frozenset(rule.error_code for rule in WEB_DIAGNOSTIC_RULES)
CODE_OMITTED = "[Code left out so you can write this part yourself.]"
HTML_OMITTED = "<!-- Complete HTML solution omitted to support active learning -->"
MIN_USEFUL_CHARS = 25

_FENCE = re.compile(r"```([^\n`]*)\n(.*?)(?:```|\Z)", re.DOTALL)
_HTML_DOCUMENT = re.compile(r"(?:<!doctype\s+html[^>]*>\s*)?<html\b.*?(?:</html\s*>|(?=```)|\Z)", re.IGNORECASE | re.DOTALL)
_CODE_LINE = re.compile(r"[;{}]\s*$|^\s*<|=>|^\s*(?:const|let|var|function|SELECT|FROM|WHERE)\b")


class UnusableReply(ValueError):
    """The model's reply breaks a rule that cannot be fixed by trimming it."""


class SolutionWithheld(UnusableReply):
    """The reply would have given a solution the learner may not see yet."""


# ---------------------------------------------------------------- solutions

def _normalise(code: str) -> str:
    return re.sub(r"\s+", "", code).lower().replace('"', "'")


def _fragments(code: str) -> List[str]:
    """Split code into the small pieces that matter: attributes, declarations, statements and SQL clauses."""
    code = re.sub(r"/\*.*?\*/|<!--.*?-->|(?m:^\s*(?://|--).*$)", " ", code, flags=re.DOTALL)
    code = re.sub(r"<(\w+)([^<>]*)>", lambda m: f"\n<{m[1]}\n" + "\n".join(re.findall(r"[\w-]+(?:=(?:\"[^\"]*\"|'[^']*'))?", m[2])) + "\n", code)
    code = re.sub(r"\b(from|where|order\s+by|group\s+by|having|join|values|set)\b", r"\n\1", code, flags=re.IGNORECASE)
    pieces = (_normalise(p) for p in re.split(r"[;{}\n]", code))
    return list(dict.fromkeys(p for p in pieces if len(p) >= 6))


def reveals_solution(text: str, solution: str, student_code: str = "") -> bool:
    """True when `text` hands over (nearly) everything the learner still had to write."""
    if not solution.strip():
        return False
    reply, known = _normalise(text), _normalise(student_code)
    if _normalise(solution) in reply and _normalise(solution) not in known:
        return True
    fragments = _fragments(solution)
    missing = [f for f in fragments if f not in known]
    if len(missing) >= 2 and sum(f in reply for f in missing) / len(missing) >= 0.8:
        return True
    return bool(missing) and len(fragments) >= 3 and any(
        all(f in _normalise(block) for f in fragments) for _, block in _FENCE.findall(text)
    )


def _corrects_student_line(block: str, student_code: str) -> bool:
    """True when a line in `block` is the learner's own line with the fix already made."""
    own = [n for n in map(_normalise, student_code.splitlines()) if len(n) >= 12]
    return any(
        len(line) >= 12 and line not in own and any(SequenceMatcher(None, line, mine).ratio() >= 0.8 for mine in own)
        for line in map(_normalise, block.splitlines())
    )


def _block_allowed(level: int, block: str, student_code: str, example_ok: bool) -> bool:
    lines = [line for line in block.splitlines() if line.strip()]
    if example_ok:
        return len(lines) <= 8
    if level <= 1:
        return False
    if level < 4 and _corrects_student_line(block, student_code):
        return False
    if len(lines) <= 3:
        return True
    if level == 3:  # a plan in words is fine; the label on the block is not trusted
        return sum(bool(_CODE_LINE.search(line)) for line in lines) < len(lines) / 3
    return level >= 4 and "todo" in block.lower()


def withhold_solution(
    text: str, level: int, solution: str = "", student_code: str = "", example_ok: bool = False
) -> str:
    """Remove code that is too complete for `level`. `example_ok` allows one short teaching snippet."""
    if level >= 5:
        return text
    if reveals_solution(text, solution, student_code):
        raise SolutionWithheld("The model's reply contained the full solution.")
    text = _HTML_DOCUMENT.sub(lambda m: HTML_OMITTED if "<body" in m[0].lower() else m[0], text)

    def check(match: re.Match) -> str:
        if HTML_OMITTED in match[2] or not _block_allowed(level, match[2], student_code, example_ok):
            return CODE_OMITTED if HTML_OMITTED not in match[2] else HTML_OMITTED
        return match[0]

    text = _FENCE.sub(check, text)
    if len(text.replace(CODE_OMITTED, "").replace(HTML_OMITTED, "").strip()) < MIN_USEFUL_CHARS:
        raise SolutionWithheld("Nothing useful was left after removing solution code.")
    return text


# ---------------------------------------------------------------- claims the tutor may not make

_CLAIMS = re.compile(
    r"""
      \d+(?:\.\d+)?\s*(?:%|percent)\s*(?:likely|chance|sure|certain|confident|probab|mastery|mastered)
    | (?:likelihood|probability|confidence|mastery)\b[^.!?\n]{0,40}?\b(?:0?\.\d+|\d+(?:\.\d+)?\s*(?:%|percent))
    | \byour\s+(?:code|solution|answer|submission|work)\s+(?:is|looks)\s+(?:now\s+)?(?:\w+ly\s+)?(?:correct|perfect|right|bug-free|wrong|incorrect)\b
    | \byou(?:'ve|\s+have)?\s+(?:passed|failed|mastered)\b
    | \b(?:score|grade|marks?)\b[^.!?\n]{0,20}?\b\d+
    | \bfull\s+marks\b
    """,
    re.IGNORECASE | re.VERBOSE,
)
_CONDITIONAL = re.compile(r"\b(?:if|whether|once|until|when)\b", re.IGNORECASE)
_SURE_MISCONCEPTION = re.compile(r"\b(?:an?\s+|the\s+)?(?:confirmed|clear|definite|serious)\s+misconception", re.IGNORECASE)


def remove_claims(text: str) -> str:
    """Drop sentences that grade the learner or state mastery as a number. Code blocks are left alone."""
    out, last = [], 0
    for fence in list(_FENCE.finditer(text)) + [None]:
        prose = text[last : fence.start() if fence else len(text)]
        kept = [
            s for s in re.split(r"(?<=[.!?])(?=\s)|(?=\n)", prose) if not _CLAIMS.search(s) or _CONDITIONAL.search(s)
        ]
        out.append(_SURE_MISCONCEPTION.sub("a possible misconception", "".join(kept)))
        if fence:
            out.append(fence[0])
            last = fence.end()
    cleaned = "".join(out).strip()
    if len(cleaned) < MIN_USEFUL_CHARS:
        raise UnusableReply("The model's reply only graded the learner.")
    return cleaned


def check_grounding(text: str, detected_codes: Iterable[str]) -> None:
    """Reject a reply that names an error rule Team 2 did not report for this code."""
    named = set(re.findall(r"\b[A-Z]+(?:_[A-Z]+)+\b", text)) & RULE_CODES
    invented = named - set(detected_codes)
    if invented:
        raise UnusableReply(f"The model named rules that were not detected: {', '.join(sorted(invented))}.")
