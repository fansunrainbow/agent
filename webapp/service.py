from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import date
from functools import lru_cache
import json
import os
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import uuid4

from sqlalchemy.exc import SQLAlchemyError

from agent.orchestrator import AgentOrchestrator
from agent.llm import StructuredLLMProvider
from agent.llm.config import load_llm_provider
from agent.services.metadata_store import MetadataStore
from benchmark.final_real_db_runner import FinalRealDBBenchmarkRunner
from database import DatabaseConfig, create_readonly_connection
from database.privacy import safe_records
from guardrail.catalog import MetadataCatalog
from guardrail.execution_manager import ExecutionManager
from guardrail.sql_generator import SQLGenerationError, SQLGenerator
from marketing.tools import MarketingTools
from .chat_history import ChatHistory
from .live_benchmark import LiveBenchmark
from .profile_metrics import ProfileMetrics


ROOT = Path(__file__).resolve().parents[1]
GEOGRAPHIC_FIELDS = {"city": "city_name", "province": "prov_name"}


@lru_cache(maxsize=8)
def _mysql_dimension_values(config: DatabaseConfig, field: str) -> tuple[str, ...]:
    connection = create_readonly_connection(config)
    try:
        if not connection.capability_check().readonly_verified:
            return ()
        connection.set_statement_timeout(config.query_timeout)
        cursor = connection.cursor()
        cursor.execute(f"SELECT DISTINCT `{field}` FROM ads_cust_info_d WHERE `{field}` IS NOT NULL")
        return tuple(sorted(str(row[0]) for row in cursor.fetchall() if row[0]))
    finally:
        connection.close()


def _load_geographic_values(dimension_id: str) -> tuple[str, ...]:
    field = GEOGRAPHIC_FIELDS.get(dimension_id)
    if not field or not all(os.getenv(key) for key in ("DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD")):
        return ()
    try:
        return _mysql_dimension_values(DatabaseConfig.from_env(), field)
    except (OSError, RuntimeError, SQLAlchemyError, ValueError):
        return ()


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if is_dataclass(value):
        return asdict(value)
    return value


class ApplicationService:
    """Thin application façade. It orchestrates existing services and stores display state."""

    def __init__(self, history_path: Path | None = None, *, provider: StructuredLLMProvider | None = None) -> None:
        store = MetadataStore(dimension_loader=_load_geographic_values)
        self.agent = AgentOrchestrator(provider=provider, store=store)
        self.generator = SQLGenerator(MetadataCatalog(store=store))
        self.execution = ExecutionManager()
        self.marketing = MarketingTools()
        self.profile_metrics = ProfileMetrics(self.generator, self.execution, self.marketing.feature_builder)
        self.conversations: dict[str, list[dict[str, Any]]] = {}
        self.chat_history = ChatHistory(history_path) if history_path is not None else None
        self.queries: dict[str, dict[str, Any]] = {}
        self.artifacts: dict[str, Any] = {}
        self.execution_results: dict[str, Any] = {}
        self.customer_analyses: dict[str, dict[str, Any]] = {}

    @staticmethod
    def database_mode() -> str:
        if not all(os.getenv(key) for key in ("DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD")):
            return "DEMO / DRY RUN"
        try:
            connection = create_readonly_connection(DatabaseConfig.from_env())
            try:
                return "REAL_DB" if connection.capability_check().readonly_verified else "DEMO / DRY RUN"
            finally:
                connection.close()
        except Exception:
            return "DEMO / DRY RUN"

    def get_conversation(self, conversation_id: str) -> list[dict[str, Any]]:
        if conversation_id in self.conversations:
            return self.conversations[conversation_id]
        return self.chat_history.read(conversation_id) if self.chat_history else []

    def chat(
        self, message: str, conversation_id: str | None = None, execute: bool = False, *,
        save_history: bool = False, use_model: bool = True,
    ) -> dict[str, Any]:
        previous_id = conversation_id
        conversation_id = conversation_id or uuid4().hex
        history = self.get_conversation(conversation_id) if previous_id else []
        prior = next((item for item in reversed(history) if item.get("query_plan")), None)
        context = {"previous_plan": prior["query_plan"], "parent_plan_id": prior["query_id"]} if prior else None
        started = perf_counter()
        state = self.agent.run(message, context, use_model=use_model)
        response: dict[str, Any] = {
            "conversation_id": conversation_id, "query_id": state.query_id,
            "mode": self.database_mode(), "status": state.status.value,
            "message": self._assistant_message(state), "query_plan": state.query_plan,
            "trace": [_jsonable(item) for item in state.trace],
            "latency": {"plan_ms": state.latency_ms},
            "sql": None, "params": {}, "guardrail": None, "explain": None,
            "result": None, "result_validation": None,
        }
        if state.status.value == "ready":
            compile_started = perf_counter()
            try:
                artifact = self.generator.generate(state.query_id, state.query_plan, state.validation_result)
                self.artifacts[state.query_id] = artifact
                response["latency"]["compile_ms"] = round((perf_counter() - compile_started) * 1000, 3)
                response["sql"], response["params"] = artifact.sql, artifact.params
                if execute:
                    if self.database_mode() != "REAL_DB":
                        response.update(status="db_unavailable", message="未配置真实数据库；已安全停留在 Dry Run。")
                    else:
                        connection = create_readonly_connection(DatabaseConfig.from_env())
                        capability = connection.capability_check()
                        response["database_capability"] = capability.to_dict()
                        if not capability.readonly_verified:
                            response.update(status="guardrail_blocked", message="数据库账号未通过只读权限检查。")
                        else:
                            executed = self.execution.execute(artifact, connection)
                            self.execution_results[state.query_id] = executed
                            response.update(
                                status=executed.status, result=safe_records(executed.rows, executed.columns),
                                guardrail=executed.trace.validation, explain=executed.trace.explain_summary,
                                result_validation=executed.trace.result_validation,
                            )
                            error = executed.trace.error or {}
                            if error.get("code") == "DB_EXPLAIN_COST_EXCEEDED":
                                response.update(
                                    message="查询预计扫描行数超过安全上限，已停止执行。",
                                    execution_error=error,
                                )
                            response["latency"].update(executed.trace.latency_breakdown_ms)
                        connection.close()
                else:
                    checked = self.execution.dry_run(artifact)
                    response["guardrail"] = checked.trace.validation
            except SQLGenerationError as exc:
                response.update(status="guardrail_blocked", message=str(exc), guardrail={"allowed": False, "code": exc.code, "evidence": exc.evidence})
        issues = (response.get("guardrail") or {}).get("issues", [])
        if any(issue.get("code") == "FACT_TIME_FILTER_REQUIRED" for issue in issues):
            question = "这项查询需要明确的持仓或交易时间。请补充截至日期、日期范围、月份或季度。"
            plan = response["query_plan"]
            response.update(status="needs_clarification", message=question, sql=None, params={}, query_plan={
                **plan, "status": "needs_clarification",
                "ambiguities": [*plan["ambiguities"], {"term": "统计时间", "type": "time", "question": question}],
            })
        response["latency"]["end_to_end_ms"] = round((perf_counter() - started) * 1000, 3)
        if save_history and self.chat_history:
            self.chat_history.append(conversation_id, message, response)
        history.append({"role": "user", "message": message})
        history.append({"role": "assistant", **response})
        self.conversations[conversation_id] = history
        self.queries[state.query_id] = response
        return response

    def customer_analysis(
        self, customer_id: str, *, start_date: date | None = None, end_date: date | None = None,
    ) -> dict[str, Any]:
        earliest, latest = self.profile_metrics.available_period()
        if (start_date is None) != (end_date is None):
            return {"status": "invalid_date_range", "message": "请选择统计开始和结束日期。"}
        start, end = start_date or earliest, end_date or latest
        if not earliest <= start <= end <= latest:
            return {
                "status": "invalid_date_range",
                "message": f"请选择 {earliest} 至 {latest} 之间的日期，开始日期不能晚于结束日期。",
            }
        default_period = (start, end) == (earliest, latest)
        if default_period and customer_id in self.customer_analyses:
            return self.customer_analyses[customer_id]
        if self.database_mode() != "REAL_DB":
            return {"status": "db_unavailable", "mode": self.database_mode(), "customer_id": customer_id, "message": "真实数据库未连接；不使用演示数据替代。"}
        question = f"查询客户{customer_id}的年龄、性别、客户等级、客户状态、客户类型、城市和省份"
        response = self.chat(question, execute=True, use_model=False)
        if response.get("status") != "success":
            return {"status": "query_failed", "mode": response.get("mode"), "customer_id": customer_id, "message": response.get("message"), "query": response}
        query_id = response["query_id"]
        artifact, result = self.artifacts.get(query_id), self.execution_results.get(query_id)
        if artifact is None or result is None:
            return {"status": "query_failed", "mode": response.get("mode"), "customer_id": customer_id, "message": "安全结果或 SQL Artifact 缺失。"}
        features = self.marketing.build_customer_profile(result, artifact)
        feature = next((item for item in features if item.customer_id == customer_id), None)
        if feature is None:
            return {"status": "not_found", "mode": response.get("mode"), "customer_id": customer_id, "message": "真实数据库中没有该客户安全结果。"}
        connection = create_readonly_connection(DatabaseConfig.from_env())
        try:
            if not connection.capability_check().readonly_verified:
                return {"status": "db_unavailable", "mode": "DEMO / DRY RUN", "message": "数据库账号未通过只读权限检查。"}
            self.profile_metrics.collect(feature, artifact.query_plan, connection, start, end)
        finally:
            connection.close()
        analysis = self.marketing.analysis_service.analyze_customer(feature)
        payload = {"status": "success", "mode": response.get("mode"), "query_id": query_id,
                   "profile_warnings": feature.warnings, **analysis}
        if default_period and not feature.warnings:
            self.customer_analyses[customer_id] = payload
        return payload

    @staticmethod
    def _assistant_message(state: Any) -> str:
        if state.status.value == "ready":
            return "查询计划已生成并通过语义校验。"
        if state.clarification and state.clarification.questions:
            return state.clarification.questions[0].question
        if state.status.value == "unsupported":
            return "该请求超出当前受控数据与规则范围。"
        return "需要补充信息后才能安全执行。"

    def benchmark_summary(self) -> dict[str, Any]:
        frozen_path = ROOT / "benchmark" / "reports" / "stage8_6_frozen" / "benchmark_report.json"
        real_path = ROOT / "benchmark" / "reports" / "real_db_final" / "real_db_benchmark_report.json"
        frozen = json.loads(frozen_path.read_text(encoding="utf-8")) if frozen_path.exists() else {}
        real = json.loads(real_path.read_text(encoding="utf-8")) if real_path.exists() else None
        return {
            "frozen": frozen,
            "headline": {
                "raw_frozen": 76.11, "adjudicated": 91.15, "semantic_raw": 83.33,
                "generalization_f1": 87.27, "sql_dry_run": 93.33, "multi_turn": 80.0,
                "end_to_end_dry_run": 85.0, "hallucination_handling": 100.0,
                "guardrail": 100.0, "stability": 100.0,
            },
            "evolution": {
                "labels": ["Initial", "Stage 8.2", "Stage 8.3", "Stage 8.4", "Stage 8.5", "Stage 8.6"],
                "semantic": [26.67, 83.33, 83.33, 83.33, 83.33, 83.33],
                "sql": [53.33, 53.33, 53.33, 93.33, 93.33, 93.33],
                "multi_turn": [50.0, 50.0, 50.0, 50.0, 80.0, 80.0],
                "hallucination": [90.0, 100.0, 100.0, 100.0, 100.0, 100.0],
            },
            "real_db": real,
            "real_db_status": "MEASURED" if real else "NOT_MEASURED",
        }


def create_live_benchmark_runner(connection):
    store = MetadataStore(dimension_loader=_load_geographic_values)
    return FinalRealDBBenchmarkRunner(
        connection, agent=AgentOrchestrator(store=store), generator=SQLGenerator(MetadataCatalog(store=store)),
    )


service = ApplicationService(history_path=ROOT / "chat_history.sqlite", provider=load_llm_provider())
live_benchmark = LiveBenchmark(ROOT / "benchmark" / "reports" / "live" / "summary.json", create_live_benchmark_runner)
