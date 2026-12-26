#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$HOME/.cargo/bin:$PATH"
PY_BIN="${PY_BIN:-/tmp/pals_t1_venv/bin}"

echo "Starting Rust knowledge-engine-rs (:50051 gRPC, :8011 HTTP)..."
if [ -x "$ROOT/services/knowledge-engine-rs/target/release/knowledge-engine-rs" ]; then
  "$ROOT/services/knowledge-engine-rs/target/release/knowledge-engine-rs" &
elif [ -x "$ROOT/services/knowledge-engine-rs/target/debug/knowledge-engine-rs" ]; then
  "$ROOT/services/knowledge-engine-rs/target/debug/knowledge-engine-rs" &
else
  (cd "$ROOT/services/knowledge-engine-rs" && cargo run --release) &
fi
RUST_PID=$!

echo "Starting FastAPI profile-api-py (:8010)..."
(cd "$ROOT/services/profile-api-py" && PYTHONPATH="$ROOT/services/profile-api-py" "$PY_BIN/uvicorn" app.main:app --host 0.0.0.0 --port 8010) &
API_PID=$!

echo "Starting AI Agents & MCP Server (:8012)..."
(cd "$ROOT/services/ai-agents-py" && PYTHONPATH="$ROOT/services/ai-agents-py" "$PY_BIN/uvicorn" app.main:app --host 0.0.0.0 --port 8012) &
AGENT_PID=$!

echo "Starting Next.js Portal (:3000)..."
(cd "$ROOT/services/learning-portal-ts" && npm run start) &
WEB_PID=$!

trap 'kill $RUST_PID $API_PID $AGENT_PID $WEB_PID 2>/dev/null || true' EXIT
wait
