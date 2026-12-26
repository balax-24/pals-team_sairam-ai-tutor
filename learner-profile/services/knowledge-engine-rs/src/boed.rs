use crate::types::{ConceptStateIn, DagSpec};
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};
use std::time::Instant;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BoedObservation {
    pub concept_id: String,
    pub is_correct: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BoedCandidate {
    pub question_id: String,
    pub concept_id: String,
    #[serde(default = "default_guess")]
    pub p_guess: f64,
    #[serde(default = "default_slip")]
    pub p_slip: f64,
}

fn default_guess() -> f64 {
    0.20
}
fn default_slip() -> f64 {
    0.10
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BoedIn {
    pub dag: DagSpec,
    pub current_states: Vec<ConceptStateIn>,
    pub observations: Vec<BoedObservation>,
    pub candidate_questions: Vec<BoedCandidate>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BoedRankedQuestion {
    pub question_id: String,
    pub concept_id: String,
    pub eig_bits: f64,
    pub p_correct: f64,
    pub current_belief: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BoedOut {
    pub current_entropy_bits: f64,
    pub recommended_next: Option<BoedRankedQuestion>,
    pub ranked_candidates: Vec<BoedRankedQuestion>,
    pub updated_beliefs: HashMap<String, f64>,
    pub early_stop_recommended: bool,
    pub duration_us: u64,
}

fn binary_entropy(p: f64) -> f64 {
    let p = p.clamp(1e-6, 1.0 - 1e-6);
    -(p * p.log2() + (1.0 - p) * (1.0 - p).log2())
}

fn propagate_beliefs(
    dag: &DagSpec,
    beliefs: &mut HashMap<String, f64>,
    obs_concept: &str,
    is_correct: bool,
    p_slip: f64,
    p_guess: f64,
) {
    let prior = beliefs.get(obs_concept).copied().unwrap_or(0.35);
    let l1 = if is_correct { 1.0 - p_slip } else { p_slip };
    let l0 = if is_correct { p_guess } else { 1.0 - p_guess };
    let post = (prior * l1) / (prior * l1 + (1.0 - prior) * l0).max(1e-12);
    let delta = post - prior;
    beliefs.insert(obs_concept.to_string(), post.clamp(0.02, 0.98));

    // Upward & downward DAG factor-graph loopy message pass
    for e in &dag.edges {
        if e.to_concept_id == obs_concept && is_correct {
            // Passing child suggests parent prerequisite likely mastered too
            if let Some(p_parent) = beliefs.get(&e.from_concept_id).copied() {
                let msg = (p_parent + delta.max(0.0) * e.weight * 0.55).clamp(0.02, 0.98);
                beliefs.insert(e.from_concept_id.clone(), msg);
            }
        } else if e.from_concept_id == obs_concept && !is_correct {
            // Failing prerequisite lowers posterior belief on downstream child
            if let Some(p_child) = beliefs.get(&e.to_concept_id).copied() {
                let msg = (p_child + delta.min(0.0) * e.weight * 0.50).clamp(0.02, 0.98);
                beliefs.insert(e.to_concept_id.clone(), msg);
            }
        }
    }
}

/// Evaluates Expected Information Gain (mutual information) over the concept DAG belief state.
pub fn select_next_adaptive_probe(req: &BoedIn) -> BoedOut {
    let start = Instant::now();
    let state_map: HashMap<&str, f64> = req
        .current_states
        .iter()
        .map(|s| (s.concept_id.as_str(), s.mastery_prob))
        .collect();

    let mut beliefs: HashMap<String, f64> = req
        .dag
        .concepts
        .iter()
        .map(|c| {
            let p = state_map.get(c.concept_id.as_str()).copied().unwrap_or(c.p_init);
            (c.concept_id.clone(), p.clamp(0.05, 0.95))
        })
        .collect();

    let mut observed_concepts = HashSet::new();
    for ob in &req.observations {
        observed_concepts.insert(ob.concept_id.clone());
        propagate_beliefs(&req.dag, &mut beliefs, &ob.concept_id, ob.is_correct, 0.10, 0.20);
    }

    let total_entropy: f64 = beliefs.values().map(|&p| binary_entropy(p)).sum();

    let mut ranked = Vec::new();
    for cand in &req.candidate_questions {
        if observed_concepts.contains(&cand.concept_id) {
            continue;
        }
        let b = beliefs.get(&cand.concept_id).copied().unwrap_or(0.35);
        let p_yes = (b * (1.0 - cand.p_slip) + (1.0 - b) * cand.p_guess).clamp(0.01, 0.99);

        let mut b_yes = beliefs.clone();
        propagate_beliefs(&req.dag, &mut b_yes, &cand.concept_id, true, cand.p_slip, cand.p_guess);
        let h_yes: f64 = b_yes.values().map(|&p| binary_entropy(p)).sum();

        let mut b_no = beliefs.clone();
        propagate_beliefs(&req.dag, &mut b_no, &cand.concept_id, false, cand.p_slip, cand.p_guess);
        let h_no: f64 = b_no.values().map(|&p| binary_entropy(p)).sum();

        let eig = (total_entropy - (p_yes * h_yes + (1.0 - p_yes) * h_no)).max(0.0);
        ranked.push(BoedRankedQuestion {
            question_id: cand.question_id.clone(),
            concept_id: cand.concept_id.clone(),
            eig_bits: (eig * 10000.0).round() / 10000.0,
            p_correct: (p_yes * 1000.0).round() / 1000.0,
            current_belief: (b * 1000.0).round() / 1000.0,
        });
    }

    ranked.sort_by(|a, b| {
        b.eig_bits
            .partial_cmp(&a.eig_bits)
            .unwrap_or(std::cmp::Ordering::Equal)
    });

    let recommended_next = ranked.first().cloned();
    let max_eig = recommended_next.as_ref().map(|r| r.eig_bits).unwrap_or(0.0);
    let early_stop = ranked.is_empty() || (req.observations.len() >= 4 && max_eig < 0.08);

    BoedOut {
        current_entropy_bits: (total_entropy * 1000.0).round() / 1000.0,
        recommended_next,
        ranked_candidates: ranked,
        updated_beliefs: beliefs,
        early_stop_recommended: early_stop,
        duration_us: start.elapsed().as_micros() as u64,
    }
}
