"""
Concept resolution for the tutor.

Every tutor reply must be logged against a real concept (GB-01), so a request has to be tied to one of
Team 1's concept ids before help is given. Nothing here guesses a default topic: if a request cannot be
matched, the caller is told so instead of the help being filed under the wrong concept.
"""

import re
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from app.content.web_misconceptions import get_default_web_rules
from app.intelligence.misconception_engine import MisconceptionEngine
from app.models.activity import Activity
from app.models.topic import Topic
from app.utilities.exceptions import ResourceNotFoundException
from ml_models.course_topics import COURSE_TAXONOMY

rule_engine = MisconceptionEngine(rules=get_default_web_rules())

# Checked in order, most specific first.
_TEXT_PATTERNS = (
    ("form_validation", r"validat|checkvalidity|constraint"),
    ("html_forms", r"\bforms?\b|<label|<input|\blabels?\b|\binputs?\b|fieldset"),
    ("css_grid_responsive", r"\bgrid\b"),
    ("css_flexbox", r"flex|justify-content|align-items|(main|cross)[ -]axis"),
    ("responsive_design", r"responsive|media quer|viewport|mobile[ -]first|breakpoint"),
    ("css_box_model_selectors", r"box[ -]model|specificity|css selector|margin|padding|cascade"),
    ("event_handling", r"\bevents?\b|addeventlistener|bubbl|preventdefault|delegation|\blisteners?\b"),
    ("dom_manipulation", r"\bdom\b|queryselector|getelementby|textcontent|innerhtml|classlist"),
    ("async_js_rest_apis", r"async|await|promise|\bfetch\b|rest api|\bjson\b"),
    ("browser_apis", r"localstorage|sessionstorage|browser api|\bstorage\b|settimeout"),
    ("databases_sql", r"\bsql\b|database|\bselect\b.+\bfrom\b|\bjoin\b"),
    ("backend_http_routing", r"backend|\brout(e|es|ing)\b|http method|express|\breq\.|middleware"),
    ("web_security_basics", r"\bxss\b|csrf|injection|web security|secrets?\b"),
    ("pwa_fundamentals", r"\bpwa\b|progressive web|service worker|manifest"),
    ("testing_debugging", r"testing|debug|unit test|breakpoints"),
    ("js_control_flow_arrays", r"\bloops?\b|\barrays?\b|\.map\(|\.filter\(|\.reduce\(|control flow|conditional"),
    ("js_variables_functions", r"\bvariables?\b|\bfunctions?\b|\bscope\b|\blet\b(?! (?:me|us)\b)|\bconst\b|closure|=>|typeof"),
    ("html_semantics", r"semantic|doctype|\bheadings?\b|<(main|nav|section|article|img|h[1-6])\b|\balt\b"),
)


@dataclass(frozen=True)
class ConceptRef:
    concept_id: str
    topic_id: Optional[int] = None
    activity: Optional[Activity] = None

    @property
    def name(self) -> str:
        meta = COURSE_TAXONOMY.get(self.concept_id)
        return meta.display_name if meta else self.concept_id


def match_concept(text: str) -> Optional[str]:
    """Match a concept id, a concept name or free text to a concept id."""
    cleaned = (text or "").strip().lower()
    if not cleaned:
        return None
    as_id = re.sub(r"[\s-]+", "_", cleaned)
    if COURSE_TAXONOMY.is_valid(as_id):
        return as_id
    for concept in COURSE_TAXONOMY.list_concepts():
        if concept.display_name.lower() == cleaned:
            return concept.concept_id
    return next((cid for cid, pattern in _TEXT_PATTERNS if re.search(pattern, cleaned)), None)


# Words that clearly name a concept. Everyday words such as "function" or "form" do not change the subject of a chat.
_CLEAR_CHANGE = {
    "form_validation", "css_grid_responsive", "css_flexbox", "responsive_design", "css_box_model_selectors", "event_handling",
    "dom_manipulation", "async_js_rest_apis", "browser_apis", "databases_sql", "web_security_basics", "pwa_fundamentals",
}


def concept_of_message(message: str, current: Optional[str]) -> Optional[str]:
    """The concept a chat message is about, staying on the current one unless another is clearly named."""
    found = match_concept(message)
    return found if current is None or found in _CLEAR_CHANGE else current


def resolve_concept(
    db: Optional[Session],
    *,
    topic_id: Optional[int] = None,
    activity_id: Optional[int] = None,
    concept_text: str = "",
    code: str = "",
    error_text: str = "",
) -> Optional[ConceptRef]:
    """Activity wins, then topic, then a named concept, then what the code and its error point to."""
    if db is not None and activity_id is not None:
        activity = db.query(Activity).filter(Activity.id == activity_id).first()
        if activity is None:
            raise ResourceNotFoundException("Activity", activity_id)
        return ConceptRef(activity.topic.code, activity.topic_id, activity)
    if db is not None and topic_id is not None:
        topic = db.query(Topic).filter(Topic.id == topic_id).first()
        if topic is None:
            raise ResourceNotFoundException("Topic", topic_id)
        return ConceptRef(topic.code, topic.id)

    concept_id = match_concept(concept_text)
    if concept_id is None and not concept_text:
        hits = rule_engine.diagnose(code=code, runtime_error=error_text)
        concept_id = hits[0]["concept_id"] if hits else match_concept(code)
    if concept_id is None:
        return None
    topic = db.query(Topic).filter(Topic.code == concept_id).first() if db is not None else None
    return ConceptRef(concept_id, topic.id if topic else None)
