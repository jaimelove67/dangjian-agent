"""低基数运行指标，不使用正文、对象 ID 或个人身份作为指标标签。"""

from prometheus_client import Counter, Histogram

REQUESTS = Counter("party_requests_total", "Requests", ["module", "method", "result"])
LATENCY = Histogram(
    "party_request_seconds",
    "Request duration",
    ["module"],
    buckets=(0.1, 0.3, 0.5, 1, 2, 3, 5, 10, 30, 60, 120),
)
MODEL_CALLS = Counter("party_model_calls_total", "Model calls", ["type", "result"])
MODEL_LATENCY = Histogram("party_model_seconds", "Model call duration", ["type"])
RETRIEVAL_SCORE = Histogram(
    "party_retrieval_top_score", "Top retrieval score", buckets=(0.1, 0.3, 0.5, 0.7, 0.9, 1)
)
AGENT_TOOLS = Counter(
    "party_agent_tool_runs_total", "Agent tool runs", ["domain", "tool", "status"]
)
AGENT_TOOL_LATENCY = Histogram(
    "party_agent_tool_seconds",
    "Agent tool duration",
    ["tool"],
    buckets=(0.01, 0.05, 0.1, 0.3, 0.5, 1, 2, 5, 10),
)
AGENT_ACTIONS = Counter("party_agent_actions_total", "Agent pending actions", ["tool", "event"])
AGENT_CLARIFICATIONS = Counter(
    "party_agent_clarifications_total", "Agent domain clarifications", ["domain"]
)


def observe_agent_tool(domain: str, tool: str, status: str, duration: float = 0) -> None:
    """工具选择与执行结果；标签只用领域、注册表中的工具名和有限状态。"""
    AGENT_TOOLS.labels(domain, tool, status).inc()
    if status == "executed" and duration > 0:
        AGENT_TOOL_LATENCY.labels(tool).observe(duration)


def observe_agent_action(tool: str, event: str) -> None:
    """待确认操作生命周期：proposed / confirmed / edited / cancelled。"""
    AGENT_ACTIONS.labels(tool, event).inc()


def observe_agent_clarification(domain: str) -> None:
    """低置信度追问；domain 为建议的首选领域。"""
    AGENT_CLARIFICATIONS.labels(domain).inc()


def observe_request(module: str, method: str, status: int, duration: float) -> None:
    result = "denied" if status in (401, 403, 429) else "failed" if status >= 400 else "success"
    REQUESTS.labels(module, method, result).inc()
    LATENCY.labels(module).observe(duration)
