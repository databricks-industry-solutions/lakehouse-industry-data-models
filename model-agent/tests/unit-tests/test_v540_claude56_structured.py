"""Behavioral tests for v5.4.0 alias=v540-messages-structured (Claude Opus/Sonnet 5.6; same rule as 5.5).

ROOT CAUSE: FMAPI implements Chat-Completions `response_format` and ai_query `responseFormat`
as forced tool use, which Claude 5.5 and 5.6 reject ("Structured output is not supported for this
model because its translation requires forced tool use"). Every schema-bound agent call
(about 50 sites, all funnelled through AIAgent._call_ai_query_impl and
_v207_call_llm_spark_free) therefore fails on 5.5+.

THE FIX: models flagged "structured_output": "messages" send schema-bound calls to the governed
Anthropic Messages route with output_config.format (schema normalized to the strict subset; the
schemas the grammar cannot take go prompt-only). Every reply is checked against the ORIGINAL
schema; one repair attempt, then ValueError so the existing cascade falls back to Opus 5 /
Sonnet 5 on responseFormat.

These tests exec the REAL cell 88 (AIAgent + helpers) with a fake Spark and a fake Messages
route. The live schema limits (24 optional fields, open maps) are from the T1 sweep of all 64
agent response schemas on 2026-12-23 (57 compiled, 7 refused).
"""
import ast
import functools
import json
import random
import re
import threading
import time
from collections import defaultdict

import pytest

from notebook_source_util import NOTEBOOK_PATH, cell_containing

_NB = json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))
_C88 = compile(cell_containing("def _v540_structured_call("), "c88", "exec")


def _code_cells():
    for c in _NB["cells"]:
        if c.get("cell_type") == "code":
            yield "".join(c["source"])


@functools.lru_cache(maxsize=None)
def _parsed_cells():
    out = []
    for src in _code_cells():
        clean = "\n".join("" if l.lstrip().startswith(("%", "!")) else l for l in src.splitlines())
        try:
            out.append((clean, ast.parse(clean)))
        except SyntaxError:
            continue
    return out


def _top_level_defs(names):
    """Source of named top-level functions anywhere in the notebook."""
    names = frozenset(names)
    out = {}
    for clean, tree in _parsed_cells():
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in names and node.name not in out:
                out[node.name] = ast.get_source_segment(clean, node)
    return out


class _Log:
    def __init__(self):
        self.lines = []

    def _rec(self, lvl, msg, *a):
        self.lines.append((lvl, msg % a if a else msg))

    def info(self, m, *a): self._rec("info", m, *a)
    def warning(self, m, *a): self._rec("warning", m, *a)
    def error(self, m, *a): self._rec("error", m, *a)
    def debug(self, m, *a): self._rec("debug", m, *a)


class _Row:
    def __init__(self, v):
        self.ai_response = v


@pytest.fixture
def ns():
    """Fresh exec of cell 88 (class state + v540 caches reset per test)."""
    g = {"__name__": "nb88", "json": json, "threading": threading, "re": re, "time": time,
         "random": random, "defaultdict": defaultdict}
    for name, src in _top_level_defs({"_model_cfg_key", "replace_single_quote", "_sql_string_escape"}).items():
        exec(src, g)
    g.setdefault("_MODEL_ENDPOINT_PREFIXES", ("system.ai.", "databricks-"))
    g["_DEFAULT_LLM_ENDPOINT"] = "system.ai.claude-sonnet-5-6"
    g["_apply_vibe_scope_to_prompt"] = lambda p, **k: p
    g["_is_model_enabled"] = lambda m: bool((m or {}).get("enabled", True))
    g["_normalize_model_size"] = lambda s: str(s or "small").lower()
    g["_v466_coerce_llm_obj"] = lambda o, site=None: o
    g["sql_log"] = []

    def _exec_sql(spark, sql, logger, timeout_seconds=None):
        g["sql_log"].append(sql)
        return [_Row(g.get("sql_reply", '{"answer": "from-ai_query"}'))]
    g["execute_sql_with_timeout"] = _exec_sql
    exec(_C88, g)
    return g


def _roster():
    src = cell_containing('"llm_endpoint_name": "system.ai.claude-opus-5-6"')
    i = src.index("TECHNICAL_CONTEXT = {")
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "TECHNICAL_CONTEXT":
            return ast.literal_eval(node.value)["models"]
    raise AssertionError(i)


def _fake_post(ns, replies):
    """Replace the Messages POST with a scripted sequence; records every call."""
    calls = []

    def post(model, prompt, max_tokens, timeout_seconds, schema=None, enforce=True):
        calls.append({"model": model, "prompt": prompt, "enforce": enforce, "schema": schema, "max_tokens": max_tokens})
        r = replies[min(len(calls), len(replies)) - 1]
        if isinstance(r, Exception):
            raise r
        return r
    ns["_v540_messages_post"] = post
    return calls


SCHEMA = {"type": "object",
          "properties": {"answer": {"type": "string"},
                         "score": {"type": "integer", "minimum": 0, "maximum": 100},
                         "kind": {"type": "string", "enum": ["a", "b"]}},
          "required": ["answer", "kind"]}


# ── roster ────────────────────────────────────────────────────────────────────

def test_roster_prefers_55_and_keeps_opus5_sonnet5_as_same_tier_fallbacks():
    by = {m["name"]: m for m in _roster()}
    assert by["claude-opus-5-6"]["structured_output"] == "messages"
    assert by["claude-sonnet-5-6"]["structured_output"] == "messages"
    assert by["claude-opus-5-6"]["order"] < by["claude-opus-5"]["order"]
    assert by["claude-sonnet-5-6"]["order"] < by["claude-sonnet-5"]["order"]
    for n in ("claude-opus-5-6", "claude-opus-5"):
        assert (by[n]["type"], by[n]["size"]) == ("thinker", "large")
    for n in ("claude-sonnet-5-6", "claude-sonnet-5"):
        assert (by[n]["type"], by[n]["size"]) == ("worker", "large")
    # 5.5+ rejects temperature ("`temperature` is deprecated for this model", live 2026-12-23)
    assert by["claude-opus-5-6"]["temperature_supported"] is False
    assert by["claude-sonnet-5-6"]["temperature_supported"] is False
    # fallbacks keep responseFormat (no structured_output flag)
    assert "structured_output" not in by["claude-opus-5"]
    assert "structured_output" not in by["claude-sonnet-5"]


# ── schema normalization + precheck ──────────────────────────────────────────

def test_normalize_closes_every_object_and_moves_range_keywords(ns):
    s = {"properties": {"a": {"type": "object", "properties": {"x": {"type": "number", "minimum": 0}}},
                        "l": {"type": "array", "minItems": 1, "maxItems": 5, "items": {"type": "string"}}}}
    n = ns["_v540_normalize_schema"](s)
    assert n["type"] == "object" and n["additionalProperties"] is False
    assert n["properties"]["a"]["additionalProperties"] is False
    assert "minimum" not in n["properties"]["a"]["properties"]["x"]
    assert "minimum=0" in n["properties"]["a"]["properties"]["x"]["description"]
    assert n["properties"]["l"]["minItems"] == 1 and "maxItems" not in n["properties"]["l"]
    assert "minimum" in s["properties"]["a"]["properties"]["x"], "original schema must stay untouched"


def test_precheck_flags_free_form_objects(ns):
    """{"type": "object"} with no properties: closing it forces {} (T3: metric-view format/window lost)."""
    pre = ns["_v540_precheck"]
    s = {"type": "object", "properties": {"mv": {"type": "array", "items": {"type": "object", "properties": {
        "format": {"type": "object"}}}}}}
    assert "free-form object" in pre(s)
    assert pre({"type": "object", "properties": {"x": {"type": "object", "additionalProperties": False}}}) is None


def test_precheck_flags_open_maps_only(ns):
    pre = ns["_v540_precheck"]
    assert pre(SCHEMA) is None
    assert "open map" in pre({"type": "object", "additionalProperties": True})
    assert "open map" in pre({"type": "object", "properties": {"m": {"type": "object", "additionalProperties": {"type": "number"}}}})
    # 5.5's 24-optional cap is model-specific (5.6 has none): left to the call-time refusal catch
    many = {"type": "object", "properties": {f"f{i}": {"type": "string"} for i in range(40)}}
    assert pre(many) is None


def test_precheck_counts_match_the_live_api_on_real_agent_schemas(ns):
    """T1 on 5.6 (2026-12-23): 62/64 compiled; only the two open-map schemas were refused."""
    # Evaluate schema literals in notebook order, with the helper defs + UPPER constants they
    # reference (wrap_schema_with_honesty, *_BASE schemas, ...) defined as they appear.
    g = {}
    found = {}
    for clean, tree in _parsed_cells():
        for node in tree.body:
            is_const = (isinstance(node, ast.Assign) and len(node.targets) == 1
                        and isinstance(node.targets[0], ast.Name) and node.targets[0].id.isupper())
            if isinstance(node, ast.FunctionDef) or is_const:
                try:
                    exec(compile(ast.Module([node], []), "d", "exec"), g)
                except Exception:
                    pass
        for node in ast.walk(tree):
            if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id.endswith("_SCHEMA")):
                try:
                    found[node.targets[0].id] = eval(compile(ast.Expression(node.value), "s", "eval"), g)
                except Exception:
                    pass
    pre = ns["_v540_precheck"]
    for compiled_on_56 in ("AI_FK_SEMANTIC_GATE_SCHEMA", "QA_ESTIMATE_ROWS_SCHEMA", "AI_CLASSIFY_VIBE_INTENT_SCHEMA",
                           "AI_BUSINESS_CONTEXT_SCHEMA"):
        assert pre(found[compiled_on_56]) is None, compiled_on_56
    # refused by the API (open maps) or would lose content if closed (free-form objects)
    for prompt_only in ("AI_DOMAIN_ARCHITECT_REVIEW_SCHEMA", "SAMPLE_POOL_RESPONSE_SCHEMA", "AI_DOMAIN_METRICS_SCHEMA",
                        "AI_KPI_FIRST_GLOBAL_SCHEMA", "AI_MODEL_ARCHITECT_REVIEW_SCHEMA", "AI_GLOBAL_PRODUCT_DEDUP_SCHEMA"):
        assert "open map" in pre(found[prompt_only]), prompt_only


# ── reply checker ─────────────────────────────────────────────────────────────

def test_check_separates_structural_misses_from_range_notes(ns):
    chk = ns["_v540_check"]
    assert chk({"answer": "x", "kind": "a", "score": 5}, SCHEMA) == ([], [])
    hard, soft = chk({"answer": "x", "kind": "a", "score": 150}, SCHEMA)
    assert not hard and "maximum" in soft[0]
    hard, _ = chk({"answer": None, "kind": "z"}, SCHEMA)
    assert any("expected string" in h for h in hard) and any("enum" in h for h in hard)
    hard, _ = chk({"kind": "a"}, SCHEMA)
    assert hard == ["$: missing required 'answer'"]
    assert chk(True, {"type": "integer"})[0], "bool is not an integer"
    assert not chk(None, {"anyOf": [{"type": "string"}, {"type": "null"}]})[0]


# ── structured call: enforce / repair / fallback hand-off ─────────────────────

def test_good_enforced_reply_returns_json(ns):
    calls = _fake_post(ns, [('{"answer": "ok", "kind": "a"}', "end_turn", {})])
    out = ns["_v540_structured_call"](_Log(), "system.ai.claude-opus-5-6", "P", SCHEMA, 1000, 60, prompt_name="T")
    assert json.loads(out) == {"answer": "ok", "kind": "a"}
    assert len(calls) == 1 and calls[0]["enforce"] is True
    assert ns["_v540_stats_snapshot"]()[0]["calls_enforced"] == 1


def test_structural_miss_gets_one_repair_with_the_error_in_the_prompt(ns):
    calls = _fake_post(ns, [('{"kind": "a"}', "end_turn", {}), ('{"answer": "fixed", "kind": "b"}', "end_turn", {})])
    out = ns["_v540_structured_call"](_Log(), "m", "ORIGINAL", SCHEMA, 1000, 60, prompt_name="T")
    assert json.loads(out)["answer"] == "fixed"
    assert calls[1]["prompt"].startswith("ORIGINAL") and "REJECTED" in calls[1]["prompt"]
    assert "missing required 'answer'" in calls[1]["prompt"]
    assert ns["_v540_stats_snapshot"]()[0]["repaired"] == 1


def test_two_misses_raise_without_context_size_trigger_words(ns):
    _fake_post(ns, [('{"tokens_used": 1, "kind": "a"}', "end_turn", {})])
    with pytest.raises(ValueError) as ei:
        ns["_v540_structured_call"](_Log(), "m", "P", SCHEMA, 1000, 60, prompt_name="T")
    msg = str(ei.value).lower()
    # _call_ai_query_impl re-raises any message with these words as a context-size error and
    # would skip the fallback cascade.
    for w in ("context", "token", "too large", "too long", "exceeds"):
        assert w not in msg, w
    assert ns["_v540_stats_snapshot"]()[0]["handed_to_fallback"] == 1


def test_small_caller_budget_is_raised_to_the_floor(ns):
    """5.6 thinking counts toward max_tokens; SelfFixer's 4000 cut every reply off in T3."""
    calls = _fake_post(ns, [('{"answer": "ok", "kind": "a"}', "end_turn", {})])
    ns["_v540_structured_call"](_Log(), "m", "P", SCHEMA, 4000, 60, prompt_name="T")
    assert calls[0]["max_tokens"] == ns["_V540_MIN_MAX_TOKENS"] == 16000
    calls = _fake_post(ns, [('{"answer": "ok", "kind": "a"}', "end_turn", {})])
    ns["_v540_structured_call"](_Log(), "m", "P", SCHEMA, 128000, 60, prompt_name="T")
    assert calls[0]["max_tokens"] == 128000


def test_cut_off_retries_once_with_a_bigger_budget_then_succeeds(ns):
    calls = _fake_post(ns, [('{"answer": "par', "max_tokens", {}), ('{"answer": "ok", "kind": "a"}', "end_turn", {})])
    out = ns["_v540_structured_call"](_Log(), "m", "P", SCHEMA, 4000, 60, prompt_name="T")
    assert json.loads(out)["answer"] == "ok"
    assert [c["max_tokens"] for c in calls] == [16000, 64000]
    assert ns["_v540_stats_snapshot"]()[0]["cut_off_retried"] == 1


def test_cut_off_twice_is_handed_to_fallback_without_a_pointless_repair(ns):
    calls = _fake_post(ns, [('{"answer": "par', "max_tokens", {})])
    with pytest.raises(ValueError, match="cut off"):
        ns["_v540_structured_call"](_Log(), "m", "P", SCHEMA, 1000, 60, prompt_name="T")
    assert len(calls) == 2, "one bigger-budget retry, no schema repair"
    calls = _fake_post(ns, [('{"answer": "par', "max_tokens", {})])
    with pytest.raises(ValueError, match="cut off"):
        ns["_v540_structured_call"](_Log(), "m", "P", SCHEMA, 64000, 60, prompt_name="T")
    assert len(calls) == 1, "already at the retry ceiling"


def test_api_compile_refusal_switches_that_schema_to_prompt_only_and_remembers(ns):
    err = RuntimeError('BAD_REQUEST {"message":"compilation exceeded limits: Schema is too complex."}')
    calls = _fake_post(ns, [err, ('{"answer": "p", "kind": "a"}', "end_turn", {})])
    ns["_v540_structured_call"](_Log(), "m", "P", SCHEMA, 1000, 60, prompt_name="BIG")
    assert [c["enforce"] for c in calls] == [True, False]
    calls2 = _fake_post(ns, [('{"answer": "p", "kind": "a"}', "end_turn", {})])
    ns["_v540_structured_call"](_Log(), "m", "P", SCHEMA, 1000, 60, prompt_name="BIG")
    assert calls2[0]["enforce"] is False
    assert any(k.startswith("BIG#") and k.endswith("@m") for k in ns["_v540_stats_snapshot"]()[1])
    # a refusal on one model does not downgrade the same schema on another model
    calls3 = _fake_post(ns, [('{"answer": "p", "kind": "a"}', "end_turn", {})])
    ns["_v540_structured_call"](_Log(), "other-model", "P", SCHEMA, 1000, 60, prompt_name="BIG")
    assert calls3[0]["enforce"] is True


def test_prompt_only_decision_is_per_schema_not_per_prompt_name(ns):
    """One prompt name can carry different schemas; refusing one must not downgrade the other."""
    open_map = {"type": "object", "properties": {"m": {"type": "object", "additionalProperties": True}}}
    _fake_post(ns, [('{"m": {}}', "end_turn", {})])
    ns["_v540_structured_call"](_Log(), "m", "P", open_map, 1000, 60, prompt_name="SHARED")
    calls = _fake_post(ns, [('{"answer": "x", "kind": "a"}', "end_turn", {})])
    ns["_v540_structured_call"](_Log(), "m", "P", SCHEMA, 1000, 60, prompt_name="SHARED")
    assert calls[0]["enforce"] is True


def test_other_http_errors_propagate_to_the_cascade(ns):
    _fake_post(ns, [RuntimeError("503 Service Unavailable")])
    with pytest.raises(RuntimeError, match="503"):
        ns["_v540_structured_call"](_Log(), "m", "P", SCHEMA, 1000, 60, prompt_name="T")


def test_precheck_failure_goes_prompt_only_and_tolerates_a_fence(ns):
    open_map = {"type": "object", "properties": {"m": {"type": "object", "additionalProperties": {"type": "number"}}},
                "required": ["m"]}
    calls = _fake_post(ns, [('```json\n{"m": {"x": 1}}\n```', "end_turn", {})])
    out = ns["_v540_structured_call"](_Log(), "m", "P", open_map, 1000, 60, prompt_name="OPEN")
    assert json.loads(out) == {"m": {"x": 1}} and calls[0]["enforce"] is False


# ── Messages POST body + reply parsing ───────────────────────────────────────

class _FakeApi:
    def __init__(self, resp):
        self.resp, self.calls = resp, []

    def do(self, method, path, body=None, headers=None):
        self.calls.append((method, path, body, headers))
        return self.resp


def _client(ns, resp):
    api = _FakeApi(resp)
    ns["_v540_client"] = lambda t: type("WC", (), {"api_client": api})()
    return api


def test_post_body_uses_output_config_and_skips_thinking_blocks(ns):
    api = _client(ns, {"content": [{"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": '{"a":1}'}],
                       "stop_reason": "end_turn", "usage": {"output_tokens": 3}})
    text, stop, usage = ns["_v540_messages_post"]("system.ai.claude-opus-5-6", "P", 128000, 60, SCHEMA, True)
    method, path, body, headers = api.calls[0]
    assert (method, path) == ("POST", "/ai-gateway/anthropic/v1/messages")
    assert body["model"] == "system.ai.claude-opus-5-6" and body["max_tokens"] == 128000
    assert "temperature" not in body
    sent = body["output_config"]["format"]
    assert sent["type"] == "json_schema" and sent["schema"]["additionalProperties"] is False
    assert body["messages"] == [{"role": "user", "content": "P"}]
    assert (text, stop) == ('{"a":1}', "end_turn")


def test_post_prompt_only_mode_puts_the_schema_in_the_prompt(ns):
    api = _client(ns, {"content": [{"type": "text", "text": "{}"}], "stop_reason": "end_turn"})
    ns["_v540_messages_post"]("m", "P", 100, 60, SCHEMA, False)
    body = api.calls[0][2]
    assert "output_config" not in body
    assert body["messages"][0]["content"].startswith("P") and '"enum":["a","b"]' in body["messages"][0]["content"]


def test_client_sets_timeout_through_config_when_workspaceclient_lacks_the_kwarg(ns, monkeypatch):
    """Live T2 run 383120847596348: serverless WorkspaceClient() rejected http_timeout_seconds."""
    import sys
    import types
    seen = {}

    class Config:
        def __init__(self, **kw):
            seen["config_kw"] = kw

    class WorkspaceClient:
        def __init__(self, *, config=None):  # no http_timeout_seconds kwarg, like serverless
            seen["config"] = config
    sdk = types.ModuleType("databricks.sdk")
    sdk.WorkspaceClient = WorkspaceClient
    core = types.ModuleType("databricks.sdk.core")
    core.Config = Config
    monkeypatch.setitem(sys.modules, "databricks", types.ModuleType("databricks"))
    monkeypatch.setitem(sys.modules, "databricks.sdk", sdk)
    monkeypatch.setitem(sys.modules, "databricks.sdk.core", core)
    wc = ns["_v540_client"](240)
    assert isinstance(wc, WorkspaceClient) and seen["config_kw"] == {"http_timeout_seconds": 240}
    assert ns["_v540_client"](240) is wc, "one client per timeout"


# ── routing inside the REAL AIAgent._call_ai_query_impl ───────────────────────

def _agent(ns):
    A = ns["AIAgent"]
    roster = _roster()
    agent = A.__new__(A)
    agent.logger = _Log()
    agent.spark = object()
    agent.system_config = {"AI_QUERY_TIMEOUT_SECONDS": 60, "MAX_RETRIES": 3}
    agent._models_lookup = {m["name"]: m for m in roster}
    agent._prompt_model_requirements = {"P_THINK": {"type": "thinker", "size": "large"}}
    agent._prompt_model_mapping = {}
    agent._prompt_settings = {}
    agent._default_model_config = {}
    agent._manager = ns["AIAgentManager"](max_concurrent_ai_calls=2)
    agent._fallback_chain = agent._build_fallback_chain()
    agent._inject_user_vibe_block = lambda p, prompt_name=None: p
    agent._try_extract_honesty_for_direct_call = lambda *a, **k: None
    return agent


def test_schema_call_on_opus56_uses_messages_not_ai_query(ns):
    calls = _fake_post(ns, [('{"answer": "m", "kind": "a"}', "end_turn", {})])
    out = _agent(ns)._call_ai_query_impl("P_THINK", "hello", SCHEMA, "step")
    assert json.loads(out)["answer"] == "m"
    assert calls[0]["model"] == "system.ai.claude-opus-5-6"
    assert ns["sql_log"] == []


def test_failed_55_reply_falls_back_to_opus5_on_responseformat(ns):
    _fake_post(ns, [('{"kind": "a"}', "end_turn", {})])
    ns["sql_reply"] = '{"answer": "opus5", "kind": "a"}'
    out = _agent(ns)._call_ai_query_impl("P_THINK", "hello", SCHEMA, "step")
    assert json.loads(out)["answer"] == "opus5"
    assert len(ns["sql_log"]) == 1
    sql = ns["sql_log"][0]
    assert "ai_query('system.ai.claude-opus-5'," in sql and "responseFormat" in sql


def test_unstructured_call_on_opus56_stays_on_ai_query_without_temperature(ns):
    calls = _fake_post(ns, [])
    ns["sql_reply"] = "plain text"
    out = _agent(ns)._call_ai_query_impl("P_THINK", "hello", None, "step")
    assert out == "plain text" and calls == []
    sql = ns["sql_log"][0]
    assert "ai_query('system.ai.claude-opus-5-6'," in sql
    assert "responseFormat" not in sql and "temperature" not in sql


def test_spark_free_http_path_routes_schema_calls_through_messages(ns, monkeypatch):
    import sys
    import types
    sdk = types.ModuleType("databricks.sdk")
    sdk.WorkspaceClient = object  # imported at the top of the method; unused on the v540 branch
    monkeypatch.setitem(sys.modules, "databricks", types.ModuleType("databricks"))
    monkeypatch.setitem(sys.modules, "databricks.sdk", sdk)
    calls = _fake_post(ns, [('{"answer": "h", "kind": "b"}', "end_turn", {})])
    out = _agent(ns)._v207_call_llm_spark_free(model="system.ai.claude-sonnet-5-6", prompt="hi",
                                              response_schema=SCHEMA, max_tokens=4000, prompt_name="X", step_name="s")
    assert json.loads(out)["kind"] == "b" and calls[0]["model"] == "system.ai.claude-sonnet-5-6"


def test_spark_free_path_falls_back_to_opus5_when_the_56_reply_fails(ns, monkeypatch):
    """T3: SelfFixer's HTTP calls had no cascade; 3 same-model attempts all failed."""
    import sys
    import types
    posted = []

    class _Api:
        def do(self, method, path, body=None, headers=None):
            posted.append((path, body))
            return {"choices": [{"message": {"content": '{"answer": "opus5-http", "kind": "a"}'}}]}

    sdk = types.ModuleType("databricks.sdk")
    sdk.WorkspaceClient = lambda *a, **k: type("WC", (), {"api_client": _Api()})()
    monkeypatch.setitem(sys.modules, "databricks", types.ModuleType("databricks"))
    monkeypatch.setitem(sys.modules, "databricks.sdk", sdk)
    _fake_post(ns, [('{"answer": "par', "max_tokens", {})])
    out = _agent(ns)._v207_call_llm_spark_free(model="system.ai.claude-opus-5-6", prompt="hi", response_schema=SCHEMA,
                                              max_tokens=4000, prompt_name="SF", step_name="selffixer_X")
    assert json.loads(out)["answer"] == "opus5-http"
    path, body = posted[0]
    assert path == "/ai-gateway/mlflow/v1/chat/completions" and body["model"] == "system.ai.claude-opus-5"
    assert "response_format" in body
    assert ns["_v540_stats_snapshot"]()[0]["http_fallback"] == 1


def test_summary_report_lists_the_55_counters(ns):
    _fake_post(ns, [('{"answer": "ok", "kind": "a"}', "end_turn", {})])
    ns["_v540_structured_call"](_Log(), "m", "P", SCHEMA, 1000, 60, prompt_name="T")
    rep = ns["AIAgent"].get_summary_report()
    assert "v540-messages-structured" in rep and "calls_enforced=1" in rep


# ── v540-selective-tag-completeness (T3 A/B: 5.6 PII over-tagging) ───────────

def _requeue_ns(specs):
    g = {"re": re, "json": json}
    srcs = _top_level_defs({"_v320_vibe_completeness_requeue", "_v540_is_selective_tag_key"})
    for _clean, tree in _parsed_cells():
        for node in tree.body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id == "_V540_SELECTIVE_TAG_KEYS"):
                exec(compile(ast.Module([node], []), "k", "exec"), g)
    for src in srcs.values():
        exec(src, g)
    g["_VREQ_SPECS"] = specs
    g["_vov285_san"] = lambda s: str(s or "").strip().lower()
    g["_vreq_spec_fqn"] = lambda t: ".".join(x for x in (t.get("domain"), t.get("product"), t.get("column")) if x)
    g["_vreq_spec_mv_shortfalls"] = lambda root: []
    return g


def _loyalty_model():
    cols = [{"name": n, "tags": t} for n, t in (("email_address", "classification=confidential PII,pii=true"),
                                                 ("points_balance", ""), ("partner_settlement_amount", ""))]
    return {"model": {"domains": [{"name": "loyalty", "products": [{"name": "membership", "attributes": cols}]}]}}


def _spec(tags):
    return {"interpretable": True, "kind": "model", "action": "set_fields", "breadth": "set",
            "targets": [{"domain": "loyalty", "product": "", "column": ""}], "fields": [("attributes", "tags")], "tags": tags}


def test_selective_pii_tag_is_not_pushed_onto_every_column():
    g = _requeue_ns({"VREQ-003": _spec([{"key": "pii", "value": "true"}])})
    wv, log = {}, _Log()
    assert g["_v320_vibe_completeness_requeue"](_loyalty_model(), wv, log) == 0
    assert not wv.get("_unfulfilled_for_next_vibe")
    assert any("v540-selective-tag-completeness FIRED" in m and "VREQ-003:pii" in m for _l, m in log.lines)


def test_coverage_tags_like_classification_are_still_queued():
    g = _requeue_ns({"VREQ-003": _spec([{"key": "classification", "value": "confidential PII"}, {"key": "pii", "value": "true"}])})
    wv = {}
    assert g["_v320_vibe_completeness_requeue"](_loyalty_model(), wv, _Log()) == 1
    ids = [q["id"] for q in wv["_unfulfilled_for_next_vibe"]]
    assert ids == ["COMPLETENESS-TAG-classification-column"]


def test_selective_key_detection():
    g = _requeue_ns({})
    yes = ("pii", "PII", "phi", "sensitive", "contains_pii", "pii_category", "customer_pii")
    no = ("classification", "domain", "owner", "retention", "business_glossary_term")
    assert all(g["_v540_is_selective_tag_key"](k) for k in yes)
    assert not any(g["_v540_is_selective_tag_key"](k) for k in no)


# ── v540-selffixer-tag-rules (T3: 5.6 SelfFixer tagged amounts/rates/ids as PII) ──

def _selffixer_with_rules():
    from test_v365_selffixer_aiquery_route import _extract_class
    g = {"_SELFFIXER_PROMPT": "__REQ_ID__|__REQ_TEXT__|__REQ_EVIDENCE__", "_SELFFIXER_RESPONSE_SCHEMA": {},
         "_sf_json": json, "_sf_re": re, "re": re}
    for _clean, tree in _parsed_cells():
        for node in tree.body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id in ("_V540_SELFFIXER_TAG_REQ_RE", "_V540_SELFFIXER_TAG_RULES")):
                exec(compile(ast.Module([node], []), "k", "exec"), g)
    assert "_V540_SELFFIXER_TAG_RULES" in g and "_V540_SELFFIXER_TAG_REQ_RE" in g
    exec(_extract_class("SelfFixer"), g)
    return g


class _PromptAgent:
    def __init__(self):
        self.prompts = []
        self._models_lookup = {}

    def _select_model_for_requirement(self, t, s, skip_broken=True):
        return {"llm_endpoint_name": "system.ai.claude-opus-5-6"}

    def _v207_call_llm_spark_free(self, model=None, prompt=None, **kw):
        self.prompts.append(prompt)
        return '{"mutator_src": "model", "verifier_src": "True", "rationale": "ok"}'


@pytest.mark.parametrize("req_id,req_text", [
    ("COMPLETENESS-TAG-classification-column", "Set the tag 'classification' on every column of loyalty"),
    ("VREQ-004", "In the loyalty domain, classify every attribute that holds member contact details as confidential PII."),
    ("VREQ-009", "Mark sensitive health data columns"),
])
def test_tag_requirements_get_the_personal_data_rules(req_id, req_text):
    g = _selffixer_with_rules()
    agent, log = _PromptAgent(), _Log()
    g["SelfFixer"](agent, log)._call_opus(req_id, req_text, "evidence", "digest")
    p = agent.prompts[0]
    assert "PERSONAL-DATA TAG RULES" in p and "NEVER give a personal-data tag to monetary amounts" in p
    assert "lowest" in p and "never use the requirement's PII value as the default" in p
    assert any("v540-selffixer-tag-rules FIRED" in m for _l, m in log.lines)


def test_non_tag_requirements_do_not_get_the_rules():
    g = _selffixer_with_rules()
    agent = _PromptAgent()
    g["SelfFixer"](agent, _Log())._call_opus("VREQ-001", "In the loyalty domain, add a product points_expiration_event.", "e", "d")
    assert "PERSONAL-DATA TAG RULES" not in agent.prompts[0]


def test_tag_rules_are_industry_neutral():
    """CLAUDE.md 8.5: no business/industry-specific rules."""
    rules = _selffixer_with_rules()["_V540_SELFFIXER_TAG_RULES"].lower()
    for word in ("loyalty", "airline", "member", "flight", "patient", "retail", "bank"):
        assert word not in rules, word


# ── refusals (T4, 2026-12-23) ─────────────────────────────────────────────────
# Claude 5.6 declined every strict-output NORMALIZATION_INTEGRITY_CHECK call (HTTP 200,
# stop_reason=refusal, stop_details.category=reasoning_extraction, no text). The same prompt with
# the schema as instructions completed 7/7 with valid JSON. The empty replies counted as model
# failures, and after 3 the agent demoted Opus 5.6 for the rest of the task.

REFUSAL = ("", "refusal", {"stop_details": {"type": "refusal", "category": "reasoning_extraction"}})


def test_post_keeps_the_refusal_category(ns):
    _client(ns, {"content": [], "stop_reason": "refusal", "usage": {"output_tokens": 0},
                 "stop_details": {"type": "refusal", "category": "reasoning_extraction"}})
    text, stop, usage = ns["_v540_messages_post"]("m", "P", 100, 60, SCHEMA, True)
    assert (text, stop) == ("", "refusal")
    assert usage["stop_details"]["category"] == "reasoning_extraction" and usage["output_tokens"] == 0


def test_refusal_under_strict_output_retries_prompt_only_and_remembers(ns):
    calls = _fake_post(ns, [REFUSAL, ('{"answer": "po", "kind": "a"}', "end_turn", {})])
    log = _Log()
    out = ns["_v540_structured_call"](log, "m", "P", SCHEMA, 1000, 60, prompt_name="NORM")
    assert json.loads(out)["answer"] == "po"
    assert [c["enforce"] for c in calls] == [True, False]
    assert calls[1]["prompt"] == "P", "the retry is the same prompt, not a schema repair"
    stats, unenf = ns["_v540_stats_snapshot"]()
    assert stats["refused"] == 1 and stats.get("check_failed", 0) == 0
    assert any(k.startswith("NORM#") and "reasoning_extraction" in v for k, v in unenf.items())
    assert any("v540-refusal-prompt-only FIRED" in m for _, m in log.lines)
    calls2 = _fake_post(ns, [('{"answer": "po", "kind": "a"}', "end_turn", {})])
    ns["_v540_structured_call"](_Log(), "m", "P", SCHEMA, 1000, 60, prompt_name="NORM")
    assert [c["enforce"] for c in calls2] == [False], "no second strict attempt for a refused schema"


def test_refusal_prompt_only_too_is_handed_to_fallback_without_trigger_words(ns):
    calls = _fake_post(ns, [REFUSAL])
    with pytest.raises(ValueError) as ei:
        ns["_v540_structured_call"](_Log(), "m", "P", SCHEMA, 1000, 60, prompt_name="NORM")
    assert len(calls) == 2
    msg = str(ei.value).lower()
    assert "declined" in msg and "refusal" in msg
    for w in ("context", "token", "too large", "too long", "exceeds"):
        assert w not in msg, w


def test_refused_calls_fall_back_per_call_and_never_demote_the_model(ns):
    """3 refusals used to demote Opus 5.6 for the rest of the task (T4 ECM)."""
    _fake_post(ns, [REFUSAL])
    ns["sql_reply"] = '{"answer": "opus5", "kind": "a"}'
    agent = _agent(ns)
    A = ns["AIAgent"]
    for _ in range(4):
        out = agent._call_ai_query_impl("P_THINK", "hello", SCHEMA, "normalization_check_x")
        assert json.loads(out)["answer"] == "opus5"
    assert "system.ai.claude-opus-5-6" not in A._demoted_models
    assert A._cumulative_failures.get("system.ai.claude-opus-5-6", 0) == 0
    assert agent._get_model_config_for_prompt("P_THINK")["llm_endpoint_name"] == "system.ai.claude-opus-5-6"


def test_other_failures_still_count_toward_demotion(ns):
    _fake_post(ns, [('{"kind": "a"}', "end_turn", {})])
    ns["sql_reply"] = '{"answer": "opus5", "kind": "a"}'
    agent = _agent(ns)
    agent._call_ai_query_impl("P_THINK", "hello", SCHEMA, "s")
    assert ns["AIAgent"]._cumulative_failures["system.ai.claude-opus-5-6"] == 1


# ── rate limiting (T4b, 2026-12-23) ───────────────────────────────────────────
# During parallel attribute enrichment ~30% of Sonnet 5.6 calls got HTTP 429. When 429s outlast the
# SDK's 5-minute retry window it raises a plain TimeoutError from TooManyRequests; the agent
# counted those as model timeouts and after 3 demoted Sonnet 5.6 to Sonnet 5 for the rest of the task.

class TooManyRequests(Exception):
    status_code = 429


def _sdk_exhausted_429():
    try:
        try:
            raise TooManyRequests("REQUEST_LIMIT_EXCEEDED: rate limit")
        except TooManyRequests as inner:
            raise TimeoutError("Timed out after 0:05:00") from inner
    except TimeoutError as e:
        return e


def test_rate_limit_is_found_under_the_sdk_timeout(ns):
    assert ns["_v540_is_rate_limited"](_sdk_exhausted_429())
    assert not ns["_v540_is_rate_limited"](TimeoutError("Timed out after 0:05:00"))
    assert not ns["_v540_is_rate_limited"](RuntimeError("503 Service Unavailable"))


def test_post_turns_an_exhausted_429_into_a_rate_limit_error_not_a_timeout(ns):
    class _Api:
        def do(self, *a, **k):
            raise _sdk_exhausted_429()
    ns["_v540_client"] = lambda t: type("C", (), {"api_client": _Api()})()
    with pytest.raises(RuntimeError, match=r"\[v540\] rate limited") as ei:
        ns["_v540_messages_post"]("m", "P", 100, 60, SCHEMA, True)
    assert not isinstance(ei.value, TimeoutError)
    for w in ("context", "token", "too large", "too long", "exceeds"):
        assert w not in str(ei.value).lower(), w
    assert ns["_v540_stats_snapshot"]()[0]["rate_limited"] == 1


def test_rate_limited_calls_retry_the_same_model_and_never_demote(ns):
    sleeps = []
    ns["time"] = type("T", (), {"sleep": staticmethod(sleeps.append), "time": staticmethod(time.time)})
    calls = _fake_post(ns, [RuntimeError("[v540] rate limited (HTTP 429) after the SDK's retries (TimeoutError)"),
                            ('{"answer": "same-model", "kind": "a"}', "end_turn", {})])
    agent = _agent(ns)
    A = ns["AIAgent"]
    out = agent._call_ai_query_impl("P_THINK", "hello", SCHEMA, "attributes: x")
    assert json.loads(out)["answer"] == "same-model"
    assert [c["model"] for c in calls] == ["system.ai.claude-opus-5-6"] * 2 and len(sleeps) == 1 and sleeps[0] >= 15
    for _ in range(4):
        _fake_post(ns, [RuntimeError("[v540] rate limited (HTTP 429) after the SDK's retries (TimeoutError)")])
        ns["sql_reply"] = '{"answer": "opus5", "kind": "a"}'
        assert json.loads(agent._call_ai_query_impl("P_THINK", "hello", SCHEMA, "s"))["answer"] == "opus5"
    assert "system.ai.claude-opus-5-6" not in A._demoted_models
    assert A._cumulative_failures.get("system.ai.claude-opus-5-6", 0) == 0
    assert agent._get_model_config_for_prompt("P_THINK")["llm_endpoint_name"] == "system.ai.claude-opus-5-6"


# ── verifier: add_product with no home domain (T4c, 2026-12-23) ──────────────
# "Add an irregular_operations product ..." names no domain. 5.6 parsed it as
# {domain: '', product: 'irregular_operations'}; the agent built and deployed
# flight.irregular_operations, but the verifier looked for ('', 'irregular_operations') and
# scored VREQ-004 failed (adherence 83.3%).

def _ah():
    import conftest  # noqa: F401
    import agent_helpers as ah
    return ah


def _target(domain, product, column=""):
    return {"domain": domain, "product": product, "column": column}


def _live(ah):
    return ah._verify_spec_index(
        [{"domain": "flight"}],
        [{"domain": "flight", "product": "irregular_operations"}, {"domain": "flight", "product": "leg"}],
        [{"domain": "flight", "product": "irregular_operations", "attribute": "delay_minutes"}])


def _action(ah, action, targets):
    spec = {"action": action, "targets": targets, "absent": [], "metric_views": [], "new_name": "",
            "destination_domain": "", "merge_into": "", "split_into": []}
    return ah._verify_spec_action(spec, _live(ah))


def test_domainless_new_product_is_found_in_whatever_domain_it_landed():
    ah = _ah()
    assert _action(ah, "add_product", [_target("", "irregular_operations")])[0] == "fulfilled"
    assert _action(ah, "add_product", [_target("", "irregular_operations", "delay_minutes")])[0] == "fulfilled"


def test_domainless_target_that_is_really_missing_still_fails():
    ah = _ah()
    assert _action(ah, "add_product", [_target("", "baggage_claim")])[0] == "failed"
    assert _action(ah, "add_product", [_target("", "irregular_operations", "fuel_burn_kg")])[0] == "failed"


def test_a_named_domain_is_still_checked_exactly():
    ah = _ah()
    assert _action(ah, "add_product", [_target("airport", "irregular_operations")])[0] == "failed"
    assert _action(ah, "add_product", [_target("flight", "irregular_operations")])[0] == "fulfilled"


# ── requirement tag stamper: conditional / personal-data rules (T4c, 2026-12-23) ──
# "Classify every attribute that holds passenger contact details, passport numbers or date of birth
# as confidential PII" was read as set_fields breadth=model with tag pii=true. _vreq_spec_apply_tags
# stamped it on every row outside the frozen set, i.e. every column of the 9 tables the vibe touched
# (flight.leg 47/47 pii=true on 5.6; flightops.flight_leg 62/62 'confidential PII' on Opus 5).

def _stamp(monkeypatch, rules, attrs):
    ah = _ah()
    monkeypatch.setattr(ah, "_vreq_spec_tag_rules", lambda: rules, raising=False)
    monkeypatch.setattr(ah, "_vibe_scope_product_test", lambda: None, raising=False)
    set_calls = []

    def _set(row, key, value):
        set_calls.append((row["attribute"], key, value))
        return True
    monkeypatch.setattr(ah, "_vibe_set_entity_tag", _set, raising=False)
    log = _Log()
    n = ah._vreq_spec_apply_tags([], attrs, log)
    return n, set_calls, log


ATTRS = [{"domain": "flight", "product": "leg", "attribute": a} for a in ("leg_id", "departure_gate", "passenger_email")]


def _rule(key, value, breadth="model", condition="", targets=None):
    return {"key": key, "value": value, "level": "attributes", "breadth": breadth, "targets": targets or [], "condition": condition}


def test_model_wide_pii_rule_is_not_stamped_on_every_column(monkeypatch):
    n, calls, log = _stamp(monkeypatch, [_rule("pii", "true")], ATTRS)
    assert n == 0 and calls == []
    assert any("v540-conditional-tag-rule FIRED" in m for _, m in log.lines)


def test_model_wide_confidential_pii_classification_is_not_stamped(monkeypatch):
    n, calls, _ = _stamp(monkeypatch, [_rule("classification", "confidential PII")], ATTRS)
    assert n == 0 and calls == []


def test_conditional_rule_is_not_stamped_whatever_the_tag(monkeypatch):
    n, calls, _ = _stamp(monkeypatch, [_rule("retention", "7y", condition="every column that holds a payment amount")], ATTRS)
    assert n == 0 and calls == []


def test_unconditional_model_wide_tag_is_still_stamped(monkeypatch):
    n, calls, _ = _stamp(monkeypatch, [_rule("steward", "data_office")], ATTRS)
    assert n == 3 and {c[0] for c in calls} == {"leg_id", "departure_gate", "passenger_email"}


def test_pii_rule_on_named_columns_is_still_stamped(monkeypatch):
    target = [{"domain": "flight", "product": "leg", "column": "passenger_email"}]
    n, calls, _ = _stamp(monkeypatch, [_rule("pii", "true", breadth="named", targets=target)], ATTRS)
    assert calls == [("passenger_email", "pii", "true")]


def test_spec_prompt_schema_and_normalizer_carry_the_condition():
    ah = _ah()
    assert "condition" in ah.VREQ_SPEC_PROMPT and '"condition": ""' in ah.VREQ_SPEC_PROMPT
    idx = ah._vreq_spec_index({"model": {"domains": []}})
    spec = ah._normalize_vreq_spec({"id": "VREQ-1", "action": "set_fields", "breadth": "model", "targets": [],
                                    "condition": " every column that holds contact details ",
                                    "fields": [{"level": "attributes", "field": "tags"}], "tags": [{"key": "pii", "value": "true"}],
                                    "interpretable": True}, idx)
    assert spec["condition"] == "every column that holds contact details"


def test_selective_detection_keeps_workflow_tags_stampable():
    ah = _ah()
    sel = ah._v540_vreq_rule_is_selective
    assert sel(_rule("pii", "true")) and sel(_rule("is_pii", "")) and sel(_rule("pii_financial", ""))
    assert sel(_rule("classification", "confidential PII")) and sel(_rule("sensitivity", "high"))
    assert not sel(_rule("pii_review", "pending"))
    assert not sel(_rule("classification", "internal")) and not sel(_rule("steward", "data_office"))
    assert not sel(_rule("pii", "true", breadth="set", targets=[{"domain": "hr", "product": "", "column": ""}]))


# ── add_product: a key-only stand-in does not count as built (T4c, 2026-12-23) ──
# A 5.6 mutator for "each must reference the loyalty member and the flight leg" created the two
# loyalty tables as PK-only stand-ins to hang FKs on; the add_product check then said
# "1/1 target(s) present", the batch was pre-skipped and the tables shipped with 3 columns.

def _live_tables(ah, attrs):
    prods = sorted({(a["domain"], a["product"]) for a in attrs})
    return ah._verify_spec_index([{"domain": d} for d in sorted({p[0] for p in prods})],
                                 [{"domain": d, "product": p, "primary_key": f"{p}_id"} for d, p in prods], attrs)


def _add_product(ah, live, targets, columns=()):
    spec = {"action": "add_product", "targets": targets, "absent": [], "metric_views": [], "new_name": "",
            "destination_domain": "", "merge_into": "", "split_into": [], "columns": [{"name": c, "type": ""} for c in columns]}
    return ah._verify_spec_action(spec, live)


STUB = [{"domain": "loyalty", "product": "partner_accrual_transaction", "attribute": "partner_accrual_transaction_id", "tags": "primary_key", "foreign_key_to": ""},
        {"domain": "loyalty", "product": "partner_accrual_transaction", "attribute": "leg_id", "tags": "", "foreign_key_to": "flight.leg.leg_id"},
        {"domain": "loyalty", "product": "partner_accrual_transaction", "attribute": "member_account_id", "tags": "", "foreign_key_to": "loyalty.member_account.member_account_id"}]
BUILT = STUB + [{"domain": "loyalty", "product": "partner_accrual_transaction", "attribute": "miles_earned", "tags": "", "foreign_key_to": ""}]


def test_key_only_new_product_is_not_counted_as_built():
    ah = _ah()
    status, evidence = _add_product(ah, _live_tables(ah, STUB), [_target("loyalty", "partner_accrual_transaction")])
    assert status == "failed" and "only key columns" in evidence


def test_product_with_a_business_column_is_built_with_or_without_a_domain():
    ah = _ah()
    live = _live_tables(ah, BUILT)
    assert _add_product(ah, live, [_target("loyalty", "partner_accrual_transaction")])[0] == "fulfilled"
    assert _add_product(ah, live, [_target("", "partner_accrual_transaction")])[0] == "fulfilled"


def test_one_stub_and_one_built_is_partial():
    ah = _ah()
    other = [{"domain": "loyalty", "product": "tier_qualification_event", "attribute": a, "tags": "", "foreign_key_to": ""}
             for a in ("tier_qualification_event_id", "new_tier_level")]
    live = _live_tables(ah, STUB + other)
    status, _ = _add_product(ah, live, [_target("loyalty", "partner_accrual_transaction"), _target("loyalty", "tier_qualification_event")])
    assert status == "partial"


def test_a_product_the_vibe_gives_explicit_columns_keeps_the_old_check():
    ah = _ah()
    live = _live_tables(ah, STUB)
    assert _add_product(ah, live, [_target("loyalty", "partner_accrual_transaction")], columns=("leg_id",))[0] == "fulfilled"


# ── per-job cost attribution: gateway request tags (2026-12-24) ──────────────
# T4c: 3,203 of 3,890 Anthropic DBU had no job_run_id in system.billing.usage, because HTTP calls
# through Unity Gateway don't inherit the job context the way ai_query does.

def _tags_of(headers):
    return json.loads((headers or {}).get("Databricks-Ai-Gateway-Request-Tags") or "{}")


def test_no_tags_no_header(ns):
    assert ns["_v540_request_tag_headers"]() == {}


def test_messages_post_sends_job_tags_and_the_step(ns):
    ns["_v540_set_request_tags"](agent="vibe-modelling-agent", job_id="902646013785841",
                                 job_run_id="279148808852891", business="", operation=None)
    api = _client(ns, {"content": [{"type": "text", "text": '{"answer": "ok", "kind": "a"}'}], "stop_reason": "end_turn"})
    ns["_v540_structured_call"](_Log(), "system.ai.claude-opus-5-6", "P", SCHEMA, 1000, 60,
                                prompt_name="P", step_name="normalization_check_crew_batch1of8")
    _m, _p, _b, headers = api.calls[0]
    assert headers["anthropic-version"] == "2023-06-01"
    tags = _tags_of(headers)
    assert tags == {"agent": "vibe-modelling-agent", "job_id": "902646013785841", "job_run_id": "279148808852891",
                    "step": "normalization_check_crew_batch1of8"}, "empty values are not sent"


def test_spark_free_http_path_sends_the_same_tags(ns, monkeypatch):
    import sys
    import types
    posted = []

    class _Api:
        def do(self, method, path, body=None, headers=None):
            posted.append(headers)
            return {"choices": [{"message": {"content": '{"answer": "x", "kind": "a"}'}}]}

    sdk = types.ModuleType("databricks.sdk")
    sdk.WorkspaceClient = lambda *a, **k: type("WC", (), {"api_client": _Api()})()
    monkeypatch.setitem(sys.modules, "databricks", types.ModuleType("databricks"))
    monkeypatch.setitem(sys.modules, "databricks.sdk", sdk)
    ns["_v540_set_request_tags"](agent="vibe-modelling-agent", job_run_id="279148808852891")
    _agent(ns)._v207_call_llm_spark_free(model="system.ai.claude-opus-5", prompt="hi", response_schema=SCHEMA,
                                         max_tokens=4000, prompt_name="SF", step_name="selffixer_VREQ-005")
    tags = _tags_of(posted[0])
    assert tags["job_run_id"] == "279148808852891" and tags["step"] == "selffixer_VREQ-005"


def test_tag_capture_block_reads_the_job_context_once_at_setup():
    src = cell_containing("[v540-request-tags FIRED v5.4.0] gateway calls tagged")
    for needle in ('multitaskParentRunId', '_jctx.jobRunId()', '_jctx.currentRunId()', '_v540_set_request_tags(',
                   'agent="vibe-modelling-agent"', 'job_run_id=', 'task_run_id=', 'vibe_session_id='):
        assert needle in src, needle
