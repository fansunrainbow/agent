import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from agent.llm.config import load_llm_provider
from webapp.service import ApplicationService


def test_model_extracts_registered_metric_without_generating_sql(monkeypatch):
    question = "2026年Q1交易流水是多少？"
    requests = []
    model_output = [json.dumps({"terms": [{"evidence": "交易流水", "kind": "metric", "registry_id": "trade_amount"}]})]

    class ModelHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers.get("Authorization"), request))
            reply = json.dumps({"choices": [{
                "finish_reason": "stop", "message": {"content": model_output[0]},
            }]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

    with ThreadingHTTPServer(("127.0.0.1", 0), ModelHandler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
            monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
            monkeypatch.setenv("LLM_MODEL", "test-model")
            monkeypatch.setenv("LLM_API_KEY", "test-token")
            service = ApplicationService(provider=load_llm_provider())

            simple = service.chat("客户有多少？")
            assert simple["status"] == "ready" and not requests

            result = service.chat(question)
            assert result["status"] == "ready" and result["sql"]
            assert result["query_plan"]["metrics"] == ["trade_amount"]
            assert result["query_plan"]["time_range"] == {"type": "quarter", "year": 2026, "quarter": 1}
            assert any(item["step"] == "extract_query_intent" and item["status"] == "applied" for item in result["trace"])
            (path, authorization, request), = requests
            assert path == "/v1/chat/completions"
            assert authorization == "Bearer test-token"
            assert request["model"] == "test-model"
            assert request["response_format"] == {"type": "json_object"}
            payload = json.loads(request["messages"][1]["content"])
            assert payload["query"] == question
            assert set(payload) == {"query", "catalog"}

            complex_query = "2026年Q1南京女性钻石客户中，排除休眠和销户且净流入为正的客户"
            recovered = service.chat(complex_query)
            assert len(requests) == 1
            assert recovered["status"] == "ready" and recovered["sql"]
            statuses = [item for item in recovered["query_plan"]["filters"] if item["target"] == "customer_status"]
            assert {(item["operator"], item["value"]) for item in statuses} == {("neq", "closed"), ("neq", "dormant_confirmed")}
            assert service.chat("南京女性钻石客户有多少？")["status"] == "ready"
            missing_period = service.chat("查询日均资产")
            assert missing_period["status"] == "needs_clarification"
            assert "统计时间" in missing_period["message"]
            assert len(requests) == 1

            model_output[0] = "{}"
            recovered = service.chat(question)
            assert recovered["status"] == "needs_clarification" and recovered["sql"] is None
            planner_trace = next(item for item in recovered["trace"] if item["step"] == "extract_query_intent")
            assert planner_trace["output_summary"]["error_code"] == "INTENT_PROVIDER_ERROR"

            model_output[0] = json.dumps({"terms": [{"evidence": "常州市", "kind": "metric", "registry_id": "trade_amount"}]})
            unresolved = service.chat("火星城客户有多少？", execute=True)
            assert unresolved["status"] == "needs_clarification"
            assert len(requests) == 3

            model_output[0] = json.dumps({"operation": "group_values", "dimension": "city", "values": ["南京", "苏州"], "evidence": "拆开看"})
            group_question = "南京和苏州客户有多少？两地拆开看"
            grouped = service.chat(group_question)
            assert grouped["status"] == "ready"
            assert grouped["query_plan"]["group_by"] == ["city"]
            assert any(item["step"] == "interpret_query_structure" and item["status"] == "applied" for item in grouped["trace"])

            model_output[0] = json.dumps({"operation": "group_values", "dimension": "city", "values": ["南京", "北京"], "evidence": "拆开看"})
            rejected = service.chat(group_question)
            assert rejected["status"] == "needs_clarification" and rejected["sql"] is None
        finally:
            server.shutdown()
            thread.join()
