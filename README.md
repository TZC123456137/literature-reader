# 文献阅读助手

上传一篇 PDF，就这一篇提问：**总结提纲 · 画思维导图 · 按页追问**。

一个跑在本机的单文档深度阅读工具：只读你上传的那一篇。

---

## 功能

| 能力 | 说明 |
|---|---|
| **总结提纲** | 基于原文生成结构化摘要，原文没有的内容会写「原文未提及」，不编造 |
| **思维导图** | 把内容整理成层级结构渲染成图，图片只在内存里，不写磁盘 |
| **连续追问** | 支持「它」「刚才那段」这类指代，记得住上文 |
| **按页提问** | 「第 45 页讲了什么」，长文档也能定点读取 |
| **流式输出** | 边生成边显示；思考过程可见，正式回答开始时自动收起 |
| **语义检索** | 文字版 PDF 可「哪一章讲了 XX」，返回页码后再精读 |

## 环境要求

- Windows 10 / 11
- Python **3.12**（[下载地址](https://www.python.org/downloads/)，安装时勾选 *Add Python to PATH*）
- 一个 DeepSeek API Key（[申请地址](https://platform.deepseek.com/api_keys)）

## 快速开始

```text
1. 安装 Python 3.12
2. 双击 启动.bat          ← 首次会自动安装依赖，约 5-10 分钟
3. 浏览器自动打开 http://localhost:8501
4. 左侧「0. API 设置」填入自己的 API Key
5. 上传 PDF，开始提问
```

API Key 保存在 `C:\Users\<你>\.literature_agent\config.json`，**不会写进项目目录**，换电脑或重装也不会丢在项目里。

## 可以这样问

```text
帮我生成这篇论文的总结提纲
第三页第二段讲了什么
第 40 到 45 页讲了什么
虚拟存储器这一章的重点是什么        （需要语义检索）
按刚才的提纲画一张思维导图
这个方法有什么局限
```

## 适用的 PDF

| 类型 | 处理方式 |
|---|---|
| 文字版 PDF（论文、电子书） | 直接读文字层，语义检索可用 |
| 图片型 PDF（扫描件、PPT 导出） | 走按页 OCR 通道，每页约 1–3 秒 |

图片型 PDF 可以点侧边栏「为图片型 PDF 建抽样索引」，之后能按内容定位到大致页码。

## 数据与隐私

- 上传的 PDF 只放在系统临时目录，不留在项目里
- 索引和 OCR 缓存在 `C:\Users\<你>\.literature_agent\`，删掉会自动重建
- API Key 只存在本机，代码里没有任何硬编码密钥
- 项目不联网检索文献，只把你给的文件发给模型

## 目录结构

```
tools/          工具层：读 PDF、画思维导图、文档内检索
  pdf_reader.py   文字层优先，图片页按需 OCR
  plotter.py      层级结构 → 横向树图
  registry.py     工具注册表（名字、描述、参数）
core/
  prompt.py       系统提示词
  agent.py        ReAct 循环 + 流式输出 + 多轮记忆
  config.py       用户级配置（API Key）
rag/
  embed.py        切片 + 向量索引（按文件内容哈希缓存）
  search.py       文档内语义检索
frontend.py       Streamlit 界面
启动.bat          一键启动（自动装依赖）
```

## 常见问题

**Q：启动.bat 的窗口瞬间关闭？**
在终端里手动跑 `py -3.12 -m streamlit run frontend.py`，报错信息会直接显示出来。

**Q：第一次提问要等多久？**
首次会下载向量模型 `bge-small-zh-v1.5`（约 100 MB），之后不再下载。国内网络可先设：

```powershell
$env:HF_ENDPOINT = "https://hf-mirror.com"
```

**Q：图片型 PDF 要额外装什么？**
OCR 引擎：`py -3.12 -m pip install rapidocr-onnxruntime`

**Q：一直提示「端口被占用」？**
```powershell
netstat -ano | findstr :8501
taskkill /F /PID <上面查到的PID>
```

**Q：回答偏离主题，或者频繁画图？**
检查 `core/prompt.py` 是否被改动过，里面的「只做用户要求的事」那一段是约束模型行为的关键。

## 适用范围

- 运行环境为 Windows 10 / 11
- 一次深入阅读一篇 PDF，聚焦单个文档
- 扫描版 PDF 的识别质量取决于原图清晰度，公式与表格的还原程度受版面影响
- 按内容定位适用于文字版 PDF；图片型 PDF 使用按页提问

## License

MIT
