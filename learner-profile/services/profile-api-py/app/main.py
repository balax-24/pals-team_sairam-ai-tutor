import uuid
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from app.access import require_caller
from app.config import settings
from app.db import AsyncSessionLocal, init_db
from app.routers import approvals, courses, events, moonshot, plugins, students
from app.services.seed_loader import seed_all_if_empty


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    async with AsyncSessionLocal() as db:
        await seed_all_if_empty(db)
    yield


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="OpenAPI 3.1 Control Plane for Student Learning Profiles, Course Concept DAGs, PA-BKT Mastery & Temporal HITL Oversight.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.portal_origins.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def attach_trace_id(request: Request, call_next):
    trace_id = request.headers.get("X-Trace-ID") or f"tr_{uuid.uuid4().hex[:10]}"
    request.state.trace_id = trace_id
    response = await call_next(request)
    response.headers["X-Trace-ID"] = trace_id
    return response


app.include_router(students.router, dependencies=[Depends(require_caller)])
app.include_router(courses.router, dependencies=[Depends(require_caller)])
app.include_router(events.router, dependencies=[Depends(require_caller)])
app.include_router(approvals.router, dependencies=[Depends(require_caller)])
app.include_router(plugins.router, dependencies=[Depends(require_caller)])
app.include_router(moonshot.router, dependencies=[Depends(require_caller)])


@app.get("/health/live", tags=["Health"])
async def health_live():
    return {"status": "alive", "service": "profile-api-py"}


@app.get("/health/ready", tags=["Health"])
async def health_ready():
    return {"status": "ready", "service": "profile-api-py", "courses": ["CS301_WAD", "CS302_RNM"]}
