use crate::dag::validate_dag;
use crate::pabkt::compute_prereq_readiness;
use crate::replay::replay_student_history;
use crate::types::{
    ConceptSpec, ConceptStateIn, DagSpec, HistoricalEventIn, ReplayIn,
};
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};
use std::time::Instant;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CausalCounterfactualIn {
    #[serde(default)]
    pub trace_id: String,
    #[serde(default)]
    pub student_id_hash: String,
    pub dag: DagSpec,
    pub initial_priors: Vec<ConceptStateIn>,
    pub events: Vec<HistoricalEventIn>,
    pub do_concept_id: String,
    #[serde(default = "default_do_mastery")]
    pub do_mastery: f64,
    #[serde(default)]
    pub do_epoch_sec: Option<i64>,
}

fn default_do_mastery() -> f64 {
    0.88
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CausalConceptDelta {
    pub concept_id: String,
    pub factual_mastery: f64,
    pub counterfactual_mastery: f64,
    pub causal_ate: f64,
    pub factual_blocked: bool,
    pub counterfactual_blocked: bool,
    pub unblocked_by_intervention: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CausalCounterfactualOut {
    pub do_concept_id: String,
    pub do_mastery: f64,
    pub factual_progress_pct: f64,
    pub counterfactual_progress_pct: f64,
    pub average_treatment_effect_pct: f64,
    pub unblocked_concepts: Vec<String>,
    pub concept_deltas: Vec<CausalConceptDelta>,
    pub duration_us: u64,
}

/// Pearl 3-step Abduction -> Action(do(M_k = m)) -> Prediction counterfactual replay over course DAG.
pub fn compute_causal_counterfactual(req: &CausalCounterfactualIn) -> CausalCounterfactualOut {
    let start = Instant::now();
    let max_epoch = req
        .events
        .iter()
        .map(|e| e.occurred_epoch_sec)
        .max()
        .unwrap_or(0)
        + 1;

    // 1. Abduction: exact factual trajectory replay
    let factual = replay_student_history(&ReplayIn {
        trace_id: req.trace_id.clone(),
        student_id_hash: req.student_id_hash.clone(),
        dag: req.dag.clone(),
        initial_priors: req.initial_priors.clone(),
        events: req.events.clone(),
        until_epoch_sec: max_epoch,
    });

    // 2. Action: force do(M_k = do_mastery) at intervention time (synthetic capstone/intervention event + boosted prior)
    let do_val = req.do_mastery.clamp(0.05, 0.99);
    let do_time = req.do_epoch_sec.unwrap_or_else(|| {
        req.events
            .iter()
            .map(|e| e.occurred_epoch_sec)
            .min()
            .unwrap_or(0)
            .saturating_sub(60)
    });

    let mut cf_priors = req.initial_priors.clone();
    let mut found_prior = false;
    for st in &mut cf_priors {
        if st.concept_id == req.do_concept_id {
            st.mastery_prob = st.mastery_prob.max(do_val);
            st.confidence = st.confidence.max(0.85);
            found_prior = true;
        }
    }
    if !found_prior {
        cf_priors.push(ConceptStateIn {
            concept_id: req.do_concept_id.clone(),
            mastery_prob: do_val,
            confidence: 0.85,
            last_event_epoch_sec: do_time,
            evidence_count: 3,
            has_active_misconception: false,
        });
    }

    let mut cf_events = req.events.clone();
    cf_events.push(HistoricalEventIn {
        event_id: format!("do_intervention_{}", req.do_concept_id),
        modality: "project".to_string(),
        normalized_score: do_val,
        occurred_epoch_sec: do_time,
        attributions: vec![crate::types::AttributionIn {
            concept_id: req.do_concept_id.clone(),
            weight: 1.0,
        }],
    });

    // 3. Prediction: replay counterfactual timeline and propagate causal readiness downstream
    let cf_raw = replay_student_history(&ReplayIn {
        trace_id: req.trace_id.clone(),
        student_id_hash: req.student_id_hash.clone(),
        dag: req.dag.clone(),
        initial_priors: cf_priors,
        events: cf_events,
        until_epoch_sec: max_epoch,
    });

    let concepts_map: HashMap<&str, &ConceptSpec> = req
        .dag
        .concepts
        .iter()
        .map(|c| (c.concept_id.as_str(), c))
        .collect();
    let topo = validate_dag(&req.dag);
    let order: Vec<String> = if topo.is_valid && !topo.topological_order.is_empty() {
        topo.topological_order
    } else {
        req.dag.concepts.iter().map(|c| c.concept_id.clone()).collect()
    };

    let factual_map: HashMap<String, _> = factual
        .updated_states
        .iter()
        .map(|s| (s.concept_id.clone(), s.clone()))
        .collect();
    let mut cf_masteries: HashMap<String, f64> = cf_raw
        .updated_states
        .iter()
        .map(|s| (s.concept_id.clone(), s.mastery_prob))
        .collect();
    cf_masteries
        .entry(req.do_concept_id.clone())
        .and_modify(|v| *v = (*v).max(do_val))
        .or_insert(do_val);

    // Structural downstream SCM propagation: lifting root blocker boosts downstream readiness-gated transfer
    let mut children_edges: HashMap<&str, Vec<(&str, f64)>> = HashMap::new();
    for e in &req.dag.edges {
        children_edges
            .entry(e.from_concept_id.as_str())
            .or_default()
            .push((e.to_concept_id.as_str(), e.weight));
    }

    for cid in &order {
        let f_m = factual_map.get(cid).map(|s| s.mastery_prob).unwrap_or(0.25);
        let c_m = cf_masteries.get(cid).copied().unwrap_or(f_m);
        let lift = (c_m - f_m).max(0.0);
        if lift > 0.01 {
            if let Some(ch_list) = children_edges.get(cid.as_str()) {
                for &(child_id, w) in ch_list {
                    let cur = cf_masteries.get(child_id).copied().unwrap_or(0.25);
                    // Diminishing causal propagation across structural mechanism
                    let propagated = (cur + lift * w * 0.22 * (1.0 - cur)).clamp(0.01, 0.99);
                    cf_masteries.insert(child_id.to_string(), propagated);
                }
            }
        }
    }

    let mut deltas = Vec::with_capacity(order.len());
    let mut unblocked = HashSet::new();
    let mut cf_sum = 0.0_f64;

    for cid in &order {
        let f_st = factual_map.get(cid);
        let f_m = f_st.map(|s| s.mastery_prob).unwrap_or(0.25);
        let f_blk = f_st.map(|s| s.prereq_blocked).unwrap_or(false);
        let c_m = cf_masteries.get(cid).copied().unwrap_or(f_m);
        let (_, c_blk, _) =
            compute_prereq_readiness(cid, &concepts_map, &req.dag.edges, &cf_masteries);
        let unlocked = f_blk && !c_blk;
        if unlocked {
            unblocked.insert(cid.clone());
        }
        cf_sum += c_m;
        deltas.push(CausalConceptDelta {
            concept_id: cid.clone(),
            factual_mastery: (f_m * 10000.0).round() / 10000.0,
            counterfactual_mastery: (c_m * 10000.0).round() / 10000.0,
            causal_ate: ((c_m - f_m) * 10000.0).round() / 10000.0,
            factual_blocked: f_blk,
            counterfactual_blocked: c_blk,
            unblocked_by_intervention: unlocked,
        });
    }

    let cf_pct = if order.is_empty() {
        0.0
    } else {
        (cf_sum / order.len() as f64) * 100.0
    };
    let f_pct = factual.overall_progress_pct;

    CausalCounterfactualOut {
        do_concept_id: req.do_concept_id.clone(),
        do_mastery: do_val,
        factual_progress_pct: (f_pct * 100.0).round() / 100.0,
        counterfactual_progress_pct: (cf_pct * 100.0).round() / 100.0,
        average_treatment_effect_pct: ((cf_pct - f_pct) * 100.0).round() / 100.0,
        unblocked_concepts: unblocked.into_iter().collect(),
        concept_deltas: deltas,
        duration_us: start.elapsed().as_micros() as u64,
    }
}
