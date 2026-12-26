# PALS T2I: Team Sairam

Work by **Team Sairam** (Sri Sairam Engineering College) for the PALS T2I tutoring system. The repo has two parts:

| Part | What it does | Where |
|---|---|---|
| **Student learning profile and course knowledge base** (Team 1) | Course concepts and prerequisites, student onboarding, mastery for each concept, and an API that gives other teams a student's learning profile | [learner-profile/](learner-profile/README.md) |
| **AI tutor prototype** | Hints, error explanations, practice questions and chat that help students without giving away answers. Built on the **Tandem** platform by **Team Pseudocode** (Sri Venkateswara College of Engineering) | `backend/` and `frontend/`, described below |

**The two parts work together or on their own.** When [connected](#5-connect-the-learner-profile-optional), the tutor reads each student's profile and sends their results back to it.

**Integrating with us?** Start with [what the learner profile shares](learner-profile/README.md#for-partner-teams).

---

# AI tutor prototype

- **Showing it to someone?** Follow the 6-minute [demo script](DEMO.md).
- **Checking it against the requirements?** See the [status and open questions](backend/docs/team3_ai_tutor.md).

## What the tutor does

| Feature | What the student gets |
|---|---|
| **Hint ladder** | Help from a guiding question (level 1) up to a full worked solution (level 5). The server decides the highest level, based on the student's attempts. |
| **Error explanations** | A plain-language explanation that starts from the real failed check or error message. |
| **Chat** | Follow-up questions about a concept, or about the task they are working on. |
| **Concept explanations** | An everyday comparison and a short example, for all 18 course concepts. |
| **Practice questions** | Reviewed questions, chosen from what the student's report says to work on next. |
| **Instructor view** | A list of students who keep asking about the same concept and have not solved it. |

### Rules it always follows

- **Try first.** No hints before the first submission, unless the code has a syntax or validation error.
- **No early answers.** AI replies are checked before the student sees them. If one contains the full solution too early, a built-in hint is shown instead.
- **Fair marks.** The tutor never grades. An attempt made after help is recorded as assisted.
- **Works without AI.** If the AI model is off, built-in answers take over.

**The AI can still be wrong.** These checks enforce rules, not facts, and it is a small model running on your own computer. Its replies are labelled "may contain mistakes".

## Run it on your computer

You need **Python 3.10+**, **Node.js 22.13+** and, for AI replies, [Ollama](https://ollama.com). The commands are for Windows PowerShell. Start each step in the project folder.

### 1. Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Leave it running. The database is created and filled with the course on the first start. The API documentation is at http://localhost:8000/docs.

### 2. Website

In a second window:

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 and create an account. The instructor page is at http://localhost:5173/faculty.

### 3. AI model (optional)

```powershell
ollama pull llama3.2
```

That is the default model. To use another one, set its name in `backend/.env` and restart the backend:

```ini
OLLAMA_MODEL=deephat
```

We tested with `deephat`, a 7B model, on a laptop with a 6 GB graphics card. Replies took about 6 to 30 seconds. `llama3.2` has not been tested yet.

To check the connection, open http://localhost:8000/api/v1/tutoring/health and look for `"status": "online"`.

### 4. JavaScript and SQL marking (optional)

HTML and CSS exercises are marked without extra setup. JavaScript and SQL exercises need the code runner:

```powershell
cd backend\runner
npm install
npm start
```

Then set `WEB_RUNNER_URL=http://127.0.0.1:8100` in `backend/.env` and restart the backend. This is for local use only. See the [backend README](backend/README.md) before using it on a real server.

### 5. Connect the learner profile (optional)

1. Start the profile API on port 8010, as described in [learner-profile/](learner-profile/README.md#1-profile-api).
2. Add this to `backend/.env` and restart the backend:

   ```ini
   LEARNER_PROFILE_URL=http://127.0.0.1:8010
   ```

   If the profile API uses [access keys](learner-profile/README.md#access-keys), add its tutor key as `LEARNER_PROFILE_KEY`.

3. Sign up in the tutor with an ID that exists in the profile service, such as `STU-2026-006`, to see a filled-in profile on the Tutor page. For any other ID, a profile is created after the first result.

What it does:

- **Reads:** how the student likes explanations, their experience, and their weak areas. These shape how the tutor explains, and what it suggests practising first. They never change the help level.
- **Sends:** every marked result on the 13 concepts both courses share. Results wait and are sent later if the profile service is off.
- **Results given after help** are saved in the profile's history but do not change mastery there.

**Use made-up students only for now.** Access keys protect the profile API, but inside the tutor students are matched by ID alone. Anyone who signs up with an ID can see that student's preferences and weak areas and add results to that profile. The student's name and ID are sent to the profile service.

## Settings

These go in `backend/.env`. Never commit that file.

| Setting | Default | What it does |
|---|---|---|
| `OLLAMA_MODEL` | `llama3.2` | The AI model to use |
| `OLLAMA_TIMEOUT_SECONDS` | `60.0` | How long to wait before using a built-in answer |
| `TUTOR_AI_PRACTICE` | `False` | Lets the AI write practice questions. Keep it off until someone can review them |
| `LEARNER_PROFILE_URL` | empty | Address of the learner profile API. Empty means the tutor works on its own |
| `LEARNER_PROFILE_KEY` | empty | The tutor's access key for that API, if it uses keys |
| `WEB_RUNNER_URL` | empty | Address of the code runner |
| `FACULTY_API_KEY` | empty | Password for the instructor page. **Set this before anyone else can reach the server** |
| `AUTH_SECRET` | empty | Secret that keeps logins valid. If empty, everyone is signed out when the backend restarts |

## Tests

```powershell
cd backend
.\.venv\Scripts\python -m pytest tests ml_models/tests
```

```powershell
cd frontend
npm test
```

The tests do not need Ollama. The backend tests take about a minute.

## Where things are

```text
backend/
  app/ai_tutor/          The tutor (Team Sairam)
    learner_policy.py      Which help level is allowed, and what counts as assisted
    guardrails.py          Blocks early solutions, grading and invented errors
    templates.py           Built-in answers and course notes
    chat.py                Follow-up questions
    learner_profile.py     Link to the learner profile service
    orchestrator.py        Connects the parts and logs every reply
  app/intelligence/      Mastery estimate and help-level rules (Team Pseudocode)
  app/content/           Course, exercises and question bank
  ml_models/             Error rules and diagnosis (Team Pseudocode)
  runner/                Runs JavaScript and SQL exercises
  tests/                 Backend tests; the tutor's are in test_team3_ai_tutor.py
frontend/src/            The website (React)
learner-profile/         Student profiles and course knowledge base (Team Sairam, Team 1)
```

## Tutor API

All paths start with `/api/v1`. Every call except the health check needs the student's login token, and students can only use their own data.

| Method and path | Purpose |
|---|---|
| `POST /tutoring/hint` | A hint at or below the allowed level |
| `POST /tutoring/explain-error` | Explain an error or failed check |
| `POST /tutoring/simplify-concept` | Explain a concept |
| `POST /tutoring/practice-questions` | Get practice questions |
| `POST /attempts` | Submit an answer or code for marking |
| `POST /tutoring/chat` | Send a chat message |
| `GET /tutoring/chat` | Get the latest conversation |
| `GET /tutoring/observations` | Concepts the student keeps asking about |
| `GET /tutoring/learner-profile` | What the tutor knows from the student's learner profile |
| `GET /tutoring/health` | Is the tutor and its AI model working? |

## Credits

- **Team Sairam** (Balaharish S and Pavithra M), Sri Sairam Engineering College: the learner profile, and the AI tutor, chat and tutor screens.
- **Team Pseudocode**, Sri Venkateswara College of Engineering: the [Tandem platform](https://github.com/sharveshcm2940/Team-PseudoCode), including marking, mastery tracking, error diagnosis and the first version of the tutor.
