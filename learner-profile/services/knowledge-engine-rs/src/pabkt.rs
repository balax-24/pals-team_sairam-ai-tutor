use crate::dag::validate_dag;
use crate::decay::{apply_decay, CLAMP_MAX, CLAMP_MIN};
use crate::types::{
    AttributionIn, ConceptRetentionForecast, ConceptSpec, ConceptStateIn, EdgeSpec,
    MasteryUpdateIn, MasteryUpdateOut, RemediationIn, RemediationOut, RetentionForecastIn,
    RetentionForecastOut, SimulatePathIn, SimulatePathOut, StudyStepOut, UpdatedConceptOut,
    WhatIfUnlockOut,
};
use std::collections::{HashMap, HashSet, VecDeque};
use std::time::Instant;

pub const PREREQ_BLOCK_THRESHOLD: f64 = 0.60;

/// How strongly a result that lowers mastery counts, compared with one that raises it. One failed try is weak
/// evidence, because trying again is a normal part of learning to code. Repeated failures still add up.
/// Keep in step with FAILURE_WEIGHT in profile-api-py/app/services/rust_client.py.
pub const FAILURE_WEIGHT: f64 = 0.30;

pub fn modality_weight(modality: &str) -> f64 {
    match modality {
        "onboarding_diagnostic" => 1.25,
        "quiz" => 1.0,
        "lab" => 1.1,
        "assignment" => 1.3,
        "project" => 1.6,
        "diagnostic" => 1.2,
        "tutor_check" => 0.8,
        _ => 1.0,
    }
}

pub fn classify_tier(
    mastery: f64,
    confidence: f64,
    evidence_count: u32,
    prereq_readiness: f64,
    has_active_misconception: bool,
) -> String {
    if prereq_readiness < PREREQ_BLOCK_THRESHOLD && evidence_count == 0 {
        return "Prereq-Locked".to_string();
    }
    if mastery < 0.45 || has_active_misconception {
        return "Needs Remediation".to_string();
    }
    if mastery < 0.70 {
        return "Developing".to_string();
    }
    if mastery < 0.85 {
        return "Proficient".to_string();
    }
    if confidence >= 0.70 {
        "Mastered".to_string()
    } else {
        "Proficient".to_string()
    }
}

pub fn compute_prereq_readiness(
    concept_id: &str,
    concepts_map: &HashMap<&str, &ConceptSpec>,
    edges: &[EdgeSpec],
    mastery_map: &HashMap<String, f64>,
) -> (f64, bool, Option<String>) {
    let mut readiness = 1.0_f64;
    let mut has_parent = false;
    let mut weakest_ratio = 2.0_f64;
    let mut weakest_id: Option<String> = None;

    for e in edges {
        if e.to_concept_id == concept_id && (e.kind == "HARD_PREREQ" || e.kind == "SOFT_PREREQ") {
            has_parent = true;
            let parent_mastery = mastery_map.get(&e.from_concept_id).copied().unwrap_or(0.25);
            let parent_tau = concepts_map
                .get(e.from_concept_id.as_str())
                .map(|c| c.target_mastery)
                .unwrap_or(0.80);
            let ratio = (parent_mastery / parent_tau.max(0.01)).min(1.0);
            readiness *= ratio.powf(e.weight);
            if ratio < weakest_ratio {
                weakest_ratio = ratio;
                weakest_id = Some(e.from_concept_id.clone());
            }
        }
    }

    if !has_parent {
        return (1.0, false, None);
    }

    let is_blocked = readiness < PREREQ_BLOCK_THRESHOLD;
    (
        readiness.clamp(0.0, 1.0),
        is_blocked,
        if is_blocked { weakest_id } else { None },
    )
}

pub fn compute_mastery_update(req: &MasteryUpdateIn) -> MasteryUpdateOut {
    let start = Instant::now();
    let concepts_map: HashMap<&str, &ConceptSpec> = req
        .dag
        .concepts
        .iter()
        .map(|c| (c.concept_id.as_str(), c))
        .collect();

    let mut state_map: HashMap<String, ConceptStateIn> = req
        .current_states
        .iter()
        .cloned()
        .map(|s| (s.concept_id.clone(), s))
        .collect();

    for c in &req.dag.concepts {
        state_map.entry(c.concept_id.clone()).or_insert_with(|| ConceptStateIn {
            concept_id: c.concept_id.clone(),
            mastery_prob: c.p_init,
            confidence: 0.25,
            last_event_epoch_sec: req.occurred_epoch_sec,
            evidence_count: 0,
            has_active_misconception: false,
        });
    }

    let prev_mastery: HashMap<String, f64> = state_map
        .iter()
        .map(|(k, v)| (k.clone(), v.mastery_prob))
        .collect();

    let attr_map: HashMap<&str, f64> = req
        .attributions
        .iter()
        .map(|a| (a.concept_id.as_str(), a.weight))
        .collect();

    let topo = validate_dag(&req.dag);
    let ordered_ids: Vec<String> = if topo.is_valid && !topo.topological_order.is_empty() {
        topo.topological_order
    } else {
        req.dag.concepts.iter().map(|c| c.concept_id.clone()).collect()
    };

    let score_o = req.normalized_score.clamp(0.0, 1.0);
    let base_wm = modality_weight(&req.modality);

    // First pass: update attributed concepts
    let mut current_masteries = prev_mastery.clone();
    for cid in &ordered_ids {
        if let Some(&attr_weight) = attr_map.get(cid.as_str()) {
            if let Some(concept) = concepts_map.get(cid.as_str()) {
                let st = state_map.get(cid).cloned().unwrap();
                let (readiness, _, _) =
                    compute_prereq_readiness(cid, &concepts_map, &req.dag.edges, &current_masteries);

                let delta_days = if st.last_event_epoch_sec > 0 {
                    ((req.occurred_epoch_sec - st.last_event_epoch_sec) as f64 / 86400.0).max(0.0)
                } else {
                    0.0
                };
                let m_tilde = apply_decay(st.mastery_prob, concept.decay_lambda, delta_days);

                let l_master = score_o * (1.0 - concept.p_slip) + (1.0 - score_o) * concept.p_slip;
                let l_unmaster = score_o * concept.p_guess + (1.0 - score_o) * (1.0 - concept.p_guess);
                let denom = (m_tilde * l_master + (1.0 - m_tilde) * l_unmaster).max(1e-12);
                let p_post = (m_tilde * l_master) / denom;

                let w_m = base_wm * attr_weight.clamp(0.05, 1.0);
                let eta = (w_m * (0.40 + 0.60 * readiness)).clamp(0.15, 1.50);
                let p_t_eff = (concept.p_learn * eta).clamp(0.01, 0.85);

                let blend = if p_post < m_tilde {
                    (FAILURE_WEIGHT * w_m.max(0.25)).min(1.0)
                } else {
                    w_m.clamp(0.25, 1.0)
                };
                let m_blended = m_tilde + blend * (p_post - m_tilde);
                let m_next = (m_blended + (1.0 - m_blended) * p_t_eff * score_o).clamp(CLAMP_MIN, CLAMP_MAX);

                let new_count = st.evidence_count + 1;
                let new_conf = (1.0 - (-0.45 * (new_count as f64)).exp()).clamp(0.25, 0.99);

                let updated_st = ConceptStateIn {
                    concept_id: cid.clone(),
                    mastery_prob: m_next,
                    confidence: new_conf,
                    last_event_epoch_sec: req.occurred_epoch_sec,
                    evidence_count: new_count,
                    has_active_misconception: st.has_active_misconception,
                };
                state_map.insert(cid.clone(), updated_st);
                current_masteries.insert(cid.clone(), m_next);
            }
        }
    }

    // Second pass: recompute readiness & tiers across all concepts in topological order
    let mut updated_states = Vec::with_capacity(ordered_ids.len());
    let mut sum_mastery = 0.0_f64;

    for cid in &ordered_ids {
        let st = state_map.get(cid).unwrap();
        let (readiness, blocked, blocker) =
            compute_prereq_readiness(cid, &concepts_map, &req.dag.edges, &current_masteries);
        let tier = classify_tier(
            st.mastery_prob,
            st.confidence,
            st.evidence_count,
            readiness,
            st.has_active_misconception,
        );
        let old_m = prev_mastery.get(cid).copied().unwrap_or(st.mastery_prob);
        sum_mastery += st.mastery_prob;
        updated_states.push(UpdatedConceptOut {
            concept_id: cid.clone(),
            mastery_prob: st.mastery_prob,
            confidence: st.confidence,
            tier,
            prereq_readiness: readiness,
            prereq_blocked: blocked,
            blocking_prereq_id: blocker,
            delta_mastery: st.mastery_prob - old_m,
        });
    }

    let overall_progress_pct = if updated_states.is_empty() {
        0.0
    } else {
        (sum_mastery / updated_states.len() as f64) * 100.0
    };

    MasteryUpdateOut {
        updated_states,
        overall_progress_pct,
        duration_us: start.elapsed().as_micros() as u64,
    }
}

pub fn get_remediation_path(req: &RemediationIn) -> RemediationOut {
    let concepts_map: HashMap<&str, &ConceptSpec> = req
        .dag
        .concepts
        .iter()
        .map(|c| (c.concept_id.as_str(), c))
        .collect();
    let mastery_map: HashMap<String, f64> = req
        .current_states
        .iter()
        .map(|s| (s.concept_id.clone(), s.mastery_prob))
        .collect();

    // BFS upstream from target_concept_id to gather prerequisite ancestors
    let mut ancestors: HashSet<String> = HashSet::new();
    let mut q: VecDeque<String> = VecDeque::new();
    q.push_back(req.target_concept_id.clone());
    ancestors.insert(req.target_concept_id.clone());

    while let Some(curr) = q.pop_front() {
        for e in &req.dag.edges {
            if e.to_concept_id == curr && !ancestors.contains(&e.from_concept_id) {
                ancestors.insert(e.from_concept_id.clone());
                q.push_back(e.from_concept_id.clone());
            }
        }
    }

    let topo = validate_dag(&req.dag);
    let mut ordered: Vec<String> = Vec::new();
    let mut root_blocker: Option<String> = None;

    for cid in topo.topological_order {
        if ancestors.contains(&cid) {
            let tau = concepts_map.get(cid.as_str()).map(|c| c.target_mastery).unwrap_or(0.80);
            let m = mastery_map.get(&cid).copied().unwrap_or(0.25);
            if m < tau || cid == req.target_concept_id {
                if root_blocker.is_none() && cid != req.target_concept_id && m < tau {
                    root_blocker = Some(cid.clone());
                }
                ordered.push(cid);
            }
        }
    }

    let (readiness, _, _) = compute_prereq_readiness(
        &req.target_concept_id,
        &concepts_map,
        &req.dag.edges,
        &mastery_map,
    );

    RemediationOut {
        ordered_concept_ids: ordered,
        root_blocker_concept_id: root_blocker,
        target_prereq_readiness: readiness,
    }
}

/// Helper used for two-stage cold-start initialization (onboarding prior before diagnostic).
pub fn compute_onboarding_prior(
    prior_exposure: &str,
    self_rating_1_to_5: i32,
    is_challenging_topic: bool,
) -> (f64, f64, &'static str) {
    let base = match prior_exposure {
        "Never" => 0.15,
        "Basic exposure" => 0.30,
        "Completed a course" => 0.50,
        "Practical experience" => 0.65,
        _ => 0.25,
    };
    let rating_adj = ((self_rating_1_to_5.clamp(1, 5) - 3) as f64) * 0.05;
    let challenge_adj = if is_challenging_topic { -0.10 } else { 0.0 };
    let prior = (base + rating_adj + challenge_adj).clamp(0.08, 0.75);
    (prior, 0.20, "SELF_REPORTED")
}

/// Predicts continuous Ebbinghaus decay (now, +7d, +14d) and days until mastery falls below `review_threshold`.
pub fn compute_retention_forecast(req: &RetentionForecastIn) -> RetentionForecastOut {
    let start = Instant::now();
    let state_map: HashMap<&str, &ConceptStateIn> = req
        .current_states
        .iter()
        .map(|s| (s.concept_id.as_str(), s))
        .collect();
    let threshold = req.review_threshold.clamp(0.30, 0.90);

    let mut forecasts = Vec::with_capacity(req.dag.concepts.len());
    for c in &req.dag.concepts {
        let st = state_map.get(c.concept_id.as_str());
        let stored = st.map(|s| s.mastery_prob).unwrap_or(c.p_init);
        let last_epoch = st.map(|s| s.last_event_epoch_sec).unwrap_or(0);
        let days_since = if last_epoch > 0 && req.now_epoch_sec > last_epoch {
            (req.now_epoch_sec - last_epoch) as f64 / 86400.0
        } else {
            0.0
        };

        let now_m = apply_decay(stored, c.decay_lambda, days_since);
        let m7 = apply_decay(stored, c.decay_lambda, days_since + 7.0);
        let m14 = apply_decay(stored, c.decay_lambda, days_since + 14.0);

        let floor = 0.25 * stored;
        let days_until = if now_m <= threshold {
            Some(0.0)
        } else if floor >= threshold || (stored - floor) <= 1e-9 || c.decay_lambda <= 0.0 {
            None
        } else {
            let total_days_from_last =
                -((threshold - floor) / (stored - floor)).ln() / c.decay_lambda;
            Some((total_days_from_last - days_since).max(0.0))
        };

        let urgency = match days_until {
            Some(d) if d <= 3.0 => "CRITICAL",
            Some(d) if d <= 10.0 => "DUE_SOON",
            _ if now_m < threshold => "CRITICAL",
            _ => "STABLE",
        }
        .to_string();

        forecasts.push(ConceptRetentionForecast {
            concept_id: c.concept_id.clone(),
            stored_mastery: stored,
            decayed_mastery_now: now_m,
            projected_7d_mastery: m7,
            projected_14d_mastery: m14,
            days_since_evidence: (days_since * 100.0).round() / 100.0,
            days_until_review_needed: days_until.map(|d| (d * 10.0).round() / 10.0),
            review_urgency: urgency,
        });
    }

    let mut urgent_pairs: Vec<(f64, String)> = forecasts
        .iter()
        .filter(|f| f.review_urgency != "STABLE")
        .map(|f| (f.days_until_review_needed.unwrap_or(0.0), f.concept_id.clone()))
        .collect();
    urgent_pairs.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal));
    let urgent_review_queue = urgent_pairs.into_iter().map(|(_, cid)| cid).collect();

    RetentionForecastOut {
        forecasts,
        urgent_review_queue,
        duration_us: start.elapsed().as_micros() as u64,
    }
}

/// Computes optimal Prerequisite-Ripple ROI study queue and optional "What-If" simulation.
pub fn simulate_learning_path(req: &SimulatePathIn) -> SimulatePathOut {
    let start = Instant::now();
    let concepts_map: HashMap<&str, &ConceptSpec> = req
        .dag
        .concepts
        .iter()
        .map(|c| (c.concept_id.as_str(), c))
        .collect();
    let state_map: HashMap<&str, &ConceptStateIn> = req
        .current_states
        .iter()
        .map(|s| (s.concept_id.as_str(), s))
        .collect();
    let mastery_map: HashMap<String, f64> = req
        .dag
        .concepts
        .iter()
        .map(|c| {
            let m = state_map
                .get(c.concept_id.as_str())
                .map(|s| s.mastery_prob)
                .unwrap_or(c.p_init);
            (c.concept_id.clone(), m)
        })
        .collect();

    // Precompute transitive downstream dependents count per concept
    let mut children: HashMap<&str, Vec<&str>> = HashMap::new();
    for e in &req.dag.edges {
        children
            .entry(e.from_concept_id.as_str())
            .or_default()
            .push(e.to_concept_id.as_str());
    }

    let mut downstream_counts: HashMap<String, usize> = HashMap::new();
    for c in &req.dag.concepts {
        let mut seen = HashSet::new();
        let mut q = VecDeque::new();
        q.push_back(c.concept_id.as_str());
        while let Some(u) = q.pop_front() {
            if let Some(ch) = children.get(u) {
                for &v in ch {
                    if seen.insert(v) {
                        q.push_back(v);
                    }
                }
            }
        }
        downstream_counts.insert(c.concept_id.clone(), seen.len());
    }

    let daily_min = req.daily_time_minutes.max(15);
    let mut steps: Vec<StudyStepOut> = Vec::new();
    for c in &req.dag.concepts {
        let m = mastery_map.get(&c.concept_id).copied().unwrap_or(c.p_init);
        if m >= c.target_mastery {
            continue;
        }
        let (readiness, _, _) =
            compute_prereq_readiness(&c.concept_id, &concepts_map, &req.dag.edges, &mastery_map);
        let unlocks = downstream_counts.get(&c.concept_id).copied().unwrap_or(0);
        let gap = (c.target_mastery - m).max(0.05);
        let priority = gap * (1.0 + 0.35 * unlocks as f64) * (0.4 + 0.6 * readiness);
        let est_minutes = ((gap / 0.15) * (daily_min as f64 * 0.8)).clamp(15.0, 180.0).round() as u32;
        steps.push(StudyStepOut {
            rank: 0,
            concept_id: c.concept_id.clone(),
            current_mastery: (m * 1000.0).round() / 1000.0,
            target_mastery: c.target_mastery,
            prereq_readiness: (readiness * 1000.0).round() / 1000.0,
            downstream_unlocks: unlocks,
            estimated_minutes: est_minutes,
            priority_score: (priority * 1000.0).round() / 1000.0,
        });
    }
    steps.sort_by(|a, b| {
        b.priority_score
            .partial_cmp(&a.priority_score)
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    for (idx, s) in steps.iter_mut().enumerate() {
        s.rank = idx + 1;
    }

    let what_if = req.what_if_concept_id.as_ref().map(|target_cid| {
        let baseline_states: Vec<ConceptStateIn> = req
            .dag
            .concepts
            .iter()
            .map(|c| {
                state_map
                    .get(c.concept_id.as_str())
                    .copied()
                    .cloned()
                    .unwrap_or(ConceptStateIn {
                        concept_id: c.concept_id.clone(),
                        mastery_prob: c.p_init,
                        confidence: 0.25,
                        last_event_epoch_sec: req.now_epoch_sec,
                        evidence_count: 0,
                        has_active_misconception: false,
                    })
            })
            .collect();

        let before = compute_mastery_update(&MasteryUpdateIn {
            trace_id: req.trace_id.clone(),
            student_id_hash: String::new(),
            dag: req.dag.clone(),
            current_states: baseline_states.clone(),
            modality: "quiz".to_string(),
            normalized_score: 0.5,
            occurred_epoch_sec: req.now_epoch_sec,
            attributions: vec![],
        });
        let before_blocked: HashSet<String> = before
            .updated_states
            .iter()
            .filter(|s| s.prereq_blocked)
            .map(|s| s.concept_id.clone())
            .collect();

        let after = compute_mastery_update(&MasteryUpdateIn {
            trace_id: req.trace_id.clone(),
            student_id_hash: String::new(),
            dag: req.dag.clone(),
            current_states: baseline_states,
            modality: "project".to_string(),
            normalized_score: req.what_if_score.clamp(0.0, 1.0),
            occurred_epoch_sec: req.now_epoch_sec,
            attributions: vec![AttributionIn {
                concept_id: target_cid.clone(),
                weight: 1.0,
            }],
        });

        let newly_unblocked: Vec<String> = after
            .updated_states
            .iter()
            .filter(|s| !s.prereq_blocked && before_blocked.contains(&s.concept_id))
            .map(|s| s.concept_id.clone())
            .collect();

        WhatIfUnlockOut {
            concept_id: target_cid.clone(),
            simulated_score: req.what_if_score,
            before_progress_pct: (before.overall_progress_pct * 100.0).round() / 100.0,
            after_progress_pct: (after.overall_progress_pct * 100.0).round() / 100.0,
            progress_gain_pct: ((after.overall_progress_pct - before.overall_progress_pct) * 100.0)
                .round()
                / 100.0,
            newly_unblocked_concepts: newly_unblocked,
        }
    });

    SimulatePathOut {
        study_queue: steps.into_iter().take(6).collect(),
        what_if,
        duration_us: start.elapsed().as_micros() as u64,
    }
}
