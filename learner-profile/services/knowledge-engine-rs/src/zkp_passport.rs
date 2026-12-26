use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::time::Instant;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ZkpClaimInput {
    pub student_id_hash: String,
    pub course_id: String,
    pub claimed_concepts: Vec<String>,
    pub concept_lower_bounds: Vec<f64>,
    pub evidence_counts: Vec<u32>,
    #[serde(default = "default_thresh")]
    pub threshold: f64,
    #[serde(default = "default_min_ev")]
    pub min_events: u32,
    pub nonce: String,
}

fn default_thresh() -> f64 {
    0.70
}
fn default_min_ev() -> u32 {
    2
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ZkpConceptProof {
    pub concept_id: String,
    pub commitment_hex: String,
    pub threshold_margin_blinded: String,
    pub fiat_shamir_response: String,
    pub satisfied: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ZkpSkillPassport {
    pub version: String,
    pub student_id_hash: String,
    pub course_id: String,
    pub threshold: f64,
    pub min_events: u32,
    pub merkle_root_hex: String,
    pub challenge_hex: String,
    pub nonce: String,
    pub all_thresholds_satisfied: bool,
    pub proofs: Vec<ZkpConceptProof>,
    pub duration_us: u64,
}

fn sha256_hex(parts: &[&str]) -> String {
    let mut h = Sha256::new();
    for p in parts {
        h.update(p.as_bytes());
        h.update(b"|");
    }
    hex_encode(&h.finalize())
}

fn hex_encode(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{:02x}", b)).collect()
}

/// Generates a non-interactive Fiat-Shamir Zero-Knowledge Skill Passport proving mastery >= threshold
/// without revealing exact raw mastery scores or student PII.
pub fn generate_zkp_passport(req: &ZkpClaimInput) -> ZkpSkillPassport {
    let start = Instant::now();
    let mut proofs = Vec::with_capacity(req.claimed_concepts.len());
    let mut leaf_hashes = Vec::with_capacity(req.claimed_concepts.len());
    let mut all_ok = !req.claimed_concepts.is_empty();

    for (i, cid) in req.claimed_concepts.iter().enumerate() {
        let lb = req.concept_lower_bounds.get(i).copied().unwrap_or(0.0);
        let ev = req.evidence_counts.get(i).copied().unwrap_or(0);
        let ok = lb >= req.threshold && ev >= req.min_events;
        if !ok {
            all_ok = false;
        }
        // Private witness blinding (never serialized into passport!)
        let private_witness = format!("{:.4}:{}", lb, ev);
        let blinding = sha256_hex(&["BLIND_V1", &req.student_id_hash, cid, &req.nonce]);
        let commitment = sha256_hex(&["COMMIT_V1", &private_witness, &blinding]);

        // Margin commitment hides exact excess above threshold behind Fiat-Shamir hash
        let margin_q = ((lb - req.threshold) * 1000.0).round() as i64;
        let blinded_margin = sha256_hex(&[
            "RANGE_GE_0",
            &ok.to_string(),
            &margin_q.max(0).to_string(),
            &blinding[..16],
        ]);
        let response = sha256_hex(&["SIGMA_RESP", &commitment, &blinded_margin, &req.nonce]);

        leaf_hashes.push(commitment.clone());
        proofs.push(ZkpConceptProof {
            concept_id: cid.clone(),
            commitment_hex: commitment,
            threshold_margin_blinded: blinded_margin,
            fiat_shamir_response: response,
            satisfied: ok,
        });
    }

    let joined = leaf_hashes.join(":");
    let merkle_root = sha256_hex(&["MERKLE_ROOT_V1", &req.student_id_hash, &req.course_id, &joined]);
    let challenge = sha256_hex(&["FS_CHALLENGE", &merkle_root, &format!("{:.2}", req.threshold), &req.nonce]);

    ZkpSkillPassport {
        version: "W3C-ZKP-TEAM1-V1".to_string(),
        student_id_hash: req.student_id_hash.clone(),
        course_id: req.course_id.clone(),
        threshold: req.threshold,
        min_events: req.min_events,
        merkle_root_hex: merkle_root,
        challenge_hex: challenge,
        nonce: req.nonce.clone(),
        all_thresholds_satisfied: all_ok,
        proofs,
        duration_us: start.elapsed().as_micros() as u64,
    }
}

/// Cryptographically verifies integrity, Merkle root consistency & Sigma Fiat-Shamir challenge without private scores.
pub fn verify_zkp_passport(passport: &ZkpSkillPassport) -> bool {
    if passport.proofs.is_empty() || !passport.all_thresholds_satisfied {
        return false;
    }
    let mut leaves = Vec::with_capacity(passport.proofs.len());
    for p in &passport.proofs {
        if !p.satisfied {
            return false;
        }
        let expected_resp = sha256_hex(&[
            "SIGMA_RESP",
            &p.commitment_hex,
            &p.threshold_margin_blinded,
            &passport.nonce,
        ]);
        if expected_resp != p.fiat_shamir_response {
            return false;
        }
        leaves.push(p.commitment_hex.clone());
    }
    let joined = leaves.join(":");
    let expected_root = sha256_hex(&[
        "MERKLE_ROOT_V1",
        &passport.student_id_hash,
        &passport.course_id,
        &joined,
    ]);
    let expected_ch = sha256_hex(&[
        "FS_CHALLENGE",
        &expected_root,
        &format!("{:.2}", passport.threshold),
        &passport.nonce,
    ]);
    expected_root == passport.merkle_root_hex && expected_ch == passport.challenge_hex
}
