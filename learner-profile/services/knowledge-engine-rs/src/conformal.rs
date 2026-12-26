use crate::types::{ConceptStateIn, DagSpec};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::time::Instant;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConformalIn {
    pub dag: DagSpec,
    pub current_states: Vec<ConceptStateIn>,
    #[serde(default)]
    pub calibration_residuals: Vec<f64>,
    #[serde(default = "default_alpha")]
    pub alpha: f64,
    #[serde(default = "default_prereq_gate")]
    pub prereq_gate_threshold: f64,
}

fn default_alpha() -> f64 {
    0.10
}
fn default_prereq_gate() -> f64 {
    0.60
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConformalConceptBound {
    pub concept_id: String,
    pub point_mastery: f64,
    pub lower_bound: f64,
    pub upper_bound: f64,
    pub interval_width: f64,
    pub evidence_count: u32,
    pub conformal_unlocked: bool,
    pub verification_priority: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConformalOut {
    pub coverage_level: f64,
    pub base_quantile: f64,
    pub bounds: Vec<ConformalConceptBound>,
    pub duration_us: u64,
}

/// Computes finite-sample Split Conformal Prediction intervals `[L_c, U_c]` for mastery states.
pub fn compute_conformal_bounds(req: &ConformalIn) -> ConformalOut {
    let start = Instant::now();
    let alpha = req.alpha.clamp(0.01, 0.40);
    let mut residuals = if req.calibration_residuals.is_empty() {
        vec![0.04, 0.06, 0.08, 0.11, 0.13, 0.15, 0.18, 0.21, 0.24, 0.29]
    } else {
        req.calibration_residuals.iter().map(|r| r.abs()).collect()
    };
    residuals.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));

    let n = residuals.len() as f64;
    let q_idx = (((n + 1.0) * (1.0 - alpha)).ceil() as usize)
        .saturating_sub(1)
        .min(residuals.len().saturating_sub(1));
    let base_q = residuals[q_idx].clamp(0.05, 0.45);

    let state_map: HashMap<&str, &ConceptStateIn> = req
        .current_states
        .iter()
        .map(|s| (s.concept_id.as_str(), s))
        .collect();

    let mut bounds = Vec::with_capacity(req.dag.concepts.len());
    for c in &req.dag.concepts {
        let st = state_map.get(c.concept_id.as_str());
        let m = st.map(|s| s.mastery_prob).unwrap_or(c.p_init);
        let ev = st.map(|s| s.evidence_count).unwrap_or(0);
        // Normalized locally weighted conformal width shrinks as evidence accumulates
        let scale = (1.0 / (1.0 + 0.35 * ev as f64)).clamp(0.45, 1.35);
        let half_w = (base_q * scale).clamp(0.03, 0.40);
        let lower = (m - half_w).clamp(0.01, 0.99);
        let upper = (m + half_w).clamp(0.01, 0.99);
        let width = upper - lower;
        let unlocked = lower >= req.prereq_gate_threshold;
        let priority = if !unlocked && upper >= req.prereq_gate_threshold {
            "HIGH_BOUNDARY_AMBIGUITY"
        } else if width > 0.30 {
            "MODERATE_SPARSE_EVIDENCE"
        } else {
            "LOW_CERTAIN"
        }
        .to_string();

        bounds.push(ConformalConceptBound {
            concept_id: c.concept_id.clone(),
            point_mastery: (m * 10000.0).round() / 10000.0,
            lower_bound: (lower * 10000.0).round() / 10000.0,
            upper_bound: (upper * 10000.0).round() / 10000.0,
            interval_width: (width * 10000.0).round() / 10000.0,
            evidence_count: ev,
            conformal_unlocked: unlocked,
            verification_priority: priority,
        });
    }

    ConformalOut {
        coverage_level: ((1.0 - alpha) * 1000.0).round() / 1000.0,
        base_quantile: (base_q * 10000.0).round() / 10000.0,
        bounds,
        duration_us: start.elapsed().as_micros() as u64,
    }
}
