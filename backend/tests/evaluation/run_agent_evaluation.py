"""智能体工具选择评测：需要已配置的模型，未就绪时不能计为通过。

用法（在 backend/ 下）：
    python tests/evaluation/run_agent_evaluation.py
    python tests/evaluation/run_agent_evaluation.py --threshold 0.8

评测集只描述“应选择哪个工具 / 不应调用工具”，不访问数据库，也不写入业务数据。
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.agent.planner import plan_tool  # noqa: E402
from app.agent.registry import available_tools  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.llm.base import DataLevel  # noqa: E402
from app.llm.init_models import init_models  # noqa: E402
from app.models.user import UserRole  # noqa: E402

DATASET = Path(__file__).parent / "agent_tools.json"


def load_cases() -> list[dict]:
    return json.loads(DATASET.read_text(encoding="utf-8"))


def tools_for(role: str):
    # 评测只依赖角色，不读取任何账号或租户数据。
    return available_tools(SimpleNamespace(role=UserRole(role)))


async def evaluate(cases: list[dict]) -> list[dict]:
    results = []
    for case in cases:
        tools = tools_for(case["role"])
        try:
            plan = await plan_tool(case["question"], tools, data_level=DataLevel.PUBLIC)
            actual = (plan.name or None) if plan else None
            actual_domain = plan.domain if plan else None
        except Exception as exc:  # noqa: BLE001 - 评测失败要如实显示
            actual = f"error:{type(exc).__name__}"
            actual_domain = None
        expected_domain = case.get("domain")
        domain_ok = (
            case["expected_tool"] is None
            or expected_domain is None
            or actual_domain == expected_domain
        )
        results.append(
            {
                "id": case["id"],
                "role": case["role"],
                "expected": case["expected_tool"],
                "actual": actual,
                "expected_domain": expected_domain,
                "actual_domain": actual_domain,
                "passed": actual == case["expected_tool"] and domain_ok,
            }
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="智能体工具选择评测")
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.8,
        help="通过率下限（0-1），默认 0.8",
    )
    parser.add_argument(
        "--only",
        nargs="*",
        default=[],
        help="只运行指定用例编号",
    )
    args = parser.parse_args()
    if not settings.DASHSCOPE_API_KEY:
        print("未配置 DASHSCOPE_API_KEY，无法进行真实模型评测。")
        sys.exit(2)
    init_models()
    cases = load_cases()
    if args.only:
        cases = [case for case in cases if case["id"] in set(args.only)]
    results = asyncio.run(evaluate(cases))
    for item in results:
        mark = "PASS" if item["passed"] else "FAIL"
        print(
            f"[{mark}] {item['id']} ({item['role']}) "
            f"expected={item['expected']} actual={item['actual']} "
            f"domain={item['actual_domain']}"
        )
    passed = sum(1 for item in results if item["passed"])
    rate = passed / len(results) if results else 0
    print(f"\n通过 {passed}/{len(results)}，准确率 {rate:.0%}")
    if rate < args.threshold:
        sys.exit(1)


if __name__ == "__main__":
    main()
