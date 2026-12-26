use axum::{routing::{get, post}, Json, Router};
use clap::Parser;
use knowledge_engine_rs::ast_binder::{analyze_code_ast, AstAnalyzeIn};
use knowledge_engine_rs::boed::{select_next_adaptive_probe, BoedIn};
use knowledge_engine_rs::causal::{compute_causal_counterfactual, CausalCounterfactualIn};
use knowledge_engine_rs::clt_kalman::{estimate_cognitive_load, CltKalmanIn};
use knowledge_engine_rs::conformal::{compute_conformal_bounds, ConformalIn};
use knowledge_engine_rs::dag::validate_dag;
use knowledge_engine_rs::dkt_neural::{infer_disentangled_dkt, DktDisentangleIn};
use knowledge_engine_rs::grpc::proto::knowledge_engine_server::KnowledgeEngineServer;
use knowledge_engine_rs::grpc::KnowledgeEngineService;
use knowledge_engine_rs::pabkt::{
    compute_mastery_update, compute_retention_forecast, get_remediation_path,
    simulate_learning_path,
};
use knowledge_engine_rs::replay::replay_student_history;
use knowledge_engine_rs::twin_sim::{run_cohort_twin_simulation, TwinSimIn};
use knowledge_engine_rs::types::{
    DagSpec, MasteryUpdateIn, RemediationIn, ReplayIn, RetentionForecastIn, SimulatePathIn,
};
use knowledge_engine_rs::zkp_passport::{
    generate_zkp_passport, verify_zkp_passport, ZkpClaimInput, ZkpSkillPassport,
};
use std::fs;
use std::net::SocketAddr;
use tonic::transport::Server;

#[derive(Parser, Debug)]
#[command(name = "knowledge-engine-rs")]
struct Cli {
    /// Optional path to frozen ReplayIn JSON snapshot for 1-command deterministic replay
    #[arg(long)]
    replay_snapshot: Option<String>,

    /// Optional cutoff epoch seconds for deterministic replay
    #[arg(long)]
    until: Option<i64>,
}

async fn health() -> Json<serde_json::Value> {
    Json(serde_json::json!({
        "status": "ok",
        "service": "knowledge-engine-rs",
        "plugin_id": "pa-bkt-rust-v1"
    }))
}

async fn http_validate_dag(Json(payload): Json<DagSpec>) -> Json<serde_json::Value> {
    let out = validate_dag(&payload);
    Json(serde_json::to_value(out).unwrap())
}

async fn http_mastery_update(Json(payload): Json<MasteryUpdateIn>) -> Json<serde_json::Value> {
    let out = compute_mastery_update(&payload);
    Json(serde_json::to_value(out).unwrap())
}

async fn http_replay(Json(payload): Json<ReplayIn>) -> Json<serde_json::Value> {
    let out = replay_student_history(&payload);
    Json(serde_json::to_value(out).unwrap())
}

async fn http_remediation(Json(payload): Json<RemediationIn>) -> Json<serde_json::Value> {
    let out = get_remediation_path(&payload);
    Json(serde_json::to_value(out).unwrap())
}

async fn http_retention_forecast(
    Json(payload): Json<RetentionForecastIn>,
) -> Json<serde_json::Value> {
    let out = compute_retention_forecast(&payload);
    Json(serde_json::to_value(out).unwrap())
}

async fn http_simulate_path(Json(payload): Json<SimulatePathIn>) -> Json<serde_json::Value> {
    let out = simulate_learning_path(&payload);
    Json(serde_json::to_value(out).unwrap())
}

async fn http_causal_counterfactual(
    Json(payload): Json<CausalCounterfactualIn>,
) -> Json<serde_json::Value> {
    Json(serde_json::to_value(compute_causal_counterfactual(&payload)).unwrap())
}

async fn http_boed_probe(Json(payload): Json<BoedIn>) -> Json<serde_json::Value> {
    Json(serde_json::to_value(select_next_adaptive_probe(&payload)).unwrap())
}

async fn http_dkt_infer(Json(payload): Json<DktDisentangleIn>) -> Json<serde_json::Value> {
    Json(serde_json::to_value(infer_disentangled_dkt(&payload)).unwrap())
}

async fn http_conformal_bounds(Json(payload): Json<ConformalIn>) -> Json<serde_json::Value> {
    Json(serde_json::to_value(compute_conformal_bounds(&payload)).unwrap())
}

async fn http_ast_analyze(Json(payload): Json<AstAnalyzeIn>) -> Json<serde_json::Value> {
    Json(serde_json::to_value(analyze_code_ast(&payload)).unwrap())
}

async fn http_twin_sim(Json(payload): Json<TwinSimIn>) -> Json<serde_json::Value> {
    Json(serde_json::to_value(run_cohort_twin_simulation(&payload)).unwrap())
}

async fn http_zkp_generate(Json(payload): Json<ZkpClaimInput>) -> Json<serde_json::Value> {
    Json(serde_json::to_value(generate_zkp_passport(&payload)).unwrap())
}

async fn http_zkp_verify(Json(payload): Json<ZkpSkillPassport>) -> Json<serde_json::Value> {
    let valid = verify_zkp_passport(&payload);
    Json(serde_json::json!({
        "valid": valid,
        "version": payload.version,
        "course_id": payload.course_id,
        "threshold": payload.threshold
    }))
}

async fn http_clt_estimate(Json(payload): Json<CltKalmanIn>) -> Json<serde_json::Value> {
    Json(serde_json::to_value(estimate_cognitive_load(&payload)).unwrap())
}

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let cli = Cli::parse();

    if let Some(path) = cli.replay_snapshot {
        let raw = fs::read_to_string(&path)?;
        let mut req: ReplayIn = serde_json::from_str(&raw)?;
        if let Some(u) = cli.until {
            req.until_epoch_sec = u;
        }
        let res = replay_student_history(&req);
        println!("{}", serde_json::to_string_pretty(&res)?);
        return Ok(());
    }

    tracing_subscriber::fmt().json().init();

    let grpc_addr: SocketAddr = std::env::var("GRPC_ADDR")
        .unwrap_or_else(|_| "0.0.0.0:50051".to_string())
        .parse()?;
    let http_addr: SocketAddr = std::env::var("HTTP_ADDR")
        .unwrap_or_else(|_| "0.0.0.0:8011".to_string())
        .parse()?;

    let app = Router::new()
        .route("/health", get(health))
        .route("/v1/dag/validate", post(http_validate_dag))
        .route("/v1/mastery/update", post(http_mastery_update))
        .route("/v1/mastery/replay", post(http_replay))
        .route("/v1/remediation-path", post(http_remediation))
        .route("/v1/retention-forecast", post(http_retention_forecast))
        .route("/v1/simulate-path", post(http_simulate_path))
        .route("/v1/causal/counterfactual", post(http_causal_counterfactual))
        .route("/v1/boed/next-probe", post(http_boed_probe))
        .route("/v1/dkt/infer", post(http_dkt_infer))
        .route("/v1/conformal/bounds", post(http_conformal_bounds))
        .route("/v1/ast/analyze", post(http_ast_analyze))
        .route("/v1/twin-sim/run", post(http_twin_sim))
        .route("/v1/zkp/generate", post(http_zkp_generate))
        .route("/v1/zkp/verify", post(http_zkp_verify))
        .route("/v1/clt/estimate", post(http_clt_estimate));

    tracing::info!(%grpc_addr, %http_addr, "starting knowledge-engine-rs");

    let grpc_svc = KnowledgeEngineService;
    let grpc_fut = Server::builder()
        .add_service(KnowledgeEngineServer::new(grpc_svc))
        .serve(grpc_addr);

    let listener = tokio::net::TcpListener::bind(http_addr).await?;
    let http_fut = axum::serve(listener, app);

    tokio::try_join!(
        async { grpc_fut.await.map_err(|e| Box::new(e) as Box<dyn std::error::Error>) },
        async { http_fut.await.map_err(|e| Box::new(e) as Box<dyn std::error::Error>) }
    )?;

    Ok(())
}
