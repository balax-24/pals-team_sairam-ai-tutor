use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConceptSpec {
    pub concept_id: String,
    pub target_mastery: f64,
    pub decay_lambda: f64,
    pub p_init: f64,
    pub p_learn: f64,
    pub p_slip: f64,
    pub p_guess: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EdgeSpec {
    pub from_concept_id: String,
    pub to_concept_id: String,
    pub weight: f64,
    pub kind: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DagSpec {
    #[serde(default)]
    pub trace_id: String,
    pub course_id: String,
    pub concepts: Vec<ConceptSpec>,
    pub edges: Vec<EdgeSpec>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DagValidationOut {
    pub is_valid: bool,
    pub topological_order: Vec<String>,
    pub cycle_nodes: Vec<String>,
    pub orphan_nodes: Vec<String>,
    pub duration_us: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConceptStateIn {
    pub concept_id: String,
    pub mastery_prob: f64,
    pub confidence: f64,
    pub last_event_epoch_sec: i64,
    pub evidence_count: u32,
    #[serde(default)]
    pub has_active_misconception: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AttributionIn {
    pub concept_id: String,
    pub weight: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MasteryUpdateIn {
    #[serde(default)]
    pub trace_id: String,
    #[serde(default)]
    pub student_id_hash: String,
    pub dag: DagSpec,
    pub current_states: Vec<ConceptStateIn>,
    pub modality: String,
    pub normalized_score: f64,
    pub occurred_epoch_sec: i64,
    pub attributions: Vec<AttributionIn>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UpdatedConceptOut {
    pub concept_id: String,
    pub mastery_prob: f64,
    pub confidence: f64,
    pub tier: String,
    pub prereq_readiness: f64,
    pub prereq_blocked: bool,
    pub blocking_prereq_id: Option<String>,
    pub delta_mastery: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MasteryUpdateOut {
    pub updated_states: Vec<UpdatedConceptOut>,
    pub overall_progress_pct: f64,
    pub duration_us: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HistoricalEventIn {
    pub event_id: String,
    pub modality: String,
    pub normalized_score: f64,
    pub occurred_epoch_sec: i64,
    pub attributions: Vec<AttributionIn>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ReplayIn {
    #[serde(default)]
    pub trace_id: String,
    #[serde(default)]
    pub student_id_hash: String,
    pub dag: DagSpec,
    pub initial_priors: Vec<ConceptStateIn>,
    pub events: Vec<HistoricalEventIn>,
    pub until_epoch_sec: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RemediationIn {
    #[serde(default)]
    pub trace_id: String,
    pub dag: DagSpec,
    pub current_states: Vec<ConceptStateIn>,
    pub target_concept_id: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RemediationOut {
    pub ordered_concept_ids: Vec<String>,
    pub root_blocker_concept_id: Option<String>,
    pub target_prereq_readiness: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RetentionForecastIn {
    #[serde(default)]
    pub trace_id: String,
    pub dag: DagSpec,
    pub current_states: Vec<ConceptStateIn>,
    pub now_epoch_sec: i64,
    #[serde(default = "default_review_threshold")]
    pub review_threshold: f64,
}

fn default_review_threshold() -> f64 {
    0.70
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConceptRetentionForecast {
    pub concept_id: String,
    pub stored_mastery: f64,
    pub decayed_mastery_now: f64,
    pub projected_7d_mastery: f64,
    pub projected_14d_mastery: f64,
    pub days_since_evidence: f64,
    pub days_until_review_needed: Option<f64>,
    pub review_urgency: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RetentionForecastOut {
    pub forecasts: Vec<ConceptRetentionForecast>,
    pub urgent_review_queue: Vec<String>,
    pub duration_us: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SimulatePathIn {
    #[serde(default)]
    pub trace_id: String,
    pub dag: DagSpec,
    pub current_states: Vec<ConceptStateIn>,
    pub now_epoch_sec: i64,
    #[serde(default = "default_daily_minutes")]
    pub daily_time_minutes: u32,
    pub what_if_concept_id: Option<String>,
    #[serde(default = "default_what_if_score")]
    pub what_if_score: f64,
}

fn default_daily_minutes() -> u32 {
    30
}

fn default_what_if_score() -> f64 {
    0.90
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct StudyStepOut {
    pub rank: usize,
    pub concept_id: String,
    pub current_mastery: f64,
    pub target_mastery: f64,
    pub prereq_readiness: f64,
    pub downstream_unlocks: usize,
    pub estimated_minutes: u32,
    pub priority_score: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WhatIfUnlockOut {
    pub concept_id: String,
    pub simulated_score: f64,
    pub before_progress_pct: f64,
    pub after_progress_pct: f64,
    pub progress_gain_pct: f64,
    pub newly_unblocked_concepts: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SimulatePathOut {
    pub study_queue: Vec<StudyStepOut>,
    pub what_if: Option<WhatIfUnlockOut>,
    pub duration_us: u64,
}
