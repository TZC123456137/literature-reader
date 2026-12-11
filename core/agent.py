"""ReAct 循环 + function calling 的动作格式。

保留 ReAct 的三件事：
    - 每轮模型先用自然语言写思考（存在 assistant 消息的 content 里）；
    - 想 → 做 → 看 交替进行，工具结果回填后继续；
    - 推理链完整留在 memory 里，可打印、可展示给用户。

借用 function calling 的三件事：
    - 动作是结构化对象（name + arguments + id），不用正则解析；
    - 一次可以请求多个工具，结果按 tool_call_id 精确配对；
    - 漏回结果会被 API 拒绝，不会静默丢动作。

流式输出：模型每吐一段文字就通过 on_event 回调通知调用方，
前端可以边生成边显示，不用等整段完成。
"""

import json
import os
from pathlib import Path

from openai import OpenAI

from core.prompt import REACT_SYSTEM_PROMPT
from tools import Tools

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MAX_STEPS = 8
MAX_FAILS = 2  # 同一个工具连续失败这么多次就停下
MAX_MEMORY_MESSAGES = 20  # memory 太长就裁掉最早的几轮，避免上下文爆炸


def _trim_memory(memory):
    """太长时丢掉最早的几轮，但只在「用户提问」处切，保证 tool_calls 与结果不被拆散。"""
    if len(memory) <= MAX_MEMORY_MESSAGES:
        return memory
    for i in range(len(memory) - 1, 0, -1):
        if memory[i].get("role") == "user" and len(memory) - i <= MAX_MEMORY_MESSAGES - 1:
            return [memory[0]] + memory[i:]
    return memory


def _load_env():
    """把 .env 读进 os.environ，已存在的变量不覆盖。"""
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

    # 用户在前端填的配置优先级更高，会覆盖 .env
    try:
        from core.config import apply

        apply()
    except Exception:
        pass


def _call_llm(memory, on_delta=None):
    """流式请求：边收边回调，返回 (完整文本, 工具调用列表)。"""
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise RuntimeError("没有找到 DEEPSEEK_API_KEY，检查项目根目录的 .env")

    client = OpenAI(
        api_key=api_key,
        base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
    )
    stream = client.chat.completions.create(
        model=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
        messages=memory,
        tools=[tool.schema() for tool in Tools.values()],
        temperature=0.0,
        max_tokens=2000,
        stream=True,
    )

    content = ""
    calls = {}
    for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta

        text = getattr(delta, "content", None)
        if text:
            content += text
            if on_delta:
                on_delta(content)

        for call in getattr(delta, "tool_calls", None) or []:
            index = call.index if call.index is not None else 0
            slot = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
            if call.id:
                slot["id"] = call.id
            fn = getattr(call, "function", None)
            if fn:
                if fn.name:
                    slot["name"] += fn.name
                if fn.arguments:
                    slot["arguments"] += fn.arguments

    return content, [calls[i] for i in sorted(calls)]


def _execute(name, args):
    """按名字找工具并执行，任何失败都折成一句可读的结果。"""
    tool = Tools.get(name)
    if tool is None:
        return f"错误：不存在名为 {name} 的工具，可用工具：{', '.join(Tools)}"
    try:
        return str(tool.function(**args))
    except TypeError as e:
        return f"错误：工具 {name} 的参数不对 —— {e}"
    except Exception as e:
        return f"错误：工具 {name} 执行失败 —— {type(e).__name__}: {e}"


def run(question: str, memory=None, on_event=None):
    """输入用户的问题，返回 (最终回答, memory)。

    on_event(kind, payload) 用来给界面推送进度，kind 有四种：
        "round_start"  payload = 第几轮
        "delta"        payload = 本轮已生成的完整文本（会反复调用，越来越长）
        "tool"         payload = (工具名, 参数 dict)
        "result"       payload = 工具返回的字符串

    memory 传 None 时内部新建；想支持多轮追问就把它传进来复用：

        answer, memory = run("总结这篇论文")
        answer, memory = run("第三部分展开说", memory)

    question 里需要带上当前文献的路径（由前端拼好），
    否则模型没有依据构造 read_pdf 的 filepath。
    """

    def emit(kind, payload=None):
        if not on_event:
            return
        try:
            on_event(kind, payload)
        except Exception:
            pass  # 界面出错不能影响主流程

    _load_env()

    if memory is None:
        memory = [{"role": "system", "content": REACT_SYSTEM_PROMPT}]
    memory = _trim_memory(memory)
    memory.append({"role": "user", "content": question})

    steps = 0
    fails = 0
    last_observation = ""

    while steps < MAX_STEPS:
        steps += 1
        emit("round_start", steps)

        try:
            content, calls = _call_llm(memory, lambda text: emit("delta", text))
        except Exception as e:
            return f"错误：调用模型失败 —— {type(e).__name__}: {e}", memory

        # 1) 模型的思考（ReAct 的 Thought）连同工具请求一起入记忆
        assistant_message = {"role": "assistant", "content": content}
        if calls:
            assistant_message["tool_calls"] = [
                {
                    "id": call["id"] or f"call_{i}",
                    "type": "function",
                    "function": {
                        "name": call["name"],
                        "arguments": call["arguments"] or "{}",
                    },
                }
                for i, call in enumerate(calls)
            ]
        memory.append(assistant_message)

        # 2) 没有工具请求 = 模型自己回答完了
        if not calls:
            answer = content.strip()
            return (answer or "错误：模型没有返回任何内容。"), memory

        # 3) 有工具请求就逐个执行，结果按 id 回填
        all_failed = True
        for i, call in enumerate(calls):
            try:
                args = json.loads(call["arguments"] or "{}")
            except json.JSONDecodeError as e:
                args = {}
                observation = f"错误：参数不是合法 JSON —— {e}"
            else:
                emit("tool", (call["name"], args))
                observation = _execute(call["name"], args)

            last_observation = observation
            emit("result", observation)
            if not observation.startswith("错误："):
                all_failed = False

            memory.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"] or f"call_{i}",
                    "content": observation,
                }
            )

        # 4) 连续失败就停，别让模型对着同一个错误反复试
        if all_failed:
            fails += 1
            if fails >= MAX_FAILS:
                return (
                    f"错误：工具连续 {fails} 次执行失败，已停止。最后一次结果：\n{last_observation}",
                    memory,
                )
        else:
            fails = 0

    return (
        f"错误：已经执行 {MAX_STEPS} 轮还没有得出结论。最后一次结果：\n{last_observation}",
        memory,
    )
