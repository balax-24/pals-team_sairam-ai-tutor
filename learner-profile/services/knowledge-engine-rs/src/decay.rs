pub const CLAMP_MIN: f64 = 0.01;
pub const CLAMP_MAX: f64 = 0.99;

/// Ebbinghaus exponential forgetting decay preserving a 25% durable floor.
pub fn apply_decay(m_prev: f64, lambda_c: f64, delta_days: f64) -> f64 {
    if delta_days <= 0.0 {
        return m_prev.clamp(CLAMP_MIN, CLAMP_MAX);
    }
    let m_floor = 0.25 * m_prev;
    let decayed = m_floor + (m_prev - m_floor) * (-lambda_c * delta_days).exp();
    decayed.clamp(CLAMP_MIN, CLAMP_MAX)
}
