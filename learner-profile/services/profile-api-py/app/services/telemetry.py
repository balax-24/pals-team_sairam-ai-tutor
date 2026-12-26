import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from app.config import settings


def hash_student_id(student_id: str) -> str:
    return hashlib.sha256(f"{settings.student_hash_salt}:{student_id}".encode("utf-8")).hexdigest()


class TelemetryLogger:
    """Structured OTel JSON logger storing local queryable traces + optional ClickHouse sink."""

    def __init__(self) -> None:
        self._path = Path(settings.otel_logs_file)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._ring: list[dict] = []

    def emit(
        self,
        *,
        level: str,
        service: str,
        trace_id: str,
        event_name: str,
        duration_us: int = 0,
        student_id: str | None = None,
        course_id: str = "",
        plugin_id: str = "pa-bkt-rust-v1",
        snapshot_uri: str = "",
        detail: str = "",
    ) -> dict:
        rec = {
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "level": level,
            "service": service,
            "trace_id": trace_id,
            "student_id_hash": hash_student_id(student_id) if student_id else "",
            "course_id": course_id,
            "plugin_id": plugin_id,
            "event_name": event_name,
            "duration_us": int(duration_us),
            "snapshot_uri": snapshot_uri,
            "detail": detail,
        }
        self._ring.append(rec)
        if len(self._ring) > 500:
            self._ring = self._ring[-500:]
        with self._path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        if settings.clickhouse_http_url:
            try:
                import urllib.request
                ch_row = json.dumps({
                    "timestamp": rec["timestamp"].replace("T", " ").replace("Z", ""),
                    "level": rec["level"],
                    "service": rec["service"],
                    "trace_id": rec["trace_id"],
                    "student_id_hash": rec["student_id_hash"],
                    "course_id": rec["course_id"],
                    "plugin_id": rec["plugin_id"],
                    "event_name": rec["event_name"],
                    "duration_us": rec["duration_us"],
                    "snapshot_uri": rec["snapshot_uri"],
                    "detail": rec["detail"],
                })
                headers = {"Content-Type": "application/json"}
                if settings.clickhouse_user:
                    headers["X-ClickHouse-User"] = settings.clickhouse_user
                if settings.clickhouse_password:
                    headers["X-ClickHouse-Key"] = settings.clickhouse_password
                req = urllib.request.Request(
                    f"{settings.clickhouse_http_url}/?query=INSERT%20INTO%20otel_logs%20FORMAT%20JSONEachRow",
                    data=(ch_row + "\n").encode("utf-8"),
                    headers=headers,
                    method="POST",
                )
                urllib.request.urlopen(req, timeout=0.5).read()
            except Exception:
                pass
        return rec

    def emit_cohort_olap(self, rows: list[dict]) -> None:
        """Write cohort mastery snapshots into ClickHouse cohort_mastery_olap if configured."""
        if not settings.clickhouse_http_url or not rows:
            return
        try:
            import urllib.request
            lines = "\n".join(json.dumps(r) for r in rows) + "\n"
            headers = {"Content-Type": "application/json"}
            if settings.clickhouse_user:
                headers["X-ClickHouse-User"] = settings.clickhouse_user
            if settings.clickhouse_password:
                headers["X-ClickHouse-Key"] = settings.clickhouse_password
            req = urllib.request.Request(
                f"{settings.clickhouse_http_url}/?query=INSERT%20INTO%20cohort_mastery_olap%20FORMAT%20JSONEachRow",
                data=lines.encode("utf-8"),
                headers=headers,
                method="POST",
            )
            urllib.request.urlopen(req, timeout=0.6).read()
        except Exception:
            pass

    def query(self, trace_id: str | None = None, limit: int = 50) -> list[dict]:
        rows = self._ring
        if not rows and self._path.exists():
            rows = [json.loads(line) for line in self._path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if trace_id:
            rows = [r for r in rows if r.get("trace_id") == trace_id]
        return list(reversed(rows[-limit:]))


telemetry = TelemetryLogger()
