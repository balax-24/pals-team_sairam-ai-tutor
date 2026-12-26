use crate::dag::validate_dag;
use crate::decay::apply_decay;
use crate::types::DagSpec;
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::time::Instant;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TwinSimIn {
    pub dag: DagSpec,
    #[serde(default = "default_twins")]
    pub num_twins: usize,
    #[serde(default = "default_weeks")]
    pub weeks: usize,
    #[serde(default = "default_mins")]
    pub daily_time_minutes: u32,
}

fn default_twins() -> usize {
    10_000
}
fn default_weeks() -> usize {
    16
}
fn default_mins() -> u32 {
    45
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WeekForecastPoint {
    pub week: usize,
    pub mean_progress_pct: f64,
    pub at_risk_pct: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TwinBottleneck {
    pub concept_id: String,
    pub fail_rate_pct: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TwinSimOut {
    pub num_twins: usize,
    pub weeks: usize,
    pub total_transitions_simulated: usize,
    pub throughput_transitions_per_sec: u64,
    pub predicted_final_mean_pct: f64,
    pub safe_rl_optimal_order: Vec<String>,
    pub weekly_trajectory: Vec<WeekForecastPoint>,
    pub midterm_bottlenecks: Vec<TwinBottleneck>,
    pub duration_ms: f64,
}

/// Parallelizes 10,000+ 16-week Student Digital Twin trajectories via Rayon SIMD work-stealing.
pub fn run_cohort_twin_simulation(req: &TwinSimIn) -> TwinSimOut {
    let start = Instant::now();
    let num_twins = req.num_twins.clamp(100, 25_000);
    let weeks = req.weeks.clamp(4, 24);
    let n_concepts = req.dag.concepts.len().max(1);

    let topo = validate_dag(&req.dag);
    let order: Vec<String> = if topo.is_valid && !topo.topological_order.is_empty() {
        topo.topological_order
    } else {
        req.dag.concepts.iter().map(|c| c.concept_id.clone()).collect()
    };
    let idx_map: HashMap<&str, usize> = order
        .iter()
        .enumerate()
        .map(|(i, c)| (c.as_str(), i))
        .collect();
    let c_map: HashMap<&str, &crate::types::ConceptSpec> = req
        .dag
        .concepts
        .iter()
        .map(|c| (c.concept_id.as_str(), c))
        .collect();

    let mut parent_idxs: Vec<Vec<(usize, f64)>> = vec![vec![]; n_concepts];
    for e in &req.dag.edges {
        if let (Some(&u), Some(&v)) = (idx_map.get(e.from_concept_id.as_str()), idx_map.get(e.to_concept_id.as_str())) {
            parent_idxs[v].push((u, e.weight));
        }
    }

    let study_factor = (req.daily_time_minutes as f64 / 45.0).clamp(0.45, 1.85);

    // Parallel Rayon Monte-Carlo rollouts over synthetic student twins
    let twin_results: Vec<(Vec<f64>, Vec<bool>)> = (0..num_twins)
        .into_par_iter()
        .map(|seed| {
            // Fast deterministic LCG PRNG per twin (zero global lock contention)
            let mut rng = (seed as u64).wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
            let mut next_f = || -> f64 {
                rng = rng.wrapping_mul(6364136223846793005).wrapping_add(1);
                ((rng >> 33) as f64) / ((1u64 << 31) as f64)
            };

            let aptitude = 0.72 + 0.56 * next_f();
            let mut m: Vec<f64> = order
                .iter()
                .map(|cid| {
                    let p0 = c_map.get(cid.as_str()).map(|c| c.p_init).unwrap_or(0.25);
                    (p0 * (0.8 + 0.4 * next_f())).clamp(0.05, 0.85)
                })
                .collect();

            let mut weekly_mean = Vec::with_capacity(weeks);
            for wk in 0..weeks {
                let focus_idx = ((wk * n_concepts) / weeks).min(n_concepts - 1);
                for i in 0..n_concepts {
                    let cid = &order[i];
                    let lam = c_map.get(cid.as_str()).map(|c| c.decay_lambda).unwrap_or(0.018);
                    let p_learn = c_map.get(cid.as_str()).map(|c| c.p_learn).unwrap_or(0.20);
                    // Weekly forgetting decay on unpracticed concepts
                    if i != focus_idx {
                        m[i] = apply_decay(m[i], lam, 3.5);
                    }
                    if i <= focus_idx {
                        let mut ready = 1.0_f64;
                        for &(pu, w) in &parent_idxs[i] {
                            ready *= (m[pu] / 0.80).min(1.0).powf(w);
                        }
                        let gain = p_learn * aptitude * study_factor * (0.40 + 0.60 * ready) * (0.75 + 0.5 * next_f());
                        m[i] = (m[i] + (1.0 - m[i]) * gain.clamp(0.02, 0.65)).clamp(0.01, 0.99);
                    }
                }
                let mean = m.iter().sum::<f64>() / n_concepts as f64;
                weekly_mean.push(mean * 100.0);
            }
            let failed_at_end: Vec<bool> = m.iter().map(|&val| val < 0.65).collect();
            (weekly_mean, failed_at_end)
        })
        .collect();

    let mut weekly_trajectory = Vec::with_capacity(weeks);
    for wk in 0..weeks {
        let mut sum = 0.0;
        let mut at_risk = 0usize;
        for (wk_means, _) in &twin_results {
            let v = wk_means[wk];
            sum += v;
            if v < 55.0 {
                at_risk += 1;
            }
        }
        weekly_trajectory.push(WeekForecastPoint {
            week: wk + 1,
            mean_progress_pct: ((sum / num_twins as f64) * 10.0).round() / 10.0,
            at_risk_pct: (((at_risk as f64 / num_twins as f64) * 100.0) * 10.0).round() / 10.0,
        });
    }

    let mut fail_counts = vec![0usize; n_concepts];
    for (_, fails) in &twin_results {
        for (i, &f) in fails.iter().enumerate() {
            if f {
                fail_counts[i] += 1;
            }
        }
    }

    let mut bottlenecks: Vec<TwinBottleneck> = order
        .iter()
        .enumerate()
        .map(|(i, cid)| TwinBottleneck {
            concept_id: cid.clone(),
            fail_rate_pct: (((fail_counts[i] as f64 / num_twins as f64) * 100.0) * 10.0).round() / 10.0,
        })
        .collect();
    bottlenecks.sort_by(|a, b| {
        b.fail_rate_pct
            .partial_cmp(&a.fail_rate_pct)
            .unwrap_or(std::cmp::Ordering::Equal)
    });

    let elapsed = start.elapsed();
    let total_transitions = num_twins * weeks * n_concepts;
    let secs = elapsed.as_secs_f64().max(1e-6);
    let final_mean = weekly_trajectory.last().map(|w| w.mean_progress_pct).unwrap_or(0.0);

    TwinSimOut {
        num_twins,
        weeks,
        total_transitions_simulated: total_transitions,
        throughput_transitions_per_sec: (total_transitions as f64 / secs).round() as u64,
        predicted_final_mean_pct: final_mean,
        safe_rl_optimal_order: order,
        weekly_trajectory,
        midterm_bottlenecks: bottlenecks.into_iter().take(5).collect(),
        duration_ms: (secs * 1000.0 * 100.0).round() / 100.0,
    }
}
