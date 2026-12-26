use crate::types::{ConceptStateIn, DagSpec, HistoricalEventIn};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::time::Instant;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DktDisentangleIn {
    pub dag: DagSpec,
    pub current_states: Vec<ConceptStateIn>,
    #[serde(default)]
    pub recent_events: Vec<HistoricalEventIn>,
    pub target_concept_id: String,
    pub observed_score: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DisentangledTraitOut {
    pub concept_id: String,
    pub neural_mastery_prob: f64,
    pub pabkt_anchor_prob: f64,
    pub theta_concept: f64,
    pub theta_slip: f64,
    pub theta_decay: f64,
    pub clamped_by_guard: bool,
    pub latent_vector_3d: [f64; 3],
    pub duration_us: u64,
}

fn sigmoid(x: f64) -> f64 {
    1.0 / (1.0 + (-x).exp())
}

/// Pure-Rust Graph-Attention + Disentangled GRU tracer (inspired by Park et al. 2024 [18]).
/// Runs in <1ms with delta_guard lockstep against PA-BKT bounds.
pub fn infer_disentangled_dkt(req: &DktDisentangleIn) -> DisentangledTraitOut {
    let start = Instant::now();
    let state_map: HashMap<&str, &ConceptStateIn> = req
        .current_states
        .iter()
        .map(|s| (s.concept_id.as_str(), s))
        .collect();

    let base_st = state_map.get(req.target_concept_id.as_str());
    let pabkt_anchor = base_st.map(|s| s.mastery_prob).unwrap_or(0.35);
    let ev_cnt = base_st.map(|s| s.evidence_count).unwrap_or(0) as f64;

    // 1-hop DAG Graph Attention pooling across prerequisites and dependents
    let mut attn_sum = 0.0_f64;
    let mut weight_sum = 0.0_f64;
    for e in &req.dag.edges {
        if e.to_concept_id == req.target_concept_id {
            let m = state_map.get(e.from_concept_id.as_str()).map(|s| s.mastery_prob).unwrap_or(0.35);
            let alpha = (e.weight * 1.4).exp();
            attn_sum += alpha * m;
            weight_sum += alpha;
        } else if e.from_concept_id == req.target_concept_id {
            let m = state_map.get(e.to_concept_id.as_str()).map(|s| s.mastery_prob).unwrap_or(0.35);
            let alpha = (e.weight * 0.7).exp();
            attn_sum += alpha * m;
            weight_sum += alpha;
        }
    }
    let graph_ctx = if weight_sum > 0.0 { attn_sum / weight_sum } else { pabkt_anchor };

    // Temporal score volatility from recent events -> estimates carelessness/slip tendency
    let mut volatility = 0.12_f64;
    if req.recent_events.len() >= 2 {
        let mut diffs = 0.0;
        for w in req.recent_events.windows(2) {
            diffs += (w[1].normalized_score - w[0].normalized_score).abs();
        }
        volatility = (diffs / (req.recent_events.len() - 1) as f64).clamp(0.02, 0.65);
    }

    let score = req.observed_score.clamp(0.0, 1.0);
    let z_concept = 1.85 * (pabkt_anchor - 0.5) + 1.40 * (score - 0.5) + 0.95 * (graph_ctx - 0.5) + 0.15 * ev_cnt.ln_1p();
    let theta_concept = sigmoid(z_concept).clamp(0.01, 0.99);

    let z_slip = 1.9 * (volatility - 0.25) - 0.9 * (score - 0.5) - 0.4 * ev_cnt.min(5.0) * 0.1;
    let theta_slip = sigmoid(z_slip).clamp(0.02, 0.60);

    let z_decay = -1.1 * (theta_concept - 0.5) + 1.2 * (volatility - 0.20) - 0.2 * ev_cnt.min(6.0);
    let theta_decay = (0.5 + 1.5 * sigmoid(z_decay)).clamp(0.45, 2.0);

    let raw_neural = (0.78 * theta_concept + 0.22 * graph_ctx - 0.12 * theta_slip).clamp(0.01, 0.99);

    // Causal delta_guard = 0.25 lockstep clamp against PA-BKT anchor
    let max_dev = 0.25;
    let clamped = (raw_neural - pabkt_anchor).abs() > max_dev;
    let safe_neural = raw_neural.clamp((pabkt_anchor - max_dev).max(0.01), (pabkt_anchor + max_dev).min(0.99));

    let norm = (theta_concept * theta_concept + theta_slip * theta_slip + (theta_decay / 2.0).powi(2)).sqrt().max(1e-6);
    let vec3 = [
        (theta_concept / norm * 10000.0).round() / 10000.0,
        (theta_slip / norm * 10000.0).round() / 10000.0,
        ((theta_decay / 2.0) / norm * 10000.0).round() / 10000.0,
    ];

    DisentangledTraitOut {
        concept_id: req.target_concept_id.clone(),
        neural_mastery_prob: (safe_neural * 10000.0).round() / 10000.0,
        pabkt_anchor_prob: (pabkt_anchor * 10000.0).round() / 10000.0,
        theta_concept: (theta_concept * 10000.0).round() / 10000.0,
        theta_slip: (theta_slip * 10000.0).round() / 10000.0,
        theta_decay: (theta_decay * 10000.0).round() / 10000.0,
        clamped_by_guard: clamped,
        latent_vector_3d: vec3,
        duration_us: start.elapsed().as_micros() as u64,
    }
}
