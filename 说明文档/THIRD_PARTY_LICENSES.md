# 第三方组件许可证汇总

本项目自身代码用 MIT 许可（见根目录 LICENSE）。以下第三方组件各有独立许可，再分发时须遵守各自条款。

## 模型权重

### Qwen3.5-9B / Qwen3-14B / bge-small-zh — Apache License 2.0

- 版权：Copyright 2024 Alibaba Cloud（Qwen 系列）
- 允许：商用、再分发、修改、闭源集成
- 义务：
  - 随附 Apache-2.0 许可证全文
  - 保留版权声明与署名
  - 修改过的文件须显著标注修改
  - 含专利授权条款（发起专利诉讼则终止）
  - **不授予商标使用权**——不得宣传为"Qwen 官方产品"
- 全文：http://www.apache.org/licenses/LICENSE-2.0

### MiMo-V2.6-Distill-Qwen-9B — MIT

- 来源：小米 MiMo 团队，基于 Qwen3.5-9B（Apache-2.0）监督微调
- 允许：商用、再分发、修改、闭源集成
- 义务：
  - 保留 MIT 版权与许可声明
  - **同时保留上游 Qwen3.5-9B 的 Apache-2.0 声明**（它是 Apache 基座的衍生作品）
- 官方模型卡：https://huggingface.co/XiaomiMiMo/MiMo-V2.6-Distill-Qwen-9B

## 运行时

### llama.cpp — MIT

- 允许：商用、再分发、修改
- 义务：保留版权与许可声明
- 项目：https://github.com/ggml-org/llama.cpp

## Python 依赖库

两个 venv 的依赖清单见：
- `内部零件/requirements-docs.txt`（文档工具箱，48 个包）
- `内部零件/requirements-reme.txt`（记忆系统，146 个包）

主要库许可证：

| 库 | 许可证 |
|---|---|
| python-docx, python-pptx, openpyxl, reportlab | MIT / BSD |
| pypdf, beautifulsoup4, Pillow | BSD / MIT / HPIL |
| matplotlib, numpy, jieba | PSF-based / BSD / MIT |
| faster-whisper, ctranslate2, onnxruntime | MIT / Apache-2.0 / MIT |
| markdown, PyYAML, Jinja2, qrcode | BSD / MIT |
| agentscope（ReMe 依赖） | Apache-2.0 |

各库的完整许可证随 pip 安装位于 `site-packages/<包名>-<版本>.dist-info/LICENSE*`。

## 许可证合规清单（若再分发）

- [ ] 本项目 LICENSE（MIT）随附
- [ ] 本文件（THIRD_PARTY_LICENSES.md）随附
- [ ] Qwen 模型目录附 Apache-2.0 全文
- [ ] MiMo 模型目录附 MIT 声明 + 上游 Qwen Apache-2.0 声明
- [ ] llama.cpp 附 MIT 声明
- [ ] venv 内各库 dist-info 的 LICENSE 文件保留（pip 安装自带）
- [ ] 宣传材料不冒用 Qwen / 小米官方名义
