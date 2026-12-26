use crate::dag::validate_dag;
use crate::pabkt::{compute_mastery_update, compute_prereq_readiness, classify_tier};
use crate::types::{ConceptSpec, ConceptStateIn, MasteryUpdateIn, MasteryUpdateOut, ReplayIn, UpdatedConceptOut};
use std::collections::HashMap;
use std::time::Instant;

pub fn replay_student_history(req: &ReplayIn) -> MasteryUpdateOut {
    let start = Instant::now();
    let mut events = req.events.clone();
    events.sort_by_key(|e| e.occurred_epoch_sec);

    let mut current_states: Vec<ConceptStateIn> = if !req.initial_priors.is_empty() {
        req.initial_priors.clone()
    } else {
        req.dag
            .concepts
            .iter()
            .map(|c| ConceptStateIn {
                concept_id: c.concept_id.clone(),
                mastery_prob: c.p_init,
                confidence: 0.25,
                last_event_epoch_sec: 0,
                evidence_count: 0,
                has_active_misconception: false,
            })
            .collect()
    };

    let mut last_out: Option<MasteryUpdateOut> = None;

    for ev in events {
        if ev.occurred_epoch_sec > req.until_epoch_sec {
            break;
        }
        let upd_req = MasteryUpdateIn {
            trace_id: req.trace_id.clone(),
            student_id_hash: req.student_id_hash.clone(),
            dag: req.dag.clone(),
            current_states: current_states.clone(),
            modality: ev.modality,
            normalized_score: ev.normalized_score,
            occurred_epoch_sec: ev.occurred_epoch_sec,
            attributions: ev.attributions,
        };
        let out = compute_mastery_update(&upd_req);
        let state_by_id: HashMap<String, ConceptStateIn> = current_states
            .into_iter()
            .map(|s| (s.concept_id.clone(), s))
            .collect();
        current_states = out
            .updated_states
            .iter()
            .map(|u| {
                let prev = state_by_id.get(&u.concept_id);
                let ev_count = prev.map(|p| p.evidence_count).unwrap_or(0)
                    + if u.delta_mastery.abs() > 0.0 { 1 } else { 0 };
                ConceptStateIn {
                    concept_id: u.concept_id.clone(),
                    mastery_prob: u.mastery_prob,
                    confidence: u.confidence,
                    last_event_epoch_sec: ev.occurred_epoch_sec,
                    evidence_count: ev_count,
                    has_active_misconception: prev.map(|p| p.has_active_misconception).unwrap_or(false),
                }
            })
            .collect();
        last_out = Some(out);
    }

    if let Some(mut out) = last_out {
        out.duration_us = start.elapsed().as_micros() as u64;
        return out;
    }

    // No events before until_epoch_sec: return initial priors formatted
    let concepts_map: HashMap<&str, &ConceptSpec> = req
        .dag
        .concepts
        .iter()
        .map(|c| (c.concept_id.as_str(), c))
        .collect();
    let mastery_map: HashMap<String, f64> = current_states
        .iter()
        .map(|s| (s.concept_id.clone(), s.mastery_prob))
        .collect();
    let topo = validate_dag(&req.dag);
    let state_map: HashMap<String, ConceptStateIn> = current_states
        .into_iter()
        .map(|s| (s.concept_id.clone(), s))
        .collect();

    let mut updated_states = Vec::new();
    let mut sum = 0.0;
    for cid in topo.topological_order {
        if let Some(st) = state_map.get(&cid) {
            let (readiness, blocked, blocker) =
                compute_prereq_readiness(&cid, &concepts_map, &req.dag.edges, &mastery_map);
            let tier = classify_tier(st.mastery_prob, st.confidence, st.evidence_count, readiness, false);
            sum += st.mastery_prob;
            updated_states.push(UpdatedConceptOut {
                concept_id: cid,
                mastery_prob: st.mastery_prob,
                confidence: st.confidence,
                tier,
                prereq_readiness: readiness,
                prereq_blocked: blocked,
                blocking_prereq_id: blocker,
                delta_mastery: 0.0,
            });
        }
    }
    let pct = if updated_states.is_empty() {
        0.0
    } else {
        (sum / updated_states.len() as f64) * 100.0
    };
    MasteryUpdateOut {
        updated_states,
        overall_progress_pct: pct,
        duration_us: start.elapsed().as_micros() as u64,
    }
}
