-- Migration: infra/postgres/migrations/001_init.sql
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "vector";

-- 1. Student Profiles (PII stays strictly inside this table)
CREATE TABLE IF NOT EXISTS students (
    student_id          VARCHAR(64) PRIMARY KEY,
    student_id_hash     CHAR(64) NOT NULL UNIQUE,
    full_name           VARCHAR(160) NOT NULL,
    email               VARCHAR(160) UNIQUE,
    program             VARCHAR(120) NOT NULL DEFAULT 'B.E. CSE',
    year_of_study       SMALLINT NOT NULL DEFAULT 3 CHECK (year_of_study BETWEEN 1 AND 6),
    semester            SMALLINT NOT NULL CHECK (semester BETWEEN 1 AND 12),
    learning_background JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Courses & Curriculum Versioning
CREATE TABLE IF NOT EXISTS courses (
    course_id           VARCHAR(64) PRIMARY KEY,
    title               VARCHAR(200) NOT NULL,
    description         TEXT,
    active_version      VARCHAR(32) NOT NULL DEFAULT '1.0.0',
    syllabus_uri        TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS student_enrollments (
    student_id          VARCHAR(64) NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    course_id           VARCHAR(64) NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
    enrolled_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    status              VARCHAR(24) NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','COMPLETED','DROPPED')),
    PRIMARY KEY (student_id, course_id)
);

-- 2b. Mentor-Approved 12-Question Student Onboarding Responses + Diagnostic Status
CREATE TABLE IF NOT EXISTS student_onboarding_responses (
    onboarding_id               VARCHAR(36) PRIMARY KEY,
    student_id                  VARCHAR(64) NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    course_id                   VARCHAR(64) NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
    prior_exposure              VARCHAR(32) NOT NULL CHECK (prior_exposure IN ('Never','Basic exposure','Completed a course','Practical experience')),
    self_rated_understanding    SMALLINT NOT NULL CHECK (self_rated_understanding BETWEEN 1 AND 5),
    challenging_concept_ids     JSONB NOT NULL DEFAULT '[]'::jsonb,
    primary_objective           VARCHAR(40) NOT NULL CHECK (primary_objective IN ('Understand concepts','Improve grades','Prepare for exams','Develop practical skills','Project work')),
    target_proficiency          VARCHAR(32) NOT NULL CHECK (target_proficiency IN ('Basic understanding','Application','Advanced problem-solving','Mastery')),
    derived_target_mastery      DOUBLE PRECISION NOT NULL CHECK (derived_target_mastery BETWEEN 0.60 AND 0.95),
    explanation_preference      VARCHAR(32) NOT NULL CHECK (explanation_preference IN ('Step-by-step','Real-world examples','Theory first','Practical demonstrations')),
    preferred_materials         JSONB NOT NULL DEFAULT '[]'::jsonb,
    tutor_assistance_preference VARCHAR(32) NOT NULL CHECK (tutor_assistance_preference IN ('Give hints','Explain step-by-step','Show similar examples','Provide complete solution')),
    daily_time_commitment       VARCHAR(32) NOT NULL CHECK (daily_time_commitment IN ('15 min','30 min','1 hour','More than 1 hour per day')),
    daily_minutes_budget        SMALLINT NOT NULL DEFAULT 30,
    diagnostic_completed        BOOLEAN NOT NULL DEFAULT FALSE,
    baseline_source             VARCHAR(24) NOT NULL DEFAULT 'SELF_REPORTED' CHECK (baseline_source IN ('SELF_REPORTED','DIAGNOSTIC_VERIFIED')),
    self_vs_diagnostic_delta    DOUBLE PRECISION,
    submitted_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    diagnostic_completed_at     TIMESTAMPTZ,
    UNIQUE (student_id, course_id)
);

-- 3. Topics / Modules
CREATE TABLE IF NOT EXISTS topics (
    topic_id            VARCHAR(64) PRIMARY KEY,
    course_id           VARCHAR(64) NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
    name                VARCHAR(160) NOT NULL,
    display_order       SMALLINT NOT NULL,
    UNIQUE (course_id, display_order)
);

-- 4. Atomic Concepts + Semantic Embeddings + PA-BKT Parameters
CREATE TABLE IF NOT EXISTS concepts (
    concept_id          VARCHAR(80) PRIMARY KEY,
    course_id           VARCHAR(64) NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
    topic_id            VARCHAR(64) NOT NULL REFERENCES topics(topic_id) ON DELETE CASCADE,
    dag_version         VARCHAR(32) NOT NULL DEFAULT '1.0.0',
    name                VARCHAR(180) NOT NULL,
    description         TEXT NOT NULL DEFAULT '',
    difficulty          SMALLINT NOT NULL CHECK (difficulty BETWEEN 1 AND 5),
    target_mastery      DOUBLE PRECISION NOT NULL DEFAULT 0.80 CHECK (target_mastery BETWEEN 0.50 AND 0.98),
    decay_lambda        DOUBLE PRECISION NOT NULL DEFAULT 0.018 CHECK (decay_lambda > 0.0 AND decay_lambda <= 0.25),
    p_init              DOUBLE PRECISION NOT NULL DEFAULT 0.25 CHECK (p_init BETWEEN 0.01 AND 0.95),
    p_learn             DOUBLE PRECISION NOT NULL DEFAULT 0.20 CHECK (p_learn BETWEEN 0.01 AND 0.90),
    p_slip              DOUBLE PRECISION NOT NULL DEFAULT 0.10 CHECK (p_slip BETWEEN 0.01 AND 0.45),
    p_guess             DOUBLE PRECISION NOT NULL DEFAULT 0.20 CHECK (p_guess BETWEEN 0.01 AND 0.45),
    learning_objectives JSONB NOT NULL DEFAULT '[]'::jsonb,
    embedding           VECTOR(768),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_concepts_course ON concepts(course_id);
CREATE INDEX IF NOT EXISTS idx_concepts_embedding_hnsw ON concepts USING hnsw (embedding vector_cosine_ops);

-- 5. Bloom's Taxonomy Learning Objectives & Expected Competencies
CREATE TABLE IF NOT EXISTS learning_objectives (
    objective_id        VARCHAR(64) PRIMARY KEY,
    concept_id          VARCHAR(80) NOT NULL REFERENCES concepts(concept_id) ON DELETE CASCADE,
    bloom_level         VARCHAR(24) NOT NULL CHECK (bloom_level IN ('Remember','Understand','Apply','Analyze','Evaluate','Create')),
    statement           TEXT NOT NULL,
    expected_competency TEXT NOT NULL
);

-- 6. Weighted Prerequisite Edges
CREATE TABLE IF NOT EXISTS concept_prerequisites (
    course_id           VARCHAR(64) NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
    from_concept_id     VARCHAR(80) NOT NULL REFERENCES concepts(concept_id) ON DELETE CASCADE,
    to_concept_id       VARCHAR(80) NOT NULL REFERENCES concepts(concept_id) ON DELETE CASCADE,
    weight              DOUBLE PRECISION NOT NULL DEFAULT 0.80 CHECK (weight > 0.0 AND weight <= 1.0),
    kind                VARCHAR(20) NOT NULL DEFAULT 'HARD_PREREQ' CHECK (kind IN ('HARD_PREREQ','SOFT_PREREQ','CO_REQ')),
    dag_version         VARCHAR(32) NOT NULL DEFAULT '1.0.0',
    PRIMARY KEY (course_id, from_concept_id, to_concept_id),
    CHECK (from_concept_id <> to_concept_id)
);

-- 7. Immutable Append-Only Learning Events Ledger
CREATE TABLE IF NOT EXISTS learning_events (
    event_id            VARCHAR(36) PRIMARY KEY,
    idempotency_key     VARCHAR(160) NOT NULL UNIQUE,
    student_id          VARCHAR(64) NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    course_id           VARCHAR(64) NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
    source_team         VARCHAR(32) NOT NULL CHECK (source_team IN ('TEAM_1_SAIRAM','TEAM_2_SVCE','TEAM_3_KCG','PORTAL_UI','SEED_LOADER')),
    event_type          VARCHAR(48) NOT NULL,
    modality            VARCHAR(24) NOT NULL CHECK (modality IN ('onboarding_diagnostic','quiz','assignment','project','lab','diagnostic','tutor_check')),
    normalized_score    DOUBLE PRECISION NOT NULL CHECK (normalized_score BETWEEN 0.0 AND 1.0),
    concept_attributions JSONB NOT NULL,
    evidence_payload    JSONB NOT NULL DEFAULT '{}'::jsonb,
    artifact_uri        TEXT,
    trace_id            VARCHAR(64),
    occurred_at         TIMESTAMPTZ NOT NULL,
    recorded_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_events_student_course_time ON learning_events(student_id, course_id, occurred_at ASC);
CREATE INDEX IF NOT EXISTS idx_events_payload_gin ON learning_events USING gin (evidence_payload);

-- 8. Current Materialized Concept Mastery State
CREATE TABLE IF NOT EXISTS concept_mastery_state (
    student_id          VARCHAR(64) NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    course_id           VARCHAR(64) NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
    concept_id          VARCHAR(80) NOT NULL REFERENCES concepts(concept_id) ON DELETE CASCADE,
    mastery_prob        DOUBLE PRECISION NOT NULL CHECK (mastery_prob BETWEEN 0.01 AND 0.99),
    confidence          DOUBLE PRECISION NOT NULL CHECK (confidence BETWEEN 0.0 AND 1.0),
    tier                VARCHAR(28) NOT NULL CHECK (tier IN ('Mastered','Proficient','Developing','Needs Remediation','Prereq-Locked')),
    prereq_readiness    DOUBLE PRECISION NOT NULL DEFAULT 1.0 CHECK (prereq_readiness BETWEEN 0.0 AND 1.0),
    prereq_blocked      BOOLEAN NOT NULL DEFAULT FALSE,
    blocking_prereq_id  VARCHAR(80) REFERENCES concepts(concept_id),
    evidence_count      INTEGER NOT NULL DEFAULT 0,
    tracer_plugin_id    VARCHAR(48) NOT NULL DEFAULT 'pa-bkt-rust-v1',
    last_event_id       VARCHAR(36) REFERENCES learning_events(event_id),
    last_event_at       TIMESTAMPTZ,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (student_id, course_id, concept_id)
);

-- 9. Longitudinal Mastery Snapshots
CREATE TABLE IF NOT EXISTS mastery_snapshots (
    snapshot_id         BIGSERIAL PRIMARY KEY,
    student_id          VARCHAR(64) NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    course_id           VARCHAR(64) NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
    trigger_event_id    VARCHAR(36) REFERENCES learning_events(event_id),
    overall_progress_pct DOUBLE PRECISION NOT NULL,
    concept_scores_json JSONB NOT NULL,
    captured_at         TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_snapshots_student_time ON mastery_snapshots(student_id, course_id, captured_at ASC);

-- 10. Misconception Records
CREATE TABLE IF NOT EXISTS misconception_records (
    misconception_id    VARCHAR(36) PRIMARY KEY,
    student_id          VARCHAR(64) NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    course_id           VARCHAR(64) NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
    concept_id          VARCHAR(80) NOT NULL REFERENCES concepts(concept_id) ON DELETE CASCADE,
    misconception_code  VARCHAR(96) NOT NULL,
    summary             TEXT NOT NULL,
    severity            VARCHAR(16) NOT NULL CHECK (severity IN ('LOW','MEDIUM','HIGH','CRITICAL')),
    occurrences         INTEGER NOT NULL DEFAULT 1,
    is_recurring        BOOLEAN NOT NULL DEFAULT FALSE,
    detected_by         VARCHAR(32) NOT NULL DEFAULT 'TEAM_2_SVCE',
    evidence_event_id   VARCHAR(36) REFERENCES learning_events(event_id),
    status              VARCHAR(16) NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','RESOLVED')),
    first_seen_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at         TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_misconceptions_active ON misconception_records(student_id, course_id, status);

-- 11. Temporal HITL AI Agent Approval Audit Ledger
CREATE TABLE IF NOT EXISTS ai_agent_approvals (
    approval_id         VARCHAR(36) PRIMARY KEY,
    temporal_workflow_id VARCHAR(128) NOT NULL UNIQUE,
    agent_name          VARCHAR(64) NOT NULL,
    course_id           VARCHAR(64) REFERENCES courses(course_id),
    trace_id            VARCHAR(64) NOT NULL,
    confidence_score    DOUBLE PRECISION,
    proposal_json       JSONB NOT NULL,
    tool_calls_json     JSONB NOT NULL DEFAULT '[]'::jsonb,
    status              VARCHAR(24) NOT NULL DEFAULT 'PENDING_APPROVAL' CHECK (status IN ('PENDING_APPROVAL','APPROVED','EDITED_APPROVED','REJECTED','EXPIRED')),
    reviewer_id         VARCHAR(64),
    reviewer_notes      TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decided_at          TIMESTAMPTZ
);

-- 12. Plug-and-Play Plugin Registry & Kill-Switch State
CREATE TABLE IF NOT EXISTS plugin_registry (
    plugin_slot         VARCHAR(64) PRIMARY KEY,
    active_plugin_id    VARCHAR(64) NOT NULL,
    fallback_plugin_id  VARCHAR(64) NOT NULL,
    circuit_state       VARCHAR(16) NOT NULL DEFAULT 'CLOSED' CHECK (circuit_state IN ('CLOSED','OPEN','HALF_OPEN')),
    kill_switch_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
