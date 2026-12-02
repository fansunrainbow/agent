from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from threading import Lock, Thread
from time import perf_counter
from typing import Any, Callable, Iterable
from uuid import uuid4

from benchmark.evaluators import GuardrailEvaluator, SemanticEvaluator
from benchmark.final_real_db_runner import FinalRealDBBenchmarkRunner, rows_as_dicts, unordered_equal, value_equal
from benchmark.loader import load_cases
from database import DatabaseConfig, MySQLReadOnlyConnection, create_readonly_connection
from scripts.prepare_real_db_gold_draft import CASES
from scripts.review_real_db_gold import validate_gold_sql


logger = logging.getLogger(__name__)


def pass_rate(checks: Iterable[bool]) -> dict[str, int | float | None]:
    outcomes = list(checks)
    passed = sum(outcomes)
    return {"passed": passed, "total": len(outcomes), "rate": passed / len(outcomes) if outcomes else None}


class LiveBenchmark:
    def __init__(
        self, report_path: Path, runner_factory: Callable[[MySQLReadOnlyConnection], FinalRealDBBenchmarkRunner],
    ) -> None:
        self.report_path = report_path
        self.runner_factory = runner_factory
        self._lock = Lock()
        self._run = {"status": "idle", "run_id": None, "completed": 0, "total": len(CASES)}
        try:
            self._latest = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._latest = None

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {**self._run, "latest": self._latest}

    def start(self) -> dict[str, Any]:
        with self._lock:
            if self._run["status"] != "running":
                run_id = uuid4().hex
                self._run = {"status": "running", "run_id": run_id, "completed": 0, "total": len(CASES)}
                worker = Thread(target=self._run_benchmark, args=(run_id,), daemon=True, name="live-benchmark")
                try:
                    worker.start()
                except RuntimeError:
                    self._run.update(status="failed", message="无法启动评测，请重试。")
            return {**self._run, "latest": self._latest}

    def _run_benchmark(self, run_id: str) -> None:
        started = perf_counter()
        try:
            results, specialties = self._measure()
            correct = sum(row["final_correct"] for row in results)
            report = {
                "run_id": run_id,
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "duration_ms": round((perf_counter() - started) * 1000),
                "correct_cases": correct,
                "total_cases": len(CASES),
                "accuracy": correct / len(CASES),
                "specialties": {
                    **specialties,
                    "sql_dry_run": pass_rate(row.get("guardrail_status") == "PASS" for row in results),
                    "end_to_end": pass_rate(row.get("sql_execution_success") is True for row in results),
                },
                "failures": [
                    {"case_id": row["case_id"], "query": row["query"], "failure_type": row["failure_type"]}
                    for row in results if not row["final_correct"]
                ],
            }
            self.report_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.report_path.with_name(f"{run_id}.tmp")
            try:
                temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                temporary.replace(self.report_path)
            finally:
                temporary.unlink(missing_ok=True)
        except Exception:
            logger.exception("Live real database benchmark failed")
            with self._lock:
                self._run.update(status="failed", message="本轮评测未完成，请检查只读数据库连接或参考查询后重试。")
        else:
            with self._lock:
                self._latest = report
                self._run.update(status="completed", completed=len(CASES))

    def _measure(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        config = DatabaseConfig.from_env()
        connection = create_readonly_connection(config)
        try:
            if not connection.capability_check().readonly_verified:
                raise PermissionError("Benchmark requires a verified read-only connection.")
            connection.set_session(readonly=True)
            connection.set_statement_timeout(config.query_timeout)
            with connection.raw_connection.cursor() as cursor:
                cursor.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
                runner: FinalRealDBBenchmarkRunner = self.runner_factory(connection)
                results = []
                samples = {}
                for case in CASES:
                    sql = case["gold_sql"]
                    validate_gold_sql(sql)
                    cursor.execute(sql)
                    columns = [column[0] for column in cursor.description]
                    rows = rows_as_dicts(cursor.fetchall(), columns)
                    if case["expected_result_type"] == "scalar":
                        if len(rows) != 1 or len(columns) != 1:
                            raise ValueError(f"Reference scalar shape mismatch for {case['case_id']}")
                        expected = rows[0][columns[0]]
                    else:
                        expected = rows
                    prepared = {**case, "gold_result": expected}
                    result = runner.run([prepared])[0]
                    results.append(result)
                    samples.setdefault(case["expected_result_type"], (prepared, result))
                    with self._lock:
                        self._run["completed"] = len(results)
                return results, self._measure_specialties(runner, samples)
        finally:
            connection.close()

    def _measure_specialties(self, runner: FinalRealDBBenchmarkRunner, samples: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._run["phase"] = "specialties"
        semantic = SemanticEvaluator(runner.agent)
        guardrail = GuardrailEvaluator()
        stable = []
        for kind, (case, original) in samples.items():
            repeated = runner.run([case, case])
            equal = value_equal if kind in {"scalar", "ranking"} else unordered_equal
            stable.append(original["sql_execution_success"] and all(
                result["sql_execution_success"] and equal(result["actual_result"], original["actual_result"], 0, 0)
                for result in repeated
            ))
        return {
            "semantic": pass_rate(semantic.evaluate(case).passed for case in load_cases("semantic")),
            "guardrail": pass_rate(guardrail.evaluate(case).passed for case in load_cases("guardrail")),
            "stability": pass_rate(stable),
        }
