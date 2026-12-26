use serde::{Deserialize, Serialize};
use std::time::Instant;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CltTelemetrySignal {
    pub response_time_sec: f64,
    pub expected_time_sec: f64,
    pub hint_requests: u32,
    pub retry_count: u32,
    pub is_correct: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CltKalmanIn {
    #[serde(default = "default_load")]
    pub prev_cognitive_load: f64,
    #[serde(default = "default_persist")]
    pub prev_persistence: f64,
    #[serde(default = "default_hour")]
    pub local_hour_ist: u32,
    pub signals: Vec<CltTelemetrySignal>,
}

fn default_load() -> f64 {
    0.35
}
fn default_persist() -> f64 {
    0.70
}
fn default_hour() -> u32 {
    18
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CltKalmanOut {
    pub cognitive_load_index: f64,
    pub persistence_momentum: f64,
    pub fatigue_state: String,
    pub recommended_scaffolding_mode: String,
    pub context_token_budget_scale: f64,
    pub duration_us: u64,
}

/// 2-state Bayesian Kalman Filter estimating Cognitive Load Theory (Sweller/Feinberg [28], [37]).
pub fn estimate_cognitive_load(req: &CltKalmanIn) -> CltKalmanOut {
    let start = Instant::now();
    let mut load = req.prev_cognitive_load.clamp(0.05, 0.95);
    let mut persist = req.prev_persistence.clamp(0.05, 0.99);
    let mut var_load = 0.08_f64;

    // Diurnal fatigue prior for post-college hours (IST)
    let diurnal_offset = if req.local_hour_ist >= 22 || req.local_hour_ist <= 5 {
        0.12
    } else if (16..=20).contains(&req.local_hour_ist) {
        0.04
    } else {
        0.0
    };

    for s in &req.signals {
        let ratio = (s.response_time_sec / s.expected_time_sec.max(5.0)).clamp(0.15, 4.0);
        let obs_load = (0.35 * (ratio.ln().max(-0.5) + 0.5)
            + 0.14 * s.retry_count.min(4) as f64
            + 0.10 * s.hint_requests.min(4) as f64
            + if s.is_correct { 0.0 } else { 0.12 }
            + diurnal_offset)
            .clamp(0.05, 0.98);

        // Kalman predict + measurement update
        let pred_var = var_load + 0.025;
        let r_noise = 0.09_f64;
        let k_gain = pred_var / (pred_var + r_noise);
        load = (load + k_gain * (obs_load - load)).clamp(0.05, 0.98);
        var_load = (1.0 - k_gain) * pred_var;

        let obs_persist = if s.is_correct {
            0.90
        } else if s.retry_count > 0 {
            0.65
        } else {
            0.35
        };
        persist = (0.75 * persist + 0.25 * obs_persist).clamp(0.05, 0.99);
    }

    let (fatigue_state, scaffold, token_scale) = if load >= 0.78 {
        ("OVERLOADED", "COOLDOWN_REVIEW", 0.60)
    } else if load >= 0.60 {
        ("HIGH_STRAIN", "MICRO_STEP", 0.75)
    } else if load >= 0.40 {
        ("OPTIMAL_FLOW", "WORKED_EXAMPLE", 1.0)
    } else {
        ("UNDER_CHALLENGED", "CHALLENGE", 1.25)
    };

    CltKalmanOut {
        cognitive_load_index: (load * 1000.0).round() / 1000.0,
        persistence_momentum: (persist * 1000.0).round() / 1000.0,
        fatigue_state: fatigue_state.to_string(),
        recommended_scaffolding_mode: scaffold.to_string(),
        context_token_budget_scale: token_scale,
        duration_us: start.elapsed().as_micros() as u64,
    }
}
