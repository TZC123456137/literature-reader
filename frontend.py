"""文献阅读助手 —— Streamlit 前端。

上传一篇 PDF，就这一篇提问：
    - 生成总结提纲
    - 生成思维导图（图片只存在内存里，直接显示，不写磁盘）
    - 追问某一段具体内容

启动： py -3.12 -m streamlit run frontend.py
"""

import tempfile
from pathlib import Path

import streamlit as st

from core.agent import run
from tools.plotter import get_image

st.set_page_config(page_title="文献阅读助手", layout="wide")


# ---------------------------------------------------------------- 会话状态
def init_state():
    if "tmpdir" not in st.session_state:
        # 上传的 PDF 放系统临时目录，不落到项目文件夹里
        st.session_state.tmpdir = tempfile.mkdtemp(prefix="reader_")
    st.session_state.setdefault("pdf_path", None)
    st.session_state.setdefault("pdf_name", None)
    st.session_state.setdefault("signature", None)
    st.session_state.setdefault("memory", None)
    st.session_state.setdefault("messages", [])
    st.session_state.setdefault("index_ok", None)
    st.session_state.setdefault("index_error", "")


def collect_images(memory, start):
    """从这一轮的 tool 结果里找出图片 key，取回字节。"""
    images = []
    for item in memory[start:]:
        if item.get("role") != "tool":
            continue
        content = (item.get("content") or "").strip()
        if content.startswith("绘制成功:"):
            png = get_image(content.split(":", 1)[1].strip())
            if png:
                images.append(png)
    return images


def collect_trace(memory, start):
    """把这一轮的思考、工具调用、工具结果整理成可读的几行。"""
    lines = []
    for item in memory[start:]:
        role = item.get("role")
        if role == "assistant":
            if item.get("content"):
                lines.append(f"思考：{item['content']}")
            for call in item.get("tool_calls") or []:
                fn = call["function"]
                lines.append(f"调用：{fn['name']}({fn['arguments']})")
        elif role == "tool":
            text = (item.get("content") or "").replace("\n", " ")
            lines.append(f"结果：{text[:200]}")
    return lines


def render_message(message):
    """把一条消息画到页面上：气泡 + 图片 + 思考过程。"""
    with st.chat_message(message["role"]):
        if message["role"] == "assistant" and message["content"].startswith("错误："):
            st.error(message["content"])
        else:
            st.markdown(message["content"])

        for png in message.get("images", []):
            st.image(png)

        if message.get("trace"):
            with st.expander("思考过程"):
                for line in message["trace"]:
                    st.text(line)


def ask(question):
    prompt = f"当前文献路径：{st.session_state.pdf_path}。{question}"

    st.session_state.messages.append({"role": "user", "content": question})
    render_message(st.session_state.messages[-1])

    # 流式显示区：模型每吐一段就重画一次
    box = st.empty()
    blocks = []  # 已结束的思考轮
    current = {"text": "", "notes": [], "is_answer": False}
    ANSWER_HINT = 40  # 一轮里连续输出超过这么多字、又没发起工具调用，就当它是正式回答

    def paint():
        if current["is_answer"]:
            # 已经开始输出正式回答：只显示回答，把上面的思考过程藏起来
            box.markdown(current["text"] + "▌")
            return

        parts = list(blocks)
        parts.extend(current["notes"])
        if current["text"]:
            parts.append(current["text"] + "▌")
        box.markdown("\n\n".join(parts) if parts else "思考中…")

    def on_event(kind, payload=None):
        if kind == "round_start":
            done = current["text"]
            if current["notes"]:
                done += "\n\n" + "\n".join(current["notes"])
            if done.strip():
                blocks.append(done)
            current["text"] = ""
            current["notes"] = []
            current["is_answer"] = False
        elif kind == "delta":
            current["text"] = payload
            if not current["notes"] and len(payload) >= ANSWER_HINT:
                current["is_answer"] = True
        elif kind == "tool":
            current["is_answer"] = False  # 这一轮是思考轮，把思考过程放回来
            current["notes"].append(f"> 正在调用 `{payload[0]}`")
        elif kind == "result":
            snippet = (payload or "").replace("\n", " ")[:60]
            current["notes"].append(f"> 返回：{snippet}…")
        paint()

    paint()

    try:
        answer, memory = run(prompt, st.session_state.memory, on_event=on_event)
    except Exception as e:
        answer, memory = f"错误：{type(e).__name__}: {e}", st.session_state.memory

    box.empty()
    st.session_state.memory = memory

    # memory 可能被裁剪过，所以从「这一轮的问题」往后找，而不是用固定下标
    start = 0
    for i, item in enumerate(memory):
        if item.get("role") == "user" and item.get("content") == prompt:
            start = i

    st.session_state.messages.append(
        {
            "role": "assistant",
            "content": answer,
            "images": collect_images(memory, start),
            "trace": collect_trace(memory, start),
        }
    )
    # 原地画出正式消息，不重跑整个脚本（重跑会闪一下黑）
    render_message(st.session_state.messages[-1])


# ---------------------------------------------------------------- 侧边栏
init_state()

with st.sidebar:
    st.subheader("0. API 设置")
    from core import config as api_config

    api_config.apply()

    if api_config.api_key_ready():
        st.caption("✅ 已配置 DeepSeek API Key")
    else:
        st.warning("还没配置 API Key，填一个才能用")

    with st.expander("填写 / 修改", expanded=not api_config.api_key_ready()):
        key_input = st.text_input(
            "DeepSeek API Key", type="password", placeholder="sk-..."
        )
        base_input = st.text_input(
            "接口地址（可留空）", placeholder="https://api.deepseek.com"
        )
        if st.button("保存", use_container_width=True):
            api_config.save(
                {"DEEPSEEK_API_KEY": key_input.strip(), "DEEPSEEK_BASE_URL": base_input.strip()}
            )
            api_config.apply()
            st.success("已保存")
            st.rerun()

    st.divider()
    st.subheader("1. 选择论文")
    uploaded = st.file_uploader("上传 PDF", type=["pdf"], label_visibility="collapsed")
    build_index_now = st.checkbox(
        "上传后立即建立语义索引",
        value=True,
        help=(
            "建好之后模型能自己定位内容（问「哪一章讲了什么」才用得上）。\n"
            "只读文字层，几秒完成，不做 OCR。\n"
            "图片型 PDF 的索引会是空的，这时只能按页提问。"
        ),
    )

    if uploaded is not None:
        signature = f"{uploaded.name}|{uploaded.size}"
        if signature != st.session_state.signature:
            path = Path(st.session_state.tmpdir) / uploaded.name
            path.write_bytes(uploaded.getbuffer())

            if build_index_now:
                with st.spinner("检查索引…"):
                    try:
                        # 延迟导入，避免启动就加载 torch
                        from rag.embed import ensure_indexed

                        # ensure_indexed 会先算内容哈希，建过就直接复用，不会重建
                        ensure_indexed(path)
                        st.session_state.index_ok = True
                    except Exception as e:
                        st.session_state.index_ok = False
                        st.session_state.index_error = f"{type(e).__name__}: {e}"
            else:
                # 不建索引：语义检索第一次被用到时会自动补建
                st.session_state.index_ok = None

            st.session_state.pdf_path = str(path)
            st.session_state.pdf_name = uploaded.name
            st.session_state.signature = signature
            st.session_state.memory = None      # 换文档必须重置对话
            st.session_state.messages = []
            st.rerun()

    if st.session_state.pdf_name:
        st.success(f"已加载：{st.session_state.pdf_name}")
        if st.session_state.index_ok is False:
            st.warning(
                "索引没建成（" + st.session_state.index_error + "）。"
                "语义检索可能不可用，但直接读原文仍然可以。"
            )
        if st.button("为图片型 PDF 建抽样索引", use_container_width=True):
            with st.spinner("抽样识别中，147 页大约 1 分钟…"):
                try:
                    from rag.embed import sample_index

                    n = sample_index(st.session_state.pdf_path)
                    st.success(f"完成，写入 {n} 块。现在可以按内容找大致页码了")
                except Exception as e:
                    st.error(f"失败：{type(e).__name__}: {e}")

        if st.button("清空对话", use_container_width=True):
            st.session_state.memory = None
            st.session_state.messages = []
            st.rerun()

    st.divider()
    st.caption(
        "支持的能力：总结提纲、思维导图、按页/按段提问。\n\n"
        "上传的文件只放在系统临时目录，思维导图只存在内存里。"
    )

# ---------------------------------------------------------------- 主区域
st.title("文献阅读助手")

if not api_config.api_key_ready():
    st.info("先在左边「0. API 设置」里填一个 DeepSeek API Key，然后就能用了。")
    st.stop()

if not st.session_state.pdf_name:
    st.info("先在左边选择一篇 PDF，然后就可以就这一篇提问了。")
    st.stop()

# 空对话时给几个起手式（只记录意图，真正提问放到历史下面，流式内容才会出现在对话末尾）
pending = None
if not st.session_state.messages:
    st.caption("可以从这里开始：")
    col1, col2 = st.columns(2)
    if col1.button("生成总结提纲", use_container_width=True):
        pending = "帮我生成这篇论文的总结提纲"
    if col2.button("生成思维导图", use_container_width=True):
        pending = "帮我生成这篇论文的思维导图"

# 先画历史
for message in st.session_state.messages:
    render_message(message)

# 再处理这次的新问题
question = st.chat_input("就这篇论文提问…") or pending
if question:
    ask(question)
