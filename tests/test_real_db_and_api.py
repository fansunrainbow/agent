from __future__ import annotations

import json
import sys

import pytest
from pydantic import ValidationError

from database.config import DatabaseConfig
from database.mysql import MySQLReadOnlyConnection, _CursorAdapter
from agent.services.metadata_store import MetadataStore
from agent.services.query_text import normalize_query_text
from benchmark.final_real_db_runner import compare_result
from webapp.api import ChatRequest, health
from webapp import live_benchmark as benchmark_jobs
from webapp.service import ApplicationService
from scripts import run_web


def test_database_config_requires_environment(monkeypatch, tmp_path):
    for key in ("DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(RuntimeError, match="DB_HOST"):
        DatabaseConfig.from_env(tmp_path / ".env")


def test_database_config_masks_password():
    config = DatabaseConfig("localhost", 3306, "db", "reader", "secret")
    assert "secret" not in str(config.safe_summary())
    assert config.safe_summary()["password"] == "***"


def test_mysql_parameter_adapter_never_interpolates_values():
    assert _CursorAdapter._bind("SELECT * FROM t WHERE city=:p1 AND amount>:p2") == "SELECT * FROM t WHERE city=%(p1)s AND amount>%(p2)s"


class CapabilityCursor:
    def __init__(self, grants):
        self.grants = grants
        self.mode = None

    def execute(self, sql, params=None):
        self.mode = sql

    def fetchone(self):
        return (1,)

    def fetchall(self):
        return [(item,) for item in self.grants]


class CapabilityRaw:
    def __init__(self, grants):
        self.value = CapabilityCursor(grants)

    def cursor(self):
        return self.value


def _config():
    return DatabaseConfig("localhost", 3306, "agentic_marketing", "agent_readonly_user", "x")


def test_capability_accepts_select_only_grant():
    connection = MySQLReadOnlyConnection(CapabilityRaw(["GRANT SELECT ON `agentic_marketing`.* TO `agent_readonly_user`@`%`"]), _config())
    result = connection.capability_check()
    assert result.connected and result.select_allowed and result.readonly_verified


def test_capability_rejects_write_grant_without_probing_writes():
    raw = CapabilityRaw(["GRANT SELECT, UPDATE ON `agentic_marketing`.* TO `agent_readonly_user`@`%`"])
    result = MySQLReadOnlyConnection(raw, _config()).capability_check()
    assert not result.readonly_verified and result.forbidden_privileges == ["UPDATE"]
    assert raw.value.mode == "SHOW GRANTS FOR CURRENT_USER"


def test_api_contract_rejects_raw_sql():
    with pytest.raises(ValidationError):
        ChatRequest(message="南京客户有多少？", sql="DROP TABLE x")


def test_health_marks_dry_run_without_credentials(monkeypatch):
    for key in ("DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD"):
        monkeypatch.delenv(key, raising=False)
    payload = health()
    assert payload["mode"] == "DEMO / DRY RUN"
    assert payload["raw_sql_api"] is False


def test_health_marks_dry_run_when_database_is_unreachable(monkeypatch):
    for key, value in {"DB_HOST": "127.0.0.1", "DB_NAME": "db", "DB_USER": "reader", "DB_PASSWORD": "example"}.items():
        monkeypatch.setenv(key, value)

    def fail_connection(_config):
        raise OSError("database unavailable")

    monkeypatch.setattr("webapp.service.create_readonly_connection", fail_connection)
    assert health()["mode"] == "DEMO / DRY RUN"


def test_application_service_ready_chat_exposes_sql_and_params_separately(monkeypatch):
    monkeypatch.setattr(
        "webapp.service._load_geographic_values",
        lambda dimension: ("南京市",) if dimension == "city" else (),
    )
    value = ApplicationService().chat("南京客户有多少？")
    assert value["status"] == "ready"
    assert any(item["target"] == "city" and item["value"] == "南京" for item in value["query_plan"]["filters"])
    assert value["sql"] and value["params"]
    assert "南京" not in value["sql"]
    assert "南京市" in value["params"].values()


def test_application_service_does_not_drop_an_unresolved_customer_filter(monkeypatch):
    monkeypatch.setattr("webapp.service._load_geographic_values", lambda _: ())
    value = ApplicationService().chat("火星城客户有多少？")
    assert value["status"] in {"needs_clarification", "unsupported"}
    assert value["sql"] is None


def test_application_service_clarification_is_not_internal_error():
    value = ApplicationService().chat("筛选日均资产超过50万的客户。")
    assert value["status"] == "needs_clarification"
    assert value["message"]


def test_application_service_accepts_spaces_in_explicit_quarter():
    value = ApplicationService().chat("筛选 2026 年第一季度日均资产超过 50 万的客户。")
    assert value["status"] == "ready"
    assert value["query_plan"]["time_range"] == {"type": "quarter", "year": 2026, "quarter": 1}
    assert any(item["target"] == "average_total_asset" and item["value"] == 500000
               for item in value["query_plan"]["filters"])


def test_saved_chat_context_survives_service_restart(monkeypatch, tmp_path):
    monkeypatch.setattr(MetadataStore, "csv_rows", lambda *_: [])
    history_path = tmp_path / "chat.sqlite"
    question = "筛选2026年Q1日均资产超过50万的客户"
    first = ApplicationService(history_path).chat(question, save_history=True)
    conversation_id = first["conversation_id"]
    restarted = ApplicationService(history_path)
    history = restarted.get_conversation(conversation_id)
    assert history[0] == {"role": "user", "message": question}
    assert history[1]["query_id"] == first["query_id"]

    second = restarted.chat("改成Q2", conversation_id, save_history=True)
    assert second["status"] == "ready"
    assert second["query_plan"]["time_range"]["quarter"] == 2
    assert len(ApplicationService(history_path).get_conversation(conversation_id)) == 4


def test_replacing_city_preserves_customer_count(monkeypatch):
    monkeypatch.setattr(MetadataStore, "csv_rows", lambda *_: [])
    monkeypatch.setattr(
        "webapp.service._load_geographic_values",
        lambda dimension: ("南京市", "苏州市") if dimension == "city" else (),
    )
    service = ApplicationService()
    first = service.chat("南京客户有多少？")
    assert first["status"] == "ready"
    revised = service.chat("把城市改成苏州", first["conversation_id"])
    assert revised["status"] == "ready"
    assert revised["query_plan"]["context"]["operation"] == "refine"
    assert revised["query_plan"]["metrics"] == ["customer_count"]
    assert revised["query_plan"]["output"]["mode"] == "aggregate"
    assert "苏州市" in revised["params"].values()
    assert "南京市" not in revised["params"].values()
    unknown_city = service.chat("把城市改成火星城", first["conversation_id"])
    assert unknown_city["status"] == "needs_clarification"
    assert unknown_city["query_plan"]["metrics"] == ["customer_count"]
    assert unknown_city["sql"] is None


def test_grouped_city_counts_and_contextual_replacements(monkeypatch):
    monkeypatch.setattr(MetadataStore, "csv_rows", lambda *_: [])
    monkeypatch.setattr(
        "webapp.service._load_geographic_values",
        lambda dimension: ("南京市", "苏州市", "上海市") if dimension == "city" else (),
    )
    service = ApplicationService()
    grouped = service.chat("南京和苏州客户分别有多少？")
    assert grouped["status"] == "ready"
    assert grouped["query_plan"]["group_by"] == ["city"]
    assert "GROUP BY" in grouped["sql"]
    assert {"南京市", "苏州市"}.issubset(grouped["params"].values())

    for followup in ("把南京换成苏州", "把城市改成苏州，其他条件不变"):
        previous = service.chat("南京女性客户有多少？")
        amended = service.chat(followup, previous["conversation_id"])
        assert amended["status"] == "ready"
        assert amended["query_plan"]["metrics"] == ["customer_count"]
        assert {(f["target"], f["value"]) for f in amended["query_plan"]["filters"]} == {
            ("city", "苏州"), ("gender", "female"),
        }

    previous = service.chat("南京女性客户有多少？")
    mismatch = service.chat("把上海换成苏州", previous["conversation_id"])
    assert mismatch["status"] == "needs_clarification"
    assert mismatch["sql"] is None
    assert {f["target"]: f["value"] for f in mismatch["query_plan"]["filters"]}["city"] == "南京"


def test_city_unions_preserve_other_filters_and_groups_include_zeros(monkeypatch):
    from guardrail.result_normalizer import ResultNormalizer

    monkeypatch.setattr(MetadataStore, "csv_rows", lambda *_: [])
    monkeypatch.setattr(
        "webapp.service._load_geographic_values",
        lambda dimension: ("南京市", "苏州市", "无锡市") if dimension == "city" else (),
    )
    service = ApplicationService()
    for question in ("南京和苏州客户一共有多少？", "南京或苏州的女性客户有多少？"):
        response = service.chat(question)
        assert response["status"] == "ready"
        filters = {item["target"]: item for item in response["query_plan"]["filters"]}
        assert filters["city"]["operator"] == "in"
        assert set(filters["city"]["value"]) == {"南京", "苏州"}
        if "女性" in question:
            assert filters["gender"]["value"] == "female"

    for question, existing_row, expected_row in (
        ("南京和无锡的女性客户分别有多少？", ("南京市", 9), {"city": "无锡市", "customer_count": 0}),
        ("南京和苏州的钻石客户分别有多少？", ("苏州市", 30), {"city": "南京市", "customer_count": 0}),
    ):
        response = service.chat(question)
        assert response["status"] == "ready"
        assert response["query_plan"]["intent"] == "group_analysis"
        artifact = service.artifacts[response["query_id"]]
        rows = ResultNormalizer.normalize([existing_row], ["city", "customer_count"], artifact)
        assert expected_row in rows
        assert {"city": existing_row[0], "customer_count": existing_row[1]} in rows

    excluded = service.chat("排除休眠、销户后客户有多少？")
    assert excluded["status"] == "ready"
    assert {(item["operator"], item["value"]) for item in excluded["query_plan"]["filters"]} == {
        ("neq", "closed"), ("neq", "dormant_confirmed"),
    }


def test_paired_alternatives_exclusions_and_implicit_counts(monkeypatch):
    monkeypatch.setattr(MetadataStore, "csv_rows", lambda *_: [])
    monkeypatch.setattr("webapp.service._load_geographic_values",
                        lambda dimension: ("南京市", "苏州市") if dimension == "city" else ())
    service = ApplicationService()
    paired = service.chat("南京女性或苏州男性客户有多少？")
    assert paired["status"] == "ready"
    alternatives, = paired["query_plan"]["filters"]
    assert alternatives["logic"] == "or"
    assert all(branch["logic"] == "and" for branch in alternatives["conditions"])
    assert [{(item["target"], item["value"]) for item in branch["conditions"]} for branch in alternatives["conditions"]] == [
        {("city", "南京"), ("gender", "female")}, {("city", "苏州"), ("gender", "male")},
    ]

    excluded = service.chat("排除休眠或销户后客户有多少？")
    assert excluded["status"] == "ready"
    assert {(item["operator"], item["value"]) for item in excluded["query_plan"]["filters"]} == {
        ("neq", "closed"), ("neq", "dormant_confirmed"),
    }

    for question in ("南京和苏州的女性客户有多少？", "南京和苏州的女性客户合计多少？"):
        count = service.chat(question)
        assert count["status"] == "ready"
        assert count["query_plan"]["metrics"] == ["customer_count"]
        city = next(item for item in count["query_plan"]["filters"] if item["target"] == "city")
        assert city["operator"] == "in" and set(city["value"]) == {"南京", "苏州"}


def test_missing_holding_date_prompts_and_accepts_date_reply(monkeypatch):
    product = {"prdt_id": "9900269727", "prdt_name": "贵州茅台"}
    monkeypatch.setattr(MetadataStore, "csv_rows", lambda _, table: [product] if table == "dim_product" else [])
    service = ApplicationService()
    initial = service.chat("持有贵州茅台的客户有多少？")
    assert initial["status"] == "needs_clarification"
    assert initial["sql"] is None and initial["params"] == {}
    assert "截至日期" in initial["message"]
    revised = service.chat("2026年3月31日", initial["conversation_id"])
    assert revised["status"] == "ready"
    assert revised["query_plan"]["metrics"] == ["customer_count"]
    assert revised["query_plan"]["time_range"] == {"type": "absolute_date", "date": "2026-03-31"}


def test_quarter_clarification_accepts_year_as_a_separate_reply(monkeypatch):
    monkeypatch.setattr(MetadataStore, "csv_rows", lambda *_: [])
    service = ApplicationService()
    first = service.chat("筛选日均资产超过50万的客户。")
    conversation = first["conversation_id"]
    partial = service.chat("筛选Q1日均资产超过50万的客户。", conversation)
    assert partial["status"] == "needs_clarification"
    assert "已识别到 Q1" in partial["message"]
    assert "补充年份" in partial["message"]
    year_only = service.chat("2026年", conversation)
    combined = service.chat("2026年筛选Q1日均资产超过50万的客户。")
    for answer in (year_only, combined):
        assert answer["status"] == "ready"
        assert answer["query_plan"]["time_range"] == {"type": "quarter", "year": 2026, "quarter": 1}
        assert 500000 in answer["params"].values()
    assert year_only["params"] == combined["params"]


@pytest.mark.parametrize(("compact", "spaced"), [
    ("筛选2026年Q1南京日均资产超过50万的客户", "筛 选\u3000２０２６ Q １ 南 京 日 均 资 产 超 过 ５０ 万的客户"),
    ("筛选2026年3月日均资产大于50.5万的客户", "筛选\t2026 年 3 月 日均资产 大于 50 ． 5 万的客户"),
    ("筛选2026/1/1到3/31日均资产超过50万的客户", "筛选 2026 ／ 1 ／ 1 到 3 ／ 31 日均资产超过 50 万的客户"),
])
def test_typing_spacing_keeps_the_same_query_plan_and_parameters(monkeypatch, compact, spaced):
    monkeypatch.setattr(
        "webapp.service._load_geographic_values",
        lambda dimension: ("南京市",) if dimension == "city" else (),
    )
    service = ApplicationService()
    expected = service.chat(compact)
    actual = service.chat(spaced)
    assert expected["status"] == actual["status"] == "ready"
    assert expected["query_plan"] == actual["query_plan"]
    assert expected["sql"] == actual["sql"]
    assert expected["params"] == actual["params"]
    assert service.conversations[actual["conversation_id"]][0]["message"] == spaced


def test_query_normalization_preserves_distinct_english_and_number_tokens():
    assert normalize_query_text(" S&P  500，编号 123  456 ") == "S&P 500，编号123 456"


def test_explicit_customer_selection_starts_after_customer_count():
    service = ApplicationService()
    first = service.chat("客户有多少？")
    missing_time = service.chat("筛选日均资产超过50万的客户。", first["conversation_id"])
    assert missing_time["status"] == "needs_clarification"
    assert "季度" in missing_time["message"]
    value = service.chat("筛选 2026 年第一季度日均资产超过 50 万的客户。", first["conversation_id"])
    assert value["status"] == "ready"
    assert value["query_plan"]["intent"] == "customer_selection"
    assert value["query_plan"]["metrics"] == ["average_total_asset"]


def test_standalone_queries_do_not_inherit_previous_metric_city_or_year(monkeypatch):
    monkeypatch.setattr(MetadataStore, "csv_rows", lambda *_: [])
    monkeypatch.setattr("webapp.service._load_geographic_values", lambda dimension: ("南京市",) if dimension == "city" else ())
    service = ApplicationService()
    first = service.chat("2026年南京客户日均资产是多少")
    conversation = first["conversation_id"]
    assert first["query_plan"]["intent"] == "metric_query"
    assert "南京市" in first["params"].values()

    for amount in ("50w", "50万"):
        answer = service.chat(f"2026年Q1日均资产超过{amount}的客户", conversation)
        assert answer["status"] == "ready"
        assert answer["query_plan"]["intent"] == "customer_selection"
        assert answer["query_plan"]["context"]["operation"] == "new"
        assert [(item["target"], item["value"]) for item in answer["query_plan"]["filters"]] == [
            ("average_total_asset", 500000),
        ]
        assert answer["query_plan"]["time_range"]["quarter"] == 1

    missing_year = service.chat("筛选Q1日均资产超过50万的客户", conversation)
    assert missing_year["status"] == "needs_clarification"
    assert "补充年份" in missing_year["message"]


def test_customer_count_with_education_hierarchy_and_age_comparison(monkeypatch):
    monkeypatch.setattr(
        "webapp.service._load_geographic_values",
        lambda dimension: ("南京市",) if dimension == "city" else (),
    )
    service = ApplicationService()
    first = service.chat("南京客户有多少？")
    value = service.chat("学历本科及以上的男性客户，年龄大于50岁的有多少个", first["conversation_id"])

    assert value["status"] == "ready"
    assert value["query_plan"]["context"]["operation"] == "new"
    filters = {item["target"]: (item["operator"], item["value"]) for item in value["query_plan"]["filters"]}
    assert filters == {
        "gender": ("eq", "male"),
        "education": ("in", ["6000004", "6000003", "6000002"]),
        "age": ("gt", 50),
    }
    assert value["sql"]
    assert set(value["params"].values()) == {"5000002", "6000004", "6000003", "6000002", 50}

    alias = service.chat("学士及以上男性客户，年龄大于等于50岁的有多少个")
    assert alias["status"] == "ready"
    assert any(item["target"] == "education" and item["operator"] == "in" for item in alias["query_plan"]["filters"])
    assert any(item["target"] == "age" and item["operator"] == "gte" for item in alias["query_plan"]["filters"])


def test_age_bands_compile_as_parameterized_grouping(monkeypatch):
    monkeypatch.setattr(MetadataStore, "csv_rows", lambda *_: [])
    service = ApplicationService()
    query = "按客户年龄段看资产分布，以下规则：1、小于30\n2、大于等于30，小于50\n3、大于等于50，小于60\n4、大于等于60"
    value = service.chat(query)
    assert value["status"] == "ready"
    assert value["query_plan"]["group_by"] == ["age_group"]
    assert "CASE WHEN" in value["sql"] and "GROUP BY b.age_group" in value["sql"]
    assert "MAX(" in value["sql"]
    assert "60岁及以上" in value["params"].values()
    assert service.chat(query.replace("小于30", "小于25"))["status"] == "needs_clarification"


def test_holding_categories_filter_customers_before_aggregating_products(monkeypatch):
    monkeypatch.setattr(
        MetadataStore, "csv_rows",
        lambda _, table: [{"up_prdt_type_name": "股票"}] if table == "dim_product" else [],
    )
    value = ApplicationService().chat(
        "2026年Q1日均资产超过35万的客户，股票交易额超过12万，其持有的产品有哪些产品大类"
    )
    assert value["status"] == "ready"
    assert value["query_plan"]["metrics"] == ["holding_market_value"]
    assert {item["target"] for item in value["query_plan"]["filters"]} == {"average_total_asset", "stock_trade_amount"}
    assert "SELECT cohort.pty_id FROM cohort" in value["sql"]
    assert "GROUP BY p.up_prdt_type_name, p.prdt_type_name" in value["sql"]
    assert value["guardrail"]["allowed"]
    assert {350000, 120000, "20260331"} <= set(value["params"].values())


def test_benchmark_summary_does_not_invent_real_db_metrics():
    value = ApplicationService().benchmark_summary()
    assert value["real_db_status"] in {"MEASURED", "NOT_MEASURED"}
    if value["real_db_status"] == "NOT_MEASURED":
        assert value["real_db"] is None


def test_live_benchmark_keeps_the_last_completed_report_until_a_rerun_finishes(tmp_path, monkeypatch):
    scheduled = []

    class QueuedThread:
        def __init__(self, *, target, args, **kwargs):
            self.target, self.args = target, args

        def start(self):
            scheduled.append((self.target, self.args))

    monkeypatch.setattr(benchmark_jobs, "Thread", QueuedThread)
    monkeypatch.setattr(benchmark_jobs, "CASES", [{}, {}])
    path = tmp_path / "report.json"
    benchmark = benchmark_jobs.LiveBenchmark(path, None)
    passed = {"case_id": "A", "query": "客户有多少？", "final_correct": True,
              "guardrail_status": "PASS", "sql_execution_success": True}
    failed = {"case_id": "B", "query": "南京客户有多少？", "final_correct": False,
              "failure_type": "COST_BLOCK", "guardrail_status": "PASS", "sql_execution_success": False}
    monkeypatch.setattr(benchmark, "_measure", lambda: ([passed, failed], {}))

    first = benchmark.start()
    assert benchmark.start()["run_id"] == first["run_id"]
    assert len(scheduled) == 1
    target, args = scheduled.pop()
    target(*args)
    assert benchmark.snapshot()["latest"]["accuracy"] == 0.5
    specialties = benchmark.snapshot()["latest"]["specialties"]
    assert specialties["sql_dry_run"] == {"passed": 2, "total": 2, "rate": 1.0}
    assert specialties["end_to_end"] == {"passed": 1, "total": 2, "rate": 0.5}

    second = benchmark.start()
    assert second["run_id"] != first["run_id"]
    assert second["latest"]["run_id"] == first["run_id"]
    monkeypatch.setattr(benchmark, "_measure", lambda: ([passed, {**failed, "final_correct": True, "sql_execution_success": True}], {}))
    target, args = scheduled.pop()
    target(*args)
    latest = benchmark.snapshot()["latest"]
    assert latest["run_id"] == second["run_id"]
    assert latest["accuracy"] == 1.0
    assert latest["specialties"]["end_to_end"]["rate"] == 1.0
    assert benchmark_jobs.LiveBenchmark(path, None).snapshot()["latest"] == latest


def test_real_db_benchmark_checks_scalar_result_shape():
    case = {"expected_result_type": "scalar", "gold_result": 30}
    assert compare_result([(30,)], case, ["customer_count"])["correct"]
    assert not compare_result([(30,), (20,)], case, ["customer_count"])["correct"]
    assert not compare_result([(30, 20)], case, ["customer_count", "other"])["correct"]
    assert not compare_result([], {**case, "gold_result": None}, ["customer_count"])["correct"]


def test_web_runner_rejects_remote_bind_without_explicit_acknowledgement(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["run_web.py", "--host", "0.0.0.0"])
    with pytest.raises(SystemExit, match="Refusing non-loopback bind"):
        run_web.main()
