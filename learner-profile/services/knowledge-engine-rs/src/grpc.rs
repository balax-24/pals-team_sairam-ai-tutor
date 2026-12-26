use crate::dag::validate_dag;
use crate::pabkt::{compute_mastery_update, get_remediation_path};
use crate::replay::replay_student_history;
use crate::types::{
    AttributionIn, ConceptSpec, ConceptStateIn, DagSpec, EdgeSpec, HistoricalEventIn,
    MasteryUpdateIn, MasteryUpdateOut, RemediationIn, ReplayIn,
};
use tonic::{Request, Response, Status};

pub mod proto {
    tonic::include_proto!("pals.team1.v1");
}

use proto::knowledge_engine_server::KnowledgeEngine;
use proto::{
    BatchMasteryRequest, BatchMasteryResponse, DagPayload, DagValidationResult, MasteryUpdateRequest,
    MasteryUpdateResponse, RemediationPathRequest, RemediationPathResponse, ReplayRequest,
    StudentStateSnapshot, UpdatedConceptState,
};

#[derive(Debug, Default)]
pub struct KnowledgeEngineService;

#[allow(clippy::result_large_err)]
fn from_proto_dag(d: Option<DagPayload>) -> Result<DagSpec, Status> {
    let d = d.ok_or_else(|| Status::invalid_argument("dag payload is required"))?;
    Ok(DagSpec {
        trace_id: d.trace_id,
        course_id: d.course_id,
        concepts: d
            .concepts
            .into_iter()
            .map(|c| ConceptSpec {
                concept_id: c.concept_id,
                target_mastery: c.target_mastery,
                decay_lambda: c.decay_lambda,
                p_init: c.p_init,
                p_learn: c.p_learn,
                p_slip: c.p_slip,
                p_guess: c.p_guess,
            })
            .collect(),
        edges: d
            .edges
            .into_iter()
            .map(|e| EdgeSpec {
                from_concept_id: e.from_concept_id,
                to_concept_id: e.to_concept_id,
                weight: e.weight,
                kind: e.kind,
            })
            .collect(),
    })
}

fn from_proto_states(states: Vec<proto::CurrentConceptState>) -> Vec<ConceptStateIn> {
    states
        .into_iter()
        .map(|s| ConceptStateIn {
            concept_id: s.concept_id,
            mastery_prob: s.mastery_prob,
            confidence: s.confidence,
            last_event_epoch_sec: s.last_event_epoch_sec,
            evidence_count: s.evidence_count,
            has_active_misconception: s.has_active_misconception,
        })
        .collect()
}

fn to_proto_updated(out: MasteryUpdateOut) -> MasteryUpdateResponse {
    MasteryUpdateResponse {
        updated_states: out
            .updated_states
            .into_iter()
            .map(|u| UpdatedConceptState {
                concept_id: u.concept_id,
                mastery_prob: u.mastery_prob,
                confidence: u.confidence,
                tier: u.tier,
                prereq_readiness: u.prereq_readiness,
                prereq_blocked: u.prereq_blocked,
                blocking_prereq_id: u.blocking_prereq_id.unwrap_or_default(),
                delta_mastery: u.delta_mastery,
            })
            .collect(),
        overall_progress_pct: out.overall_progress_pct,
        duration_us: out.duration_us,
    }
}

#[tonic::async_trait]
impl KnowledgeEngine for KnowledgeEngineService {
    async fn validate_dag(
        &self,
        request: Request<DagPayload>,
    ) -> Result<Response<DagValidationResult>, Status> {
        let dag = from_proto_dag(Some(request.into_inner()))?;
        let res = validate_dag(&dag);
        Ok(Response::new(DagValidationResult {
            is_valid: res.is_valid,
            topological_order: res.topological_order,
            cycle_nodes: res.cycle_nodes,
            orphan_nodes: res.orphan_nodes,
            duration_us: res.duration_us,
        }))
    }

    async fn compute_mastery_update(
        &self,
        request: Request<MasteryUpdateRequest>,
    ) -> Result<Response<MasteryUpdateResponse>, Status> {
        let r = request.into_inner();
        let req_in = MasteryUpdateIn {
            trace_id: r.trace_id,
            student_id_hash: r.student_id_hash,
            dag: from_proto_dag(r.dag)?,
            current_states: from_proto_states(r.current_states),
            modality: r.modality,
            normalized_score: r.normalized_score,
            occurred_epoch_sec: r.occurred_epoch_sec,
            attributions: r
                .attributions
                .into_iter()
                .map(|a| AttributionIn {
                    concept_id: a.concept_id,
                    weight: a.weight,
                })
                .collect(),
        };
        let out = compute_mastery_update(&req_in);
        Ok(Response::new(to_proto_updated(out)))
    }

    async fn compute_batch_mastery(
        &self,
        request: Request<BatchMasteryRequest>,
    ) -> Result<Response<BatchMasteryResponse>, Status> {
        let items = request.into_inner().items;
        let mut results = Vec::with_capacity(items.len());
        for r in items {
            let req_in = MasteryUpdateIn {
                trace_id: r.trace_id,
                student_id_hash: r.student_id_hash,
                dag: from_proto_dag(r.dag)?,
                current_states: from_proto_states(r.current_states),
                modality: r.modality,
                normalized_score: r.normalized_score,
                occurred_epoch_sec: r.occurred_epoch_sec,
                attributions: r
                    .attributions
                    .into_iter()
                    .map(|a| AttributionIn {
                        concept_id: a.concept_id,
                        weight: a.weight,
                    })
                    .collect(),
            };
            results.push(to_proto_updated(compute_mastery_update(&req_in)));
        }
        Ok(Response::new(BatchMasteryResponse { results }))
    }

    async fn replay_student_history(
        &self,
        request: Request<ReplayRequest>,
    ) -> Result<Response<StudentStateSnapshot>, Status> {
        let r = request.into_inner();
        let req_in = ReplayIn {
            trace_id: r.trace_id,
            student_id_hash: r.student_id_hash,
            dag: from_proto_dag(r.dag)?,
            initial_priors: from_proto_states(r.initial_priors),
            events: r
                .events
                .into_iter()
                .map(|e| HistoricalEventIn {
                    event_id: e.event_id,
                    modality: e.modality,
                    normalized_score: e.normalized_score,
                    occurred_epoch_sec: e.occurred_epoch_sec,
                    attributions: e
                        .attributions
                        .into_iter()
                        .map(|a| AttributionIn {
                            concept_id: a.concept_id,
                            weight: a.weight,
                        })
                        .collect(),
                })
                .collect(),
            until_epoch_sec: r.until_epoch_sec,
        };
        let out = replay_student_history(&req_in);
        let proto_out = to_proto_updated(out);
        Ok(Response::new(StudentStateSnapshot {
            states: proto_out.updated_states,
            overall_progress_pct: proto_out.overall_progress_pct,
            duration_us: proto_out.duration_us,
        }))
    }

    async fn get_remediation_path(
        &self,
        request: Request<RemediationPathRequest>,
    ) -> Result<Response<RemediationPathResponse>, Status> {
        let r = request.into_inner();
        let out = get_remediation_path(&RemediationIn {
            trace_id: r.trace_id,
            dag: from_proto_dag(r.dag)?,
            current_states: from_proto_states(r.current_states),
            target_concept_id: r.target_concept_id,
        });
        Ok(Response::new(RemediationPathResponse {
            ordered_concept_ids: out.ordered_concept_ids,
            root_blocker_concept_id: out.root_blocker_concept_id.unwrap_or_default(),
            target_prereq_readiness: out.target_prereq_readiness,
        }))
    }
}
