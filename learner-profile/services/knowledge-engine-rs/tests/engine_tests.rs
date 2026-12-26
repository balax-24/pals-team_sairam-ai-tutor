use knowledge_engine_rs::dag::validate_dag;
use knowledge_engine_rs::decay::apply_decay;
use knowledge_engine_rs::pabkt::{
    compute_mastery_update, compute_onboarding_prior, get_remediation_path,
};
use knowledge_engine_rs::replay::replay_student_history;
use knowledge_engine_rs::types::{
    AttributionIn, ConceptSpec, ConceptStateIn, DagSpec, EdgeSpec, HistoricalEventIn,
    MasteryUpdateIn, RemediationIn, ReplayIn,
};

fn sample_dag() -> DagSpec {
    DagSpec {
        trace_id: "tr_test".to_string(),
        course_id: "CS301_WAD".to_string(),
        concepts: vec![
            ConceptSpec {
                concept_id: "html_forms_inputs".to_string(),
                target_mastery: 0.85,
                decay_lambda: 0.015,
                p_init: 0.30,
                p_learn: 0.22,
                p_slip: 0.10,
                p_guess: 0.20,
            },
            ConceptSpec {
                concept_id: "js_form_validation".to_string(),
                target_mastery: 0.80,
                decay_lambda: 0.020,
                p_init: 0.25,
                p_learn: 0.20,
                p_slip: 0.10,
                p_guess: 0.18,
            },
            ConceptSpec {
                concept_id: "php_input_sanitisation".to_string(),
                target_mastery: 0.85,
                decay_lambda: 0.018,
                p_init: 0.20,
                p_learn: 0.20,
                p_slip: 0.12,
                p_guess: 0.15,
            },
        ],
        edges: vec![
            EdgeSpec {
                from_concept_id: "html_forms_inputs".to_string(),
                to_concept_id: "js_form_validation".to_string(),
                weight: 0.85,
                kind: "HARD_PREREQ".to_string(),
            },
            EdgeSpec {
                from_concept_id: "js_form_validation".to_string(),
                to_concept_id: "php_input_sanitisation".to_string(),
                weight: 0.90,
                kind: "HARD_PREREQ".to_string(),
            },
        ],
    }
}

#[test]
fn test_dag_invariants() {
    let dag = sample_dag();
    let ok = validate_dag(&dag);
    assert!(ok.is_valid);
    assert_eq!(
        ok.topological_order,
        vec![
            "html_forms_inputs".to_string(),
            "js_form_validation".to_string(),
            "php_input_sanitisation".to_string(),
        ]
    );
    assert!(ok.duration_us < 5000);

    // Multi-hop cycle rejection
    let mut cyclic = dag.clone();
    cyclic.edges.push(EdgeSpec {
        from_concept_id: "php_input_sanitisation".to_string(),
        to_concept_id: "html_forms_inputs".to_string(),
        weight: 0.7,
        kind: "HARD_PREREQ".to_string(),
    });
    let bad = validate_dag(&cyclic);
    assert!(!bad.is_valid);
    assert!(!bad.cycle_nodes.is_empty());

    // Self-loop rejection
    let mut self_loop = dag;
    self_loop.edges.push(EdgeSpec {
        from_concept_id: "js_form_validation".to_string(),
        to_concept_id: "js_form_validation".to_string(),
        weight: 1.0,
        kind: "HARD_PREREQ".to_string(),
    });
    let bad_self = validate_dag(&self_loop);
    assert!(!bad_self.is_valid);
}

#[test]
fn test_decay_no_op_and_floor() {
    assert!((apply_decay(0.80, 0.02, 0.0) - 0.80).abs() < 1e-9);
    let decayed_30 = apply_decay(0.80, 0.02, 30.0);
    assert!(decayed_30 < 0.80 && decayed_30 > 0.20);
    let decayed_huge = apply_decay(0.80, 0.02, 5000.0);
    assert!((decayed_huge - 0.20).abs() < 1e-4);
}

#[test]
fn test_pabkt_monotonicity_and_prereq_blocking() {
    let dag = sample_dag();
    let states = vec![
        ConceptStateIn {
            concept_id: "html_forms_inputs".to_string(),
            mastery_prob: 0.90,
            confidence: 0.85,
            last_event_epoch_sec: 1000,
            evidence_count: 3,
            has_active_misconception: false,
        },
        ConceptStateIn {
            concept_id: "js_form_validation".to_string(),
            mastery_prob: 0.35,
            confidence: 0.60,
            last_event_epoch_sec: 1000,
            evidence_count: 2,
            has_active_misconception: false,
        },
        ConceptStateIn {
            concept_id: "php_input_sanitisation".to_string(),
            mastery_prob: 0.25,
            confidence: 0.25,
            last_event_epoch_sec: 1000,
            evidence_count: 0,
            has_active_misconception: false,
        },
    ];

    let up = compute_mastery_update(&MasteryUpdateIn {
        trace_id: "tr_1".to_string(),
        student_id_hash: "hash".to_string(),
        dag: dag.clone(),
        current_states: states.clone(),
        modality: "project".to_string(),
        normalized_score: 0.95,
        occurred_epoch_sec: 2000,
        attributions: vec![AttributionIn {
            concept_id: "js_form_validation".to_string(),
            weight: 1.0,
        }],
    });
    let js_up = up.updated_states.iter().find(|s| s.concept_id == "js_form_validation").unwrap();
    assert!(js_up.mastery_prob > 0.35 && js_up.mastery_prob <= 0.99);

    let down = compute_mastery_update(&MasteryUpdateIn {
        trace_id: "tr_2".to_string(),
        student_id_hash: "hash".to_string(),
        dag: dag.clone(),
        current_states: states.clone(),
        modality: "quiz".to_string(),
        normalized_score: 0.05,
        occurred_epoch_sec: 2000,
        attributions: vec![AttributionIn {
            concept_id: "js_form_validation".to_string(),
            weight: 1.0,
        }],
    });
    let js_down = down.updated_states.iter().find(|s| s.concept_id == "js_form_validation").unwrap();
    assert!(js_down.mastery_prob < 0.35 && js_down.mastery_prob >= 0.01);

    let php_down = down.updated_states.iter().find(|s| s.concept_id == "php_input_sanitisation").unwrap();
    assert!(php_down.prereq_blocked);
    assert_eq!(php_down.blocking_prereq_id.as_deref(), Some("js_form_validation"));
    assert_eq!(php_down.tier, "Prereq-Locked");

    let rem = get_remediation_path(&RemediationIn {
        trace_id: "tr_3".to_string(),
        dag,
        current_states: states,
        target_concept_id: "php_input_sanitisation".to_string(),
    });
    assert_eq!(rem.root_blocker_concept_id.as_deref(), Some("js_form_validation"));
}

/// The same numbers are checked against the Python version in tests/test_mastery_formula.py.
#[test]
fn test_one_failure_is_weak_evidence_but_failures_add_up() {
    let mut mastery = 0.60;
    let mut seen = vec![];
    for (i, score) in [0.0, 0.0, 0.0, 1.0].iter().enumerate() {
        let out = compute_mastery_update(&MasteryUpdateIn {
            trace_id: "tr_fail".to_string(),
            student_id_hash: "hash".to_string(),
            dag: sample_dag(),
            current_states: vec![ConceptStateIn {
                concept_id: "html_forms_inputs".to_string(),
                mastery_prob: mastery,
                confidence: 0.60,
                last_event_epoch_sec: 1000,
                evidence_count: 2 + i as u32,
                has_active_misconception: false,
            }],
            modality: "lab".to_string(),
            normalized_score: *score,
            occurred_epoch_sec: 1000,
            attributions: vec![AttributionIn { concept_id: "html_forms_inputs".to_string(), weight: 1.0 }],
        });
        mastery = out.updated_states.iter().find(|s| s.concept_id == "html_forms_inputs").unwrap().mastery_prob;
        seen.push((mastery * 10000.0).round() / 10000.0);
    }
    assert_eq!(seen, vec![0.4541, 0.3353, 0.2442, 0.6912]);
}

#[test]
fn test_replay_bit_for_bit_parity() {
    let dag = sample_dag();
    let events = vec![
        HistoricalEventIn {
            event_id: "e1".to_string(),
            modality: "onboarding_diagnostic".to_string(),
            normalized_score: 0.85,
            occurred_epoch_sec: 1_700_000_000,
            attributions: vec![AttributionIn { concept_id: "html_forms_inputs".to_string(), weight: 1.0 }],
        },
        HistoricalEventIn {
            event_id: "e2".to_string(),
            modality: "quiz".to_string(),
            normalized_score: 0.30,
            occurred_epoch_sec: 1_700_086_400,
            attributions: vec![AttributionIn { concept_id: "js_form_validation".to_string(), weight: 1.0 }],
        },
        HistoricalEventIn {
            event_id: "e3".to_string(),
            modality: "tutor_check".to_string(),
            normalized_score: 0.90,
            occurred_epoch_sec: 1_700_172_800,
            attributions: vec![AttributionIn { concept_id: "js_form_validation".to_string(), weight: 1.0 }],
        },
    ];

    let r1 = replay_student_history(&ReplayIn {
        trace_id: "tr_r1".to_string(),
        student_id_hash: "stu".to_string(),
        dag: dag.clone(),
        initial_priors: vec![],
        events: events.clone(),
        until_epoch_sec: 1_800_000_000,
    });
    let r2 = replay_student_history(&ReplayIn {
        trace_id: "tr_r2".to_string(),
        student_id_hash: "stu".to_string(),
        dag,
        initial_priors: vec![],
        events,
        until_epoch_sec: 1_800_000_000,
    });

    assert_eq!(r1.updated_states.len(), r2.updated_states.len());
    for (a, b) in r1.updated_states.iter().zip(r2.updated_states.iter()) {
        assert!((a.mastery_prob - b.mastery_prob).abs() < 1e-12);
    }
}

#[test]
fn test_onboarding_two_stage_priors() {
    let (p1, c1, src1) = compute_onboarding_prior("Basic exposure", 3, true);
    assert!((p1 - 0.20).abs() < 1e-9);
    assert!((c1 - 0.20).abs() < 1e-9);
    assert_eq!(src1, "SELF_REPORTED");

    let (p2, _, _) = compute_onboarding_prior("Practical experience", 5, false);
    assert!((p2 - 0.75).abs() < 1e-9);
}

#[test]
fn test_retention_forecast_and_whatif_simulator() {
    use knowledge_engine_rs::pabkt::{compute_retention_forecast, simulate_learning_path};
    use knowledge_engine_rs::types::{RetentionForecastIn, SimulatePathIn};

    let dag = sample_dag();
    let now = 1_750_000_000;
    let states = vec![
        ConceptStateIn {
            concept_id: "html_forms_inputs".to_string(),
            mastery_prob: 0.72,
            confidence: 0.80,
            last_event_epoch_sec: now - 12 * 86400,
            evidence_count: 3,
            has_active_misconception: false,
        },
        ConceptStateIn {
            concept_id: "js_form_validation".to_string(),
            mastery_prob: 0.30,
            confidence: 0.45,
            last_event_epoch_sec: now - 5 * 86400,
            evidence_count: 1,
            has_active_misconception: false,
        },
        ConceptStateIn {
            concept_id: "php_input_sanitisation".to_string(),
            mastery_prob: 0.25,
            confidence: 0.25,
            last_event_epoch_sec: now,
            evidence_count: 0,
            has_active_misconception: false,
        },
    ];

    let fc = compute_retention_forecast(&RetentionForecastIn {
        trace_id: "tr_fc".to_string(),
        dag: dag.clone(),
        current_states: states.clone(),
        now_epoch_sec: now,
        review_threshold: 0.70,
    });
    assert_eq!(fc.forecasts.len(), 3);
    assert!(!fc.urgent_review_queue.is_empty());
    assert!(fc.forecasts[0].decayed_mastery_now < fc.forecasts[0].stored_mastery);
    assert!(fc.forecasts[0].projected_14d_mastery <= fc.forecasts[0].projected_7d_mastery);

    let sim = simulate_learning_path(&SimulatePathIn {
        trace_id: "tr_sim".to_string(),
        dag,
        current_states: states,
        now_epoch_sec: now,
        daily_time_minutes: 60,
        what_if_concept_id: Some("js_form_validation".to_string()),
        what_if_score: 0.96,
    });
    assert!(!sim.study_queue.is_empty());
    let wi = sim.what_if.expect("what_if summary present");
    assert!(wi.progress_gain_pct > 0.0);
    assert!(wi
        .newly_unblocked_concepts
        .contains(&"php_input_sanitisation".to_string()));
}

#[test]
fn test_moonshot_causal_boed_conformal_dkt_ast_twins_zkp_clt() {
    use knowledge_engine_rs::ast_binder::{analyze_code_ast, AstAnalyzeIn};
    use knowledge_engine_rs::boed::{select_next_adaptive_probe, BoedCandidate, BoedIn, BoedObservation};
    use knowledge_engine_rs::causal::{compute_causal_counterfactual, CausalCounterfactualIn};
    use knowledge_engine_rs::clt_kalman::{estimate_cognitive_load, CltKalmanIn, CltTelemetrySignal};
    use knowledge_engine_rs::conformal::{compute_conformal_bounds, ConformalIn};
    use knowledge_engine_rs::dkt_neural::{infer_disentangled_dkt, DktDisentangleIn};
    use knowledge_engine_rs::twin_sim::{run_cohort_twin_simulation, TwinSimIn};
    use knowledge_engine_rs::zkp_passport::{generate_zkp_passport, verify_zkp_passport, ZkpClaimInput};

    let dag = sample_dag();
    let base_states = vec![
        ConceptStateIn {
            concept_id: "html_forms_inputs".to_string(),
            mastery_prob: 0.78,
            confidence: 0.75,
            last_event_epoch_sec: 1_750_000_000,
            evidence_count: 3,
            has_active_misconception: false,
        },
        ConceptStateIn {
            concept_id: "js_form_validation".to_string(),
            mastery_prob: 0.32,
            confidence: 0.40,
            last_event_epoch_sec: 1_750_000_000,
            evidence_count: 1,
            has_active_misconception: false,
        },
        ConceptStateIn {
            concept_id: "php_input_sanitisation".to_string(),
            mastery_prob: 0.25,
            confidence: 0.25,
            last_event_epoch_sec: 1_750_000_000,
            evidence_count: 0,
            has_active_misconception: false,
        },
    ];

    // 1. Causal Counterfactual Twin
    let cf = compute_causal_counterfactual(&CausalCounterfactualIn {
        trace_id: "tr_cf".to_string(),
        student_id_hash: "stu_hash".to_string(),
        dag: dag.clone(),
        initial_priors: base_states.clone(),
        events: vec![],
        do_concept_id: "js_form_validation".to_string(),
        do_mastery: 0.92,
        do_epoch_sec: Some(1_750_000_100),
    });
    assert!(cf.average_treatment_effect_pct > 0.0);
    assert!(cf.unblocked_concepts.contains(&"php_input_sanitisation".to_string()));

    // 2. BOED Expected Information Gain
    let boed = select_next_adaptive_probe(&BoedIn {
        dag: dag.clone(),
        current_states: base_states.clone(),
        observations: vec![BoedObservation {
            concept_id: "html_forms_inputs".to_string(),
            is_correct: true,
        }],
        candidate_questions: vec![
            BoedCandidate {
                question_id: "q_js".to_string(),
                concept_id: "js_form_validation".to_string(),
                p_guess: 0.20,
                p_slip: 0.10,
            },
            BoedCandidate {
                question_id: "q_php".to_string(),
                concept_id: "php_input_sanitisation".to_string(),
                p_guess: 0.20,
                p_slip: 0.10,
            },
        ],
    });
    assert!(boed.recommended_next.is_some());
    assert!(boed.recommended_next.unwrap().eig_bits > 0.0);

    // 3. Neural Disentangled DKT + Conformal Bounds
    let dkt = infer_disentangled_dkt(&DktDisentangleIn {
        dag: dag.clone(),
        current_states: base_states.clone(),
        recent_events: vec![],
        target_concept_id: "js_form_validation".to_string(),
        observed_score: 0.90,
    });
    assert!((dkt.neural_mastery_prob - dkt.pabkt_anchor_prob).abs() <= 0.2501);

    let conf = compute_conformal_bounds(&ConformalIn {
        dag: dag.clone(),
        current_states: base_states,
        calibration_residuals: vec![0.05, 0.08, 0.12, 0.15, 0.20],
        alpha: 0.10,
        prereq_gate_threshold: 0.60,
    });
    assert_eq!(conf.bounds.len(), 3);
    assert!(conf.bounds[0].lower_bound < conf.bounds[0].upper_bound);

    // 4. Rust AST Code Binder
    let ast = analyze_code_ast(&AstAnalyzeIn {
        language: "php".to_string(),
        code: "$stmt = $pdo->prepare('SELECT * FROM users WHERE id = ?');\n$sql = \"SELECT * FROM logs WHERE uid = $_GET[id]\";".to_string(),
        course_id: "CS301_WAD".to_string(),
    });
    assert!(ast.findings.iter().any(|f| f.signature == "ast:sql_raw_interpolation"));
    assert!(ast.findings.iter().any(|f| f.signature == "ast:pdo_prepared_binding"));

    // 5. 1000-Twin Parallel Rayon Simulation
    let twins = run_cohort_twin_simulation(&TwinSimIn {
        dag,
        num_twins: 1000,
        weeks: 8,
        daily_time_minutes: 45,
    });
    assert_eq!(twins.num_twins, 1000);
    assert_eq!(twins.weekly_trajectory.len(), 8);
    assert!(twins.throughput_transitions_per_sec > 10_000);

    // 6. ZKP Skill Passport + Verifier + Tamper Detection
    let mut zkp = generate_zkp_passport(&ZkpClaimInput {
        student_id_hash: "hash_042".to_string(),
        course_id: "CS301_WAD".to_string(),
        claimed_concepts: vec!["html_forms_inputs".to_string()],
        concept_lower_bounds: vec![0.81],
        evidence_counts: vec![4],
        threshold: 0.70,
        min_events: 2,
        nonce: "nonce_xyz".to_string(),
    });
    assert!(verify_zkp_passport(&zkp));
    zkp.threshold = 0.90; // tamper
    assert!(!verify_zkp_passport(&zkp));

    // 7. CLT Kalman Filter
    let clt = estimate_cognitive_load(&CltKalmanIn {
        prev_cognitive_load: 0.40,
        prev_persistence: 0.70,
        local_hour_ist: 23,
        signals: vec![CltTelemetrySignal {
            response_time_sec: 95.0,
            expected_time_sec: 30.0,
            hint_requests: 3,
            retry_count: 2,
            is_correct: false,
        }],
    });
    assert!(clt.cognitive_load_index > 0.55);
}
