"""
Built-in teaching content, used whenever the language model is unavailable or its reply is unusable (FR-07).

The six core concepts have hand-written material for every help level. The other twelve have an analogy, a short
example and a guiding question; their pitfalls and steps come from Team 2's rule catalogue and Team 1's taxonomy.
"""

import re
from typing import Any, Dict, List, Optional

from app.ai_tutor.learner_policy import TutoringState
from ml_models.course_topics import COURSE_TAXONOMY
from ml_models.error_diagnosis import WEB_DIAGNOSTIC_RULES

# analogy, language, example, guiding question
BASICS: Dict[str, tuple] = {
    "html_forms": (
        "A form is like a paper form at a counter. Each blank needs a printed caption so people know what to write, and a field name so the clerk knows where to file it.",
        "html", '<label for="city">City</label>\n<input id="city" name="city" type="text">',
        "When someone clicks the caption, how does the browser know which field it belongs to, and how does the server know what the value is called?",
    ),
    "css_flexbox": (
        "A flex container is like a bookshelf. One property slides the books along the shelf, and a different one decides how they sit against its height.",
        "css", ".shelf {\n  display: flex;\n  justify-content: center; /* along the shelf */\n}",
        "Which direction is the main axis here, and which axis does each alignment property control?",
    ),
    "js_variables_functions": (
        "A function is like a coffee machine. You put ingredients in (parameters), and you only get a drink if the machine hands one back (return).",
        "javascript", "function double(n) {\n  return n * 2;\n}\nconst result = double(4); // 8",
        "What should this function hand back to its caller, and is there any input that needs separate treatment?",
    ),
    "dom_manipulation": (
        "The DOM is like a seating plan of the page. You first find the right seat, check someone is sitting there, and then pass them a note.",
        "javascript", "const title = document.querySelector('.title');\nif (title) title.textContent = 'Welcome';",
        "How will your code find the element, and what happens if it is not on the page?",
    ),
    "event_handling": (
        "An event listener is like a doorbell. You connect it once, and your code runs each time someone presses it.",
        "javascript", "menuButton.addEventListener('click', (event) => {\n  console.log('pressed', event.target);\n});",
        "What does the browser do by itself when this event happens, and do you want that to go ahead?",
    ),
    "form_validation": (
        "Validation is like a ticket check at a gate. The usher at the front helps people early, but the check inside still has to happen because someone can come in another way.",
        "javascript", "const age = Number(ageInput.value);\nageHelp.textContent = age >= 18 ? '' : 'You must be 18 or older.';",
        "What exactly makes this value acceptable, and how will the user find out when it is not?",
    ),
    "html_semantics": (
        "Semantic tags are like signs in a library. The shelves would still stand without them, but nobody could find their way, least of all someone using a screen reader.",
        "html", '<nav>...</nav>\n<main>\n  <h1>Timetable</h1>\n</main>',
        "If all the styling disappeared, would the tags alone still tell you what each part of the page is for?",
    ),
    "css_box_model_selectors": (
        "Each element is like a framed picture: the picture is the content, the mount is padding, the frame is the border, and the gap to the next picture is margin.",
        "css", ".card {\n  box-sizing: border-box;\n  padding: 16px;\n  margin: 8px;\n}",
        "Is the space you want to change inside the border or outside it?",
    ),
    "css_grid_responsive": (
        "Grid is like a chessboard. You draw the rows and columns first, then place pieces on the squares.",
        "css", ".gallery {\n  display: grid;\n  grid-template-columns: repeat(3, 1fr);\n  gap: 12px;\n}",
        "Do you need to control rows and columns together, or only one direction?",
    ),
    "js_control_flow_arrays": (
        "Array methods are like stations on a conveyor belt: `filter` removes items, `map` changes each one, and `reduce` packs them into a single box.",
        "javascript", "const passed = marks.filter((m) => m >= 40);",
        "Do you want fewer items, changed items, or one final value?",
    ),
    "responsive_design": (
        "A responsive layout is like water: it takes the shape of the container instead of asking for a bigger one.",
        "css", ".panel { width: 100%; }\n@media (min-width: 768px) {\n  .panel { width: 50%; }\n}",
        "What should this layout look like on the smallest screen, before any media query applies?",
    ),
    "browser_apis": (
        "Local storage is like a locker that only holds paper. Anything else has to be written down first and read back later.",
        "javascript", "localStorage.setItem('prefs', JSON.stringify({ dark: true }));\nconst prefs = JSON.parse(localStorage.getItem('prefs'));",
        "What type of value does storage give back, and is that the type your code expects?",
    ),
    "async_js_rest_apis": (
        "A fetch call is like ordering at a cafe. You get a token straight away (the promise), and the food arrives later, or you are told it is not available.",
        "javascript", "const res = await fetch('/api/books');\nif (!res.ok) throw new Error(`HTTP ${res.status}`);\nconst books = await res.json();",
        "At which line does the data actually exist, and what happens if the server answers with an error?",
    ),
    "backend_http_routing": (
        "Routes are like counters in an office. The address picks the counter, and the HTTP method says whether you came to read, submit, change or remove something.",
        "javascript", "app.get('/books/:id', (req, res) => {\n  res.json({ id: req.params.id });\n});",
        "Is this value identifying one thing (route), or filtering a list (query)?",
    ),
    "databases_sql": (
        "A query is like asking a librarian: which details you want, from which shelf, matching which condition, in what order.",
        "sql", "SELECT title FROM books WHERE year > 2020 ORDER BY title;",
        "Which columns do you need, which rows should be kept, and what decides their order?",
    ),
    "web_security_basics": (
        "User input is like a parcel from a stranger. You may accept it, but you do not open it in the middle of the control room.",
        "javascript", "comment.textContent = userText; // shown as text, never run",
        "Where does this value come from, and what would happen if someone typed code into it?",
    ),
    "testing_debugging": (
        "Debugging is like finding a leak. You check one joint at a time instead of replacing all the pipes.",
        "javascript", "console.assert(add(2, 3) === 5, 'add should sum two numbers');",
        "What is the smallest input that still shows the problem?",
    ),
    "pwa_fundamentals": (
        "A service worker is like a neighbour who keeps your spare keys. When the network is away, they can still let you in.",
        "javascript", "if ('serviceWorker' in navigator) {\n  navigator.serviceWorker.register('/sw.js');\n}",
        "Which parts of the app should still open when there is no network?",
    ),
}

# pitfall (L2), steps (L3), skeleton (L4), contrast for a possible misconception
CORE: Dict[str, Dict[str, Any]] = {
    "html_forms": {
        "pitfall": "Check the pairing: the label's `for` has to match the input's `id`. Then check that the input also has a `name`, because that is what gets sent.",
        "steps": ["Write the caption and connect it to its field.", "Give the field an id for the caption and a name for the server.", "Choose the input type that fits the data, and mark it as needed if it cannot be left empty.", "Finish with a button that submits."],
        "skeleton": '<form action="/register" method="post">\n  <label for="TODO">TODO: caption</label>\n  <input id="TODO" name="TODO" type="TODO">\n  <!-- TODO: submit button -->\n</form>',
        "contrast": "Compare an input that has only an `id` with one that has only a `name`. The first can be found by a label but sends nothing. The second is sent but has no label.",
    },
    "css_flexbox": {
        "pitfall": "Check which axis you are on. `justify-content` follows the main axis and `align-items` follows the cross axis, and neither does anything until the parent is a flex container.",
        "steps": ["Turn the parent into a flex container.", "Decide which way the main axis runs.", "Spread the items along the main axis.", "Line them up on the cross axis."],
        "skeleton": ".navbar {\n  display: flex;\n  justify-content: /* TODO: spread along the main axis */;\n  align-items: /* TODO: line up on the cross axis */;\n}",
        "contrast": "Compare a row with a column. In a row, `justify-content` moves items left and right. In a column, the same property moves them up and down, because the main axis has turned.",
    },
    "js_variables_functions": {
        "pitfall": "Check what the function gives back. A value that is calculated but never returned reaches the caller as `undefined`. Also compare with `===` so types are not converted silently.",
        "steps": ["Read the parameters and note the special case in the task.", "Handle the special case first and leave the function there.", "Work out the normal result in a constant.", "Hand the result back to the caller."],
        "skeleton": "function calculateTotal(price, quantity) {\n  // TODO: deal with the special quantity first, using ===\n  const total = 0; // TODO: work out the real value\n  // TODO: give the result back\n}",
        "contrast": "Compare a function that logs its result with one that returns it. Both look right in the console, but only the second gives the caller a value to use.",
    },
    "dom_manipulation": {
        "pitfall": "Check the selector and the result. `getElementById` takes a bare id while `querySelector` needs `#`, and both give `null` when nothing matches. For text from a user, use the property that does not parse HTML.",
        "steps": ["Find the element and keep it in a constant.", "Make sure it was found before using it.", "Put the message in as plain text, not as HTML."],
        "skeleton": "function updateBanner(message) {\n  const banner = null; // TODO: find the element by its id\n  // TODO: stop here if it was not found\n  // TODO: show the message as plain text\n}",
        "contrast": "Compare setting text with setting HTML using the value `<b>hi</b>`. One shows those characters exactly as typed. The other builds a bold element, so it would also build a script-like attack.",
    },
    "event_handling": {
        "pitfall": "Check two things: that you pass the function itself instead of calling it, and that the handler stops the browser's own action if the page should not reload.",
        "steps": ["Find the form and make sure it exists.", "Listen for the event that fires when the form is sent, not for a button click.", "In the handler, first stop what the browser would do by itself.", "Then run your own logic."],
        "skeleton": "const form = document.querySelector('#signup-form');\n// TODO: check that the form was found\nform.addEventListener('TODO', (event) => {\n  // TODO: stop the browser's own action first\n});",
        "contrast": "Compare passing `save` with passing `save()`. The first hands over the function to run later. The second runs it immediately and hands over whatever it returned.",
    },
    "form_validation": {
        "pitfall": "Check the empty case. Spaces count as characters until you trim them, and the learner needs to see a message as well as be stopped.",
        "steps": ["Clean the value so that spaces alone do not count.", "Decide whether it is acceptable and keep the answer as true or false.", "If it is not, show a message next to the field.", "Give the true or false answer back."],
        "skeleton": "function validateEmailInput(value, errorEl) {\n  const email = ''; // TODO: clean the value\n  const isValid = false; // TODO: write the check\n  // TODO: show a message in errorEl when it is not valid\n  return isValid;\n}",
        "contrast": "Compare checking in the browser with checking on the server. The first is quick feedback for honest users. Only the second protects the data, because a request can skip the page.",
    },
}

NEXT_STEP = {
    0: "Write your own attempt and submit it.",
    1: "Answer that question in one sentence, then change one thing in your code to match.",
    2: "Check that one spot in your code and run the checks again.",
    3: "Do the first step you have not done yet, then run the checks.",
    4: "Fill in the first TODO and run the checks before moving to the next one.",
    5: "Close this, rewrite it from memory, and submit your own version.",
}
STATE_STEP = {
    "KNOWLEDGE_GAP": "When that is clear, try a practice question on this concept.",
    "STRONG": "After that, try a harder variation of the task.",
}


def next_step(level: int, state: str = "") -> str:
    return " ".join(filter(None, (NEXT_STEP[max(0, min(level, 5))], STATE_STEP.get(state) if level else None)))


def basics(concept_id: str) -> tuple:
    return BASICS[concept_id]


def rule_for(concept_id: str, detected: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The detected rule most relevant to the concept."""
    return next((d for d in detected if d["concept_id"] == concept_id), detected[0] if detected else None)


def course_notes(concept_id: str) -> List[str]:
    """Facts the model must not contradict: our own notes, plus Team 2's rules for the concept."""
    core = CORE.get(concept_id)
    notes = [core["pitfall"], core["contrast"]] if core else []
    return notes + [f"{r.explanation} {r.suggested_action}" for r in WEB_DIAGNOSTIC_RULES if r.concept_id == concept_id]


def relevant_notes(concept_id: str, question: str) -> List[str]:
    """At most two notes that share the most words with the question, so a chat reply stays on the subject."""
    def words(text: str) -> set:
        return {w[:6] for w in re.findall(r"[a-z]{5,}", text.lower())}

    asked = words(question)
    scored = [(len(words(note) & asked), note) for note in course_notes(concept_id)]
    best = max((score for score, _ in scored), default=0)
    return [note for score, note in scored if score == best][: 2 if best else 1]


def note_for(concept_id: str, question: str) -> Optional[str]:
    """The course note that covers the code names in a question (`querySelector`, `align-items`), if there is one."""
    def names(text: str) -> set:
        return {n.lower() for n in re.findall(r"\b[a-z]+[A-Z]\w+|\b[a-z]+-[a-z][a-z-]*", text)}

    asked = names(question)
    best = max(course_notes(concept_id), key=lambda note: len(names(note) & asked), default="")
    return best if names(best) & asked else None


def common_slip(concept_id: str) -> str:
    return CORE[concept_id]["contrast"] if concept_id in CORE else _pitfall(concept_id)


def _pitfall(concept_id: str) -> str:
    if concept_id in CORE:
        return CORE[concept_id]["pitfall"]
    rule = next((r for r in WEB_DIAGNOSTIC_RULES if r.concept_id == concept_id), None)
    if rule:
        return f"A common slip to rule out here: {rule.title.rstrip('.')}. {rule.suggested_action}"
    return "Change one thing at a time and check the result after each change, so you know which one mattered."


def _steps(concept_id: str) -> List[str]:
    if concept_id in CORE:
        return CORE[concept_id]["steps"]
    concept = COURSE_TAXONOMY.get(concept_id)
    return [f"Check your use of {s.replace('_', ' ')}." for s in concept.sub_concepts[:4]] + ["Run the checks after each change."]


def fenced(language: str, code: str) -> str:
    return f"```{language}\n{code.strip()}\n```"


def hint(
    concept_id: str,
    level: int,
    learner: TutoringState,
    detected: Optional[List[Dict[str, Any]]] = None,
    starter: str = "",
    solution: str = "",
) -> str:
    """A complete hint for one level, shaped by the diagnosis state. Ends without the next step."""
    analogy, language, _, question = basics(concept_id)
    core = CORE.get(concept_id)
    parts = [learner.strategy.opening]

    if learner.state == "KNOWLEDGE_GAP" and level >= 2:
        parts.append(analogy)
        if learner.prerequisites:
            parts.append(f"If that feels shaky, revisit: {', '.join(learner.prerequisites)}.")
    if learner.state == "POSSIBLE_MISCONCEPTION" and level >= 2 and core:
        parts.append(core["contrast"])

    if level <= 1:
        parts.append(question)
    elif level == 2:
        rule = rule_for(concept_id, detected or [])
        parts.append(
            f"The checker flagged {rule['rule_code']} ({rule['name']}). {rule['suggested_remedy']}" if rule else _pitfall(concept_id)
        )
    elif level == 3:
        parts.append("A plan to follow:\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(_steps(concept_id), 1)))
    elif level == 4:
        skeleton = core["skeleton"] if core else starter
        parts.append(
            "Fill in the TODO parts:\n" + fenced(language, skeleton)
            if "TODO" in skeleton
            else "Outline your code with one comment per step, then fill them in:\n" + "\n".join(f"- {s}" for s in _steps(concept_id))
        )
    else:
        parts.append("Here is a full worked solution. Read it next to the steps it follows.")
        parts.append(fenced(language, solution or basics(concept_id)[2]))
        parts.append("Why it works:\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(_steps(concept_id), 1)))
    return "\n\n".join(parts)


def simplification(concept_id: str, name: str, learner: TutoringState) -> str:
    analogy, language, example, question = basics(concept_id)
    parts = [f"{name}\n{learner.strategy.opening}", analogy, "A short example:\n" + fenced(language, example)]
    if learner.state == "POSSIBLE_MISCONCEPTION" and concept_id in CORE:
        parts.append(CORE[concept_id]["contrast"])
    if learner.state == "KNOWLEDGE_GAP" and learner.prerequisites:
        parts.append(f"This builds on: {', '.join(learner.prerequisites)}.")
    parts.append(f"Check yourself: {question}")
    return "\n\n".join(parts)
