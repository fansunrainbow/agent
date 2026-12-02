from __future__ import annotations

from datetime import date, datetime
import math
from typing import Any
from uuid import uuid4

from database import MySQLReadOnlyConnection
from guardrail.execution_manager import ExecutionManager
from guardrail.sql_generator import SQLGenerationError, SQLGenerator
from marketing.feature_builder import CustomerFeatureBuilder, FeatureBuildError
from marketing.models import CustomerFeature, FeatureValue
from scripts.validate_query_plan import validate_plan_data


_PERIOD_METRICS = (
    ("average_total_asset", "period_start_asset", "period_end_asset"),
    ("trade_amount", "trade_count", "stock_trade_amount", "fund_trade_amount"),
    ("total_inflow", "total_outflow", "net_inflow"),
)
_HOLDING_METRICS = (
    "holding_market_value", "stock_holding_value", "fund_holding_value",
    "bond_holding_value", "wealth_management_holding_value",
)
_ALLOCATION_METRICS = (
    "cash_asset_ratio", "stock_holding_ratio", "fund_holding_ratio",
    "bond_holding_ratio", "wealth_management_holding_ratio",
)


class ProfileMetrics:
    def __init__(self, generator: SQLGenerator, execution: ExecutionManager, builder: CustomerFeatureBuilder):
        self.generator = generator
        self.execution = execution
        self.builder = builder

    def available_period(self) -> tuple[date, date]:
        asset = self.generator.catalog.tables["dws_cust_aset_d"]["time"]
        return datetime.strptime(asset["min"], "%Y%m%d").date(), datetime.strptime(asset["max"], "%Y%m%d").date()

    def collect(
        self, feature: CustomerFeature, base_plan: dict[str, Any], connection: MySQLReadOnlyConnection,
        start: date, end: date,
    ) -> None:
        period = {"type": "date_range", "start": start.isoformat(), "end": end.isoformat()}
        snapshot = {"type": "absolute_date", "date": end.isoformat()}
        feature.metric_time_range = period
        batches = [
            *((metrics, period) for metrics in _PERIOD_METRICS),
            (("cash_asset", "total_asset"), snapshot),
            *(((metric,), snapshot) for metric in _HOLDING_METRICS),
        ]
        for metrics, time_range in batches:
            self._collect_batch(feature, base_plan, metrics, time_range, connection)

        self._derive(feature, "asset_change", ("period_end_asset", "period_start_asset"), lambda end, start: end - start)
        self._derive(feature, "asset_change_rate", ("asset_change", "period_start_asset"), self._divide)
        for metric in _ALLOCATION_METRICS:
            definition = self.generator.catalog.metrics[metric]
            self._derive(
                feature, metric, tuple(definition["derived_from"]), self._allocation_ratio,
                zero_absent_category=definition.get("null_policy") == "absent_category_is_zero_when_total_exists",
            )

    def _collect_batch(self, feature, base_plan, metrics, time_range, connection) -> None:
        plan = {
            **base_plan, "intent": "customer_selection", "dimensions": [], "metrics": list(metrics),
            "time_range": time_range, "limit": 1,
        }
        query_id = uuid4().hex
        try:
            validation = validate_plan_data(plan, self.generator.registries)
            artifact = self.generator.generate(query_id, plan, validation)
            executed = self.execution.execute(artifact, connection)
            rows = self.builder.build(executed, artifact)
        except (SQLGenerationError, FeatureBuildError) as error:
            feature.warnings.append({"metrics": list(metrics), "code": error.code, "query_id": query_id})
            return
        row = next((item for item in rows if item.customer_id == feature.customer_id), None)
        if row is None:
            feature.warnings.append({"metrics": list(metrics), "code": "CUSTOMER_RESULT_MISSING", "query_id": query_id})
            return
        feature.features.update(row.features)
        feature.source_metrics.extend(row.source_metrics)
        feature.trace.extend(row.trace)

    @staticmethod
    def _divide(numerator, denominator):
        return numerator / denominator if denominator else None

    @classmethod
    def _allocation_ratio(cls, numerator, denominator):
        ratio = cls._divide(numerator, denominator)
        return ratio if ratio is not None and 0 <= ratio <= 1 else None

    @staticmethod
    def _derive(feature, metric, dependencies, calculate, *, zero_absent_category=False) -> None:
        inputs = [feature.get(dependency) for dependency in dependencies]
        if any(item is None for item in inputs):
            return
        first = inputs[0]
        usable = all(item.usable and item.time_range == first.time_range for item in inputs)
        if zero_absent_category and first.missing_state == "no_record" and inputs[1].usable and first.time_range == inputs[1].time_range:
            value = calculate(0, inputs[1].value)
        else:
            value = calculate(*(item.value for item in inputs)) if usable else None
        if value is not None and not math.isfinite(value):
            value = None
        feature.features[metric] = FeatureValue(
            feature_id=metric, kind="metric", value=value, time_range=first.time_range,
            source="derived_from_stage6_safe_results", confidence=min(item.confidence for item in inputs),
            missing_state="no_record" if value is None else "zero" if value == 0 else "observed",
        )
        feature.source_metrics.append(metric)
        feature.trace.append({"stage": "profile_derived_metric", "metric": metric, "dependencies": list(dependencies)})
