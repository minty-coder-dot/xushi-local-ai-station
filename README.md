# 虚室 · 本地离线 AI 工作站

一台 Mac 上的完整离线 AI 系统：离线、零 API 费用、数据全在自己硬盘上。

「虚室」取自「虚室生白」——它是容器，不绑定任何具体模型。三档模型随时切换，长期记忆跨会话，Agent 在沙箱里干活，还能离线生成 Word/PPT/Excel/PDF/图片等 23 种文件。

> 当前版本 v1.5.0 · macOS + Apple Silicon · **16GB 内存是最低下限**，内存越大可跑越大的模型

> **关于维护**：这是作者自用的个人工具，公开只是出于纯粹的利他——希望能帮到有同样需求的人。
> 它是个人项目，不是有人值守的产品：**不承诺定期维护、不保证兼容未来的 macOS 版本、不提供技术支持**。
> 用得上就拿去改， fork 自由；有问题欢迎提 issue，但什么时候看、修不修，全看作者心情和时间。

---

## 这是什么

不是聊天网页套壳，是一套本地服务栈：

- **三个模型档**：9B 日常（快、不烫）/ 14B 强力（慢、吃内存）/ 9B 智能体（工具调用强）
- **四个本地端口**：8081 主模型、8090 向量检索、2333 记忆服务、8082 带记忆代理，全绑 `127.0.0.1`
- **长期记忆**：跨会话隔离、语义检索、软删除回收站
- **Agent**：原生工具调用，默认窄档、可选宽档，工作区沙箱 + 环境清空
- **文档工具箱**：23 个命令，离线生成 Word/PPT/Excel/PDF/图片/二维码，OCR、语音转写、网页转 MD、中文词频
- **统一配置**：一个 `config.json` 管所有端口、模型、参数、路径
- **图形面板**：自制 .app，六个按钮操作全部功能

---

## 架构

```
虚室/
├── 虚室.app / *.command     入口层（面板 + 启动/停止/Agent）
├── 内部零件/
│   ├── config.json          唯一配置源
│   ├── scripts/             核心代码（12 个 py）
│   ├── models/              模型权重（4 个 gguf，19GB）
│   ├── runtime/             llama.cpp
│   ├── venv-reme/           记忆系统环境
│   ├── venv-docs/           文档工具环境
│   ├── reme-workspace/      记忆库
│   ├── whisper-models/      语音模型
│   ├── agent_workspace/     Agent 的工作房间
│   └── 历史备份/ 杂项归档/   回滚点与旧文件
└── 说明文档/                本文档 + 版本记录
```

**设计原则**：所有路径从脚本自身位置推算（相对定位），整个文件夹可以搬到任何地方。配置单一数据源，改一处全链条生效。

---

## 搭建步骤

假设你有一台 Apple Silicon Mac。**16GB 内存是最低下限**（跑 9B 档），内存越大可配置越大的模型；至少 30GB 空闲空间。

### 1. 准备环境

```bash
xcode-select --install          # 若未装命令行工具
brew install ffmpeg tesseract python-tk@3.12   # 语音/OCR + 面板用的正常 Tk
python3 --version                 # 需要 3.10+
```

> 面板用 tkinter，会优先挑带正常 Tk 的 Python。macOS 系统 Python 自带的 Tcl/Tk 8.5 有渲染 bug（控件显示为空白），务必装 `brew install python-tk@3.12`——面板启动脚本会自动找到它。没有 Homebrew 时退回系统 Python，但界面会空白。

### 2. 获取代码

```bash
git clone <仓库地址> 虚室
cd 虚室
```

### 3. 下载模型

建 `内部零件/models/`，下载这些 gguf（可按需要只下部分）：

| 用途 | 文件 | 大小 | 来源 |
|---|---|---|---|
| 9B 日常 | `Qwen3.5-9B-Q4_K_M.gguf` | 5.4G | Qwen/Qwen3.5-GGUF |
| 14B 强力 | `Qwen3-14B-Q4_K_M.gguf` | 8.3G | Qwen/Qwen3-GGUF |
| Agent | `MiMo-V2.6-Distill-Qwen-9B-Q4_K_M.gguf` | 5.2G | XiaomiMiMo/MiMo-V2.6-Distill-Qwen-9B |
| 向量 | `bge-small-zh-v1.5-q8_0.gguf` | 25M | FlagOpen/FlagEmbedding |

用 huggingface-cli 或 hf-mirror 下载。**只需 9B 日常档的话，只下第一个 + 向量即可。**

**内存决定你能跑哪个档**（统一配置里可换更大的模型，改文件名/alias 即可，脚本不用动）：

| 内存 | 可跑模型 | 说明 |
|---|---|---|
| **16GB（最低下限）** | 9B 系列（日常 / Agent） | 本项目的默认配置，实测流畅；14B 能加载但吃满内存、偏慢 |
| 24GB | 14B 档 | 复杂推理更从容 |
| 32GB+ | 更大模型（如 32B） | 换 gguf 文件 + 改 `config.json` 的模型文件名/alias，架构不用动 |

内存越大，可选模型上限越高——项目本身不锁死在 9B，这套服务栈能撑更大模型。

### 4. 准备运行时

下载 llama.cpp 的 Apple Silicon 预编译包，解压到 `内部零件/runtime/llama-b13002/`，确保 `llama-server` 可执行文件在里头。

### 5. 建 Python 环境

```bash
python3 -m venv 内部零件/venv-reme
内部零件/venv-reme/bin/pip install -r 内部零件/requirements-reme.txt

python3 -m venv 内部零件/venv-docs
内部零件/venv-docs/bin/pip install -r 内部零件/requirements-docs.txt
```

### 6. 配置与启动

- 打开 `内部零件/config.json`，确认端口、模型文件名、路径符合你的情况
- 双击 `启动.command`，按提示选模型档（回车=9B日常 / 14 / m）
- 双击 `虚室.app` 或 `控制面板.command` 打开面板
- 面板六个按钮：启动 / 停止 / 打开 Agent / 记忆整理 / 打开浏览器 / 查看 Agent 产物

> 首次启动若提示权限不足，检查 .command 是否有执行权限：`chmod +x *.command`。

---

## 使用要点

**日常聊天**：面板开浏览器 → 8081（不带记忆）或 8082（带记忆）。

**Agent 干活**：面板「打开 Agent」→ 选窄档（回车）或宽档（w）→ 输入任务。产物在 `内部零件/agent_workspace/`，面板「查看 Agent 产物」可直接打开。

**生成文档**（仅宽档）：直接说"生成一份 XX Word 文档"或"把这段录音转文字"。Agent 会调 `docs_tool.py`。23 个命令见 `内部零件/scripts/文档工具说明.md`。

---

## 安全边界（务必读）

**这套系统不联网、不给 Agent 联网权限**——这是最重要的安全属性。提示词注入攻击（网页里藏指令让 AI 外泄数据）在离线环境下不成立。

但必须诚实说明：

1. **Agent 的沙箱是字符串级白名单，不是 OS 沙箱**。它拦命令怎么写（绝对路径、网络工具、危险语法），但不拦脚本内部代码。宽档下 `python3 -c` 写的任意代码能读当前账号可读的文件。
2. **宽档做了环境清空**：看不到 API key、MCP token，HOME 重定向到工作区——缓解但未消除上面的缺口。
3. **别用它处理不可信内容**（来路不明的网页/文档再让它执行）。
4. **它适合自己用**，不建议直接分发给陌生人当"安全沙箱"产品。

详见 `说明文档/使用说明-从头读我.txt`。

---

## 许可证

**代码**：MIT · 详见 [LICENSE](LICENSE)

**随附模型**（再分发须保留各自许可证文本）：

| 组件 | 许可证 | 说明 |
|---|---|---|
| Qwen3.5 / Qwen3 系列 | Apache-2.0 | 可商用再分发，附 LICENSE + 保留署名；不授予商标权 |
| MiMo-V2.6-Distill-Qwen-9B | MIT | 可商用再分发；基座 Qwen3.5 的 Apache-2.0 声明也须保留 |
| bge-small-zh | Apache-2.0 | 同上 |
| llama.cpp | MIT | 保留声明 |
| Python 依赖库 | 各自 MIT/BSD/Apache | 见各库 LICENSE |

完整许可证文本见 `说明文档/THIRD_PARTY_LICENSES.md`。

---

## 已知局限

- 仅 Apple Silicon macOS（llama.cpp 二进制平台相关）
- Agent 12 步上限 / 16K 上下文；长任务要拆成小任务
- tiny 语音模型有同音字误差；OCR 对清晰印刷体准、对手写模糊图差
- 自制 .app 未签名，首次打开可能需在系统设置里放行
- 还在快速迭代中，不适合当稳定产品分发

---

## 致谢

模型来自 Qwen 团队、小米 MiMo 团队、FlagOpen；推理用 llama.cpp；记忆系统基于 ReMe。本项目是个人学习与工作流实践，非官方产品。
