import json
import logging
from typing import Protocol
from urllib.parse import urlsplit

from langchain_core.exceptions import OutputParserException
from langchain_openai import ChatOpenAI
from openai import APIConnectionError, APIStatusError, APITimeoutError
from pydantic import BaseModel, ValidationError

from .models import Audit
from .prompts import BASE, PROMPTS

logger = logging.getLogger(__name__)
STEP_LABELS = {
    "plan": "内容规划", "draft": "双页生成", "audit": "事实核查",
    "decide": "审稿决策", "revise": "结构修订", "repair": "定向修订", "polish": "英文润色",
}
AUDIT_EXAMPLE = (
    '{"claims":[{"page":"product","quote":"The item is made of cotton.",'
    '"paths":["F001"],"verdict":"supported","reason":"The material matches the source."}]}'
)


class Model(Protocol):
    def complete[T: BaseModel](self, step: str, schema: type[T], data: dict) -> T: ...


class LiveModel:
    def __init__(self, model: str, key: str, base_url: str):
        self.deepseek = urlsplit(base_url).hostname == "api.deepseek.com"
        # DeepSeek 的指定工具调用需要关闭思考模式。
        extra_body = {"thinking": {"type": "disabled"}} if self.deepseek else None
        self.client = ChatOpenAI(
            model=model, api_key=key, base_url=base_url, timeout=120, max_retries=1,
            use_responses_api=False, extra_body=extra_body,
        )

    def complete[T: BaseModel](self, step: str, schema: type[T], data: dict) -> T:
        instruction = f"{BASE}\n{PROMPTS[step]}"
        references: dict[str, str] = {}
        if step == "audit":
            # 审稿只复制简短的证据编号，程序负责还原真实 JSON 路径。
            data = data.copy()
            facts = data.pop("facts")
            references = {f"F{index:03d}": path for index, path in enumerate(facts, 1)}
            data["fact_sources"] = [
                {"id": identifier, "path": path, "value": facts[path]}
                for identifier, path in references.items()
            ]
        payload = json.dumps(data, ensure_ascii=False)
        label = STEP_LABELS[step]

        for attempt in range(2):
            # 第一步，DeepSeek 事实核查直接使用 JSON 输出，减小长列表的工具调用解析开销。
            use_json = self.deepseek and (step == "audit" or attempt == 1)
            try:
                if use_json:
                    system = f"{instruction}\nReturn one JSON object matching this JSON Schema:\n{json.dumps(schema.model_json_schema())}"
                    if step == "audit":
                        system += f"\nIllustrative JSON only. Use the actual claims in the supplied pages:\n{AUDIT_EXAMPLE}"
                    if attempt:
                        system += "\nThe previous output could not be parsed. Return a complete JSON object with every required field."
                    reply = self.client.bind(response_format={"type": "json_object"}).invoke([
                        ("system", system), ("human", payload),
                    ])
                    if not isinstance(reply.content, str) or not reply.content.strip():
                        raise OutputParserException("Empty JSON response.")
                    parsed = schema.model_validate_json(reply.content)
                else:
                    call = self.client.with_structured_output(schema, method="function_calling", strict=False, include_raw=True)
                    reply = call.invoke([("system", instruction), ("human", payload)])
                    parsed = reply["parsed"]
                    if not isinstance(parsed, schema):
                        error = reply["parsing_error"]
                        raise OutputParserException(type(error).__name__ if error else "Missing tool output.")
                if isinstance(parsed, Audit):
                    for claim in parsed.claims:
                        claim.paths = [references.get(path, path) for path in claim.paths]
                return parsed
            except (ValidationError, OutputParserException) as error:
                # 第二步，只重试格式错误。日志记录阶段与错误类型，避免暴露原始响应和密钥。
                logger.warning("Structured response rejected step=%s format=%s attempt=%d parser=%s",
                               step, "json" if use_json else "tool", attempt + 1, type(error).__name__)
            except APITimeoutError:
                raise RuntimeError(f"「{label}」等待模型响应超时，请重试。") from None
            except APIConnectionError:
                raise RuntimeError(f"「{label}」无法连接模型服务，请检查网络后重试。") from None
            except APIStatusError as error:
                status = error.status_code
                guidance = {
                    401: "请在设置中检查 API Key。",
                    402: "请检查模型账户余额。",
                    403: "请检查模型账户权限。",
                    429: "请求达到速率限制，请稍后重试。",
                }.get(status, "请稍后重试。")
                raise RuntimeError(f"「{label}」模型返回 HTTP {status}。{guidance}") from None

        raise RuntimeError(f"「{label}」两次返回的内容均未通过结构校验，请重试本次运行。")
