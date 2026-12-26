# AI tutor module (Team 3): status against the Team 2 guide v1.0

Built on Team 2's `CM` branch (commit `268d59eb`). Tests: `backend/tests/test_team3_ai_tutor.py`.

## Acceptance checklist

| Item | Status |
|---|---|
| Hint, explain error, simplify concept and practice work for the six core concepts | Done. Explanations and practice also answer for the other 12 |
| L1 to L4 replies never contain a full solution | Done and tested, for model replies and built-in text |
| Every tutor reply is in the intervention log (GB-01) | Done. If the log cannot be written, the help is withheld |
| Assisted attempts are flagged | Done, including quiz answers, which were always saved as unassisted before |
| Assisted attempts do not lift a concept to STRONG | **Partly.** See question 1 |
| With the model off, every endpoint answers with `is_fallback: true` | Done |
| Explanations cite the real error or rule code | Done. A reply naming an undetected rule is rejected |
| No endpoint returns another student's data | Done (401 and 403 tested) |
| Existing tests still pass | Done: 207 existing and 141 new (18 for the learner profile link) |

Checked by hand with one real local model, `deephat` (7B): replies took about 7 to 30 seconds. The mistakes it made are now test cases. `llama3.2` has not been tried. To choose a model, set `OLLAMA_MODEL` in `backend/.env`.

**Facts can still be wrong.** The guardrails check rules, not facts. In chat, `deephat` first claimed that `getElementById` needs a `#`. Every prompt now carries the correct course notes for the concept. That fixed most answers, but the model still sometimes contradicts itself, so in concept chats the app also shows the matching course note word for word under the AI reply. Replies are labelled "may contain mistakes". A larger model would be the real fix.

## How it behaves

- **Level.** The learner may ask for any level, but receives at most what Team 2's selector (`app/intelligence/intervention.py`) allows. Before the first submission that is L0, and nothing is shown or logged.
- **Assisted.** Help on a task counts until that task is solved. Help on a concept counts until the learner next gets something on that concept right.
- **Chat.** `POST /tutoring/chat` answers follow-up questions about a concept or a coding task, and `GET /tutoring/chat` returns the latest conversation. Task chats follow the task's help level. Replies are checked together with earlier help, so a solution cannot be collected in pieces, and general chat cannot solve a task the learner has not finished. Each turn is stored in the shared `interaction_events` table, and each reply that gives help also goes in the intervention log.
- **Practice.** Each question is a stored activity answered through `POST /attempts`. The answer key is never sent to the browser. Only Team 2's reviewed question bank is used. Setting `TUTOR_AI_PRACTICE=True` lets the model write questions, which stay hidden from the course catalogue.
- **Observations (GB-05, proposal).** `GET /tutoring/observations` and `GET /faculty/tutor-observations` list concepts a learner has asked about three or more times in 14 days without solving one since.

- **Learner profile (Team 1).** Optional, set by `LEARNER_PROFILE_URL`. Preferences and weak areas from the profile shape the wording and the first practice set. The help level still comes only from Team 2's selector. After an attempt is saved, it is sent to the profile service in the background as `TEAM_2_SVCE`, because Tandem marked it. If Team 2 later sends results there directly, one of the two must be switched off so they are not counted twice.

## Changes to files Team 2 owns

- `execution_routes.py`, `assessment_routes.py`: both now use one shared function to decide whether an attempt was assisted, and pass saved attempts to the learner profile link.
- `problem_routes.py`, `course_routes.py`: hide model-written practice questions.
- `faculty_routes.py`: one new read-only endpoint.
- `core/config.py`: `backend/.env` is now read wherever the server is started from.
- `/tutoring/scaffold`: now follows the same level rules as `/tutoring/hint`.

## Questions for Team 2

1. **STRONG rule.** `_concept_state` in `report_service.py` checks mastery and independent wins separately. A learner with two older independent wins and mastery of 0.21 reached STRONG after two assisted wins. Should assisted wins stop raising mastery past 0.85? We did not change this.
2. **Level after the first failed attempt.** Section 8 and `intervention.py` say L0, but `/execution/submit` recommends tier 1. We allow L1. Is that right?
3. **States.** The report returns `NEEDS_ATTENTION`, which is not in section 8. We treat it, and any mastery below 0.50, as `KNOWLEDGE_GAP`. Is that right?
4. **Practice sets** are logged at L0, because a question alone gives no help, so their answers count as independent. Is that right?
5. **Model-written questions** are switched off, so FR-04 is met from the reviewed bank only. In our trial all four gave their answer away, and one had two correct options, which code cannot spot. Who will review new questions, so this can be switched on? There are also 24 draft questions in `backend/app/content/practice_drafts.py`, two for each of the 12 concepts that have none. Learners see one only after a reviewer puts their name in its `reviewed_by` field.
