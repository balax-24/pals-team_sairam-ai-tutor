"""Live end-to-end verification across Rust HTTP (:8011), FastAPI (:8010), AI Agents (:8012), and Next.js (:3000)."""
import statistics
import time
import httpx


def main():
    # 1. Verify Rust knowledge-engine-rs directly
    r_rust = httpx.get("http://127.0.0.1:8011/health", timeout=5.0)
    r_rust.raise_for_status()
    assert r_rust.json()["plugin_id"] == "pa-bkt-rust-v1"
    print("[OK] Rust knowledge-engine-rs health:", r_rust.json())

    # 2. Verify FastAPI health & seeded courses
    r_api = httpx.get("http://127.0.0.1:8010/health/ready", timeout=5.0)
    r_api.raise_for_status()
    print("[OK] FastAPI profile-api-py ready:", r_api.json())

    # 3. Verify <50ms p95 ContextBundle latency (warm cache, keep-alive) across 50 requests
    latencies_ms = []
    with httpx.Client(timeout=5.0) as client:
        # Warm cache once
        client.get("http://127.0.0.1:8010/api/v1/students/STU-2026-042/context-bundle?course_id=CS301_WAD&view=tutor").raise_for_status()
        for _ in range(50):
            t0 = time.perf_counter()
            res = client.get("http://127.0.0.1:8010/api/v1/students/STU-2026-042/context-bundle?course_id=CS301_WAD&view=tutor")
            res.raise_for_status()
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
    p95 = sorted(latencies_ms)[int(0.95 * len(latencies_ms)) - 1]
    print(f"[OK] ContextBundle 50-req p95 latency: {p95:.2f} ms (SLA < 50 ms)")
    assert p95 < 50.0, f"p95 exceeded 50ms: {p95:.2f}ms"

    # 4. Verify AI Agents MCP concept search & grounded journey brief
    r_ag = httpx.get("http://127.0.0.1:8012/health", timeout=5.0)
    r_ag.raise_for_status()
    r_brief = httpx.post("http://127.0.0.1:8012/agents/journey-brief", json={"student_id": "STU-2026-042", "course_id": "CS301_WAD"}, timeout=5.0)
    r_brief.raise_for_status()
    brief = r_brief.json()
    assert len(brief["bullets"]) == 3
    print("[OK] AI Agent grounded brief:", brief["bullets"])

    # 5. Verify Next.js routes return HTTP 200
    for route in ["/", "/onboarding", "/onboarding/diagnostic", "/students/STU-2026-042", "/courses/CS301_WAD/dag", "/agents/approvals", "/integration/playground", "/telemetry"]:
        r_ui = httpx.get(f"http://127.0.0.1:3000{route}", timeout=5.0)
        assert r_ui.status_code == 200, f"UI route {route} returned {r_ui.status_code}"
    print("[OK] All 8 Next.js Portal routes returned HTTP 200!")


if __name__ == "__main__":
    main()
