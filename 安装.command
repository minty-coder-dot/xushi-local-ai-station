#!/bin/zsh
# 虚室 · 傻瓜式安装器
# 双击即装：Homebrew 依赖、两个 Python venv、llama.cpp 运行时。
# 模型权重太大（5-19GB），最后打印下载命令让你自己选档。
set -e
set -o pipefail   # 管道中任一命令失败都要触发 set -e，别让 tail 吞掉错误
D="${0:A:h}"
X="$D/内部零件"
cd "$D" || exit 1

echo ""
echo "================================================"
echo " 虚室 · 安装器"
echo " 预计 10-20 分钟，需要网络。中途别关窗口。"
echo "================================================"
echo ""

# --- 0. 前置检查 ---
if [ "$(uname -m)" != "arm64" ]; then
  echo "⚠️  检测到不是 Apple Silicon。llama.cpp 预编译包是 arm64 的，"
  echo "   Intel Mac 需自行编译 llama.cpp。继续可能失败。"
fi

if ! command -v brew >/dev/null 2>&1; then
  echo "未安装 Homebrew。请先到 https://brew.sh 安装，再双击本文件。"
  echo "（复制这行到终端：/bin/bash -c \"\$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)\"）"
  exit 1
fi
echo "✅ Homebrew 已就绪"

# Homebrew 的 bin 可能不在双击窗口的 PATH 里，补上
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

# --- 1. 系统依赖 ---
echo ""
echo "[1/5] 安装系统依赖（ffmpeg / tesseract / python-tk）..."
if ! xcode-select -p >/dev/null 2>&1; then
  echo "安装 Xcode 命令行工具（可能弹系统窗口，按提示确认）..."
  xcode-select --install 2>/dev/null || true
  echo "等命令行工具装好（装完按回车；取消的话建议重新运行本脚本）"
  read -r _ 2>/dev/null || true
  if ! xcode-select -p >/dev/null 2>&1; then
    echo "❌ 命令行工具未就绪，brew 依赖可能装不上。请先装好再运行本脚本。"
    exit 1
  fi
fi
brew install ffmpeg tesseract python-tk@3.12 python@3.12 2>&1 | tail -5

# 确认 Tk 版本（面板渲染的关键）
PY=/opt/homebrew/bin/python3.12
if ! "$PY" -c "import tkinter; assert tkinter.TkVersion >= 8.6" 2>/dev/null; then
  echo "❌ Tk 没装好，面板会空白。请重跑 brew install python-tk@3.12"
  exit 1
fi
echo "✅ 系统依赖就绪（Tk $("$PY" -c 'import tkinter;print(tkinter.TkVersion)')）"

# --- 2. Python venv ---
echo ""
echo "[2/5] 建 Python 环境（记忆 + 文档工具）..."
# 不只查文件存在，还要能真的运行——Python 升级后 venv 符号链接会断
for V in venv-reme venv-docs; do
  VP="$X/$V/bin/python"
  if [ ! -x "$VP" ] || ! "$VP" -c "import sys" >/dev/null 2>&1; then
    echo "  重建 $V ..."
    rm -rf "$X/$V"
    "$PY" -m venv "$X/$V"
  fi
done
echo "✅ venv 已就绪"

# --- 3. 装 Python 依赖 ---
echo ""
echo "[3/5] 装 Python 依赖（首次较久，10-20 分钟）..."
"$X/venv-reme/bin/pip" install -q -r "$X/requirements-reme.txt" 2>&1 | tail -3
echo "  ✅ 记忆环境依赖完成"
"$X/venv-docs/bin/pip" install -q -r "$X/requirements-docs.txt" 2>&1 | tail -3
echo "  ✅ 文档工具依赖完成"

# --- 4. llama.cpp 运行时 ---
echo ""
echo "[4/5] 下载 llama.cpp 运行时（Apple Silicon 预编译包）..."
RT="$X/runtime/llama-b13002"
if [ -x "$RT/llama-server" ]; then
  echo "  ✅ 已存在，跳过"
else
  mkdir -p "$X/runtime"
  cd "$X/runtime"
  ASSET="llama-b13002-bin-macos-arm64.tar.gz"
  URL="https://github.com/ggml-org/llama.cpp/releases/download/b13002/$ASSET"
  echo "  下载 $ASSET ..."
  curl -fL --retry 3 -o "$ASSET" "$URL" || { echo "❌ 下载失败，请手动下载 $URL 并解压到 $RT"; exit 1; }
  mkdir -p llama-b13002
  tar -xzf "$ASSET" -C llama-b13002 --strip-components=1
  chmod +x llama-b13002/llama-server 2>/dev/null || true
  rm -f "$ASSET"
  echo "  ✅ llama.cpp 就绪"
fi

# --- 5. 中文 OCR 语言包 ---
echo ""
echo "[5/5] 装 OCR 中文语言包..."
brew install tesseract-lang 2>&1 | tail -3 || echo "  ⚠️  语言包可选，跳过不影响主功能"

# --- 完成 ---
echo ""
echo "================================================"
echo " ✅ 安装完成！下一步：下载模型"
echo "================================================"
echo ""
echo "模型权重太大（5-19GB），请自己选档下载。最少只需 9B + 向量："
echo ""
echo '  cd 内部零件/models'
echo '  hf download Qwen/Qwen3.5-GGUF Qwen3.5-9B-Q4_K_M.gguf --local-dir .'
echo '  hf download FlagOpen/FlagEmbedding bge-small-zh-v1.5-q8_0.gguf --local-dir .'
echo ""
echo "（装 hf 工具：pip install -U huggingface_hub；国内设 HF_ENDPOINT=https://hf-mirror.com）"
echo "语音转写另需：hf download Systran/faster-whisper-tiny --local-dir 内部零件/whisper-models/tiny"
echo ""
echo "下完模型后：双击 启动.command → 双击 控制面板.command"
echo ""
