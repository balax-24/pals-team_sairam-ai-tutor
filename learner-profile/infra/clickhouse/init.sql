CREATE TABLE IF NOT EXISTS otel_logs (
    timestamp           DateTime64(3, 'UTC'),
    level               LowCardinality(String),
    service             LowCardinality(String),
    trace_id            String,
    student_id_hash     String,
    course_id           LowCardinality(String),
    plugin_id           LowCardinality(String),
    event_name          LowCardinality(String),
    duration_us         UInt64,
    snapshot_uri        String,
    detail              String
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(timestamp)
ORDER BY (trace_id, timestamp);

CREATE TABLE IF NOT EXISTS cohort_mastery_olap (
    captured_at         DateTime('UTC'),
    course_id           LowCardinality(String),
    concept_id          LowCardinality(String),
    student_id_hash     String,
    mastery_prob        Float64,
    tier                LowCardinality(String),
    prereq_blocked      UInt8
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(captured_at)
ORDER BY (course_id, concept_id, captured_at);
