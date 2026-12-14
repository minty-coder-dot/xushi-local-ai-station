#!/bin/zsh
# 记忆整理：从对话原文抽取值得长期记的事，先看草稿，再决定是否写入。
D="${0:A:h:h}"
X="$D/内部零件"
for _p in /opt/homebrew/bin /usr/local/bin; do
  [ -x "$_p/python3" ] && export PATH="$_p:$PATH"
done
DAILY="$X/reme-workspace/daily"
DIGEST="$X/reme-workspace/digest"
mkdir -p "$DIGEST"

echo ""
echo "记忆整理"
echo "=============================="
echo "从过去的对话里抽出值得长期记的事，生成草稿。"
echo "草稿只是候选，不进记忆库；你看过之后自己决定采用。"
echo ""

if ! curl -sS --max-time 2 http://127.0.0.1:8081/health 2>/dev/null | grep -q ok; then
  echo "本地模型没在运行。先双击顶层「启动.command」选不带记忆，再回来。"
  read -r "?按回车退出..."
  exit 1
fi

while true; do
  echo ""
  echo "1) 生成草稿（只读，不动记忆库）"
  echo "2) 查看已有草稿"
  echo "3) 采用草稿到某个会话（写进记忆库）"
  echo "4) 删除草稿（不满意就删掉，重新生成）"
  echo "5) 退出"
  echo "提示：草稿是普通 .md 文件，也能直接用文本编辑器改内容再采用。"
  echo -n "选一个数字: "
  read -r CHOICE

  case "$CHOICE" in
    1)
      echo ""
      echo "正在整理，可能要几十秒 ..."
      python3 "$X/scripts/memory_digest.py"
      ;;
    2)
      echo ""
      DRAFTS=("${(@f)$(find "$DIGEST" -maxdepth 1 -name '候选-*.md' | sort -r)}")
      if [ ${#DRAFTS[@]} -eq 0 ] || [ -z "$DRAFTS[1]" ]; then
        echo "还没有草稿。先选 1 生成。"
      else
        echo "已有草稿："
        for i in {1..${#DRAFTS[@]}}; do
          echo "  $i) ${DRAFTS[$i]:t}"
        done
        echo -n "看哪份？(数字): "
        read -r IDX
        if [[ "$IDX" =~ ^[0-9]+$ ]] && [ "$IDX" -ge 1 ] && [ "$IDX" -le ${#DRAFTS[@]} ]; then
          echo ""
          echo "========== ${DRAFTS[$IDX]:t} =========="
          cat "$DRAFTS[$IDX]"
          echo "=========================================="
        else
          echo "无效序号。"
        fi
      fi
      ;;
    3)
      echo ""
      DRAFTS=("${(@f)$(find "$DIGEST" -maxdepth 1 -name '候选-*.md' | sort -r)}")
      if [ ${#DRAFTS[@]} -eq 0 ] || [ -z "$DRAFTS[1]" ]; then
        echo "还没有草稿。先选 1 生成。"
      else
        echo "采用哪份草稿："
        for i in {1..${#DRAFTS[@]}}; do
          echo "  $i) ${DRAFTS[$i]:t}"
        done
        echo -n "选序号: "
        read -r IDX
        if [[ ! "$IDX" =~ ^[0-9]+$ ]] || [ "$IDX" -lt 1 ] || [ "$IDX" -gt ${#DRAFTS[@]} ]; then
          echo "无效序号。"
          continue
        fi
        SRC="$DRAFTS[$IDX]"
        echo -n "写进哪个会话名？(回车=日常): "
        read -r SESSION
        SESSION="${SESSION:-日常}"
        SAFE=$(echo "$SESSION" | sed -E 's/[^[:alnum:]_一-龥-]/-/g' | cut -c1-40)
        if [ -z "$SAFE" ]; then
          echo "会话名不合法，未写入。"
          continue
        fi
        STAMP=$(basename "$SRC" .md)
        STAMP="${STAMP#候选-}"
        TODAY=$(date +%Y-%m-%d)
        TARGET="$DAILY/$TODAY/${SAFE}--digest-${STAMP}.md"
        mkdir -p "$DAILY/$TODAY"
        cp "$SRC" "$TARGET"
        echo ""
        echo "已写入记忆：${SESSION} 会话"
        echo "文件：$TARGET"
        echo "下次该会话提问时即可检索到。"
      fi
      ;;
    4)
      echo ""
      DRAFTS=("${(@f)$(find "$DIGEST" -maxdepth 1 -name '候选-*.md' | sort -r)}")
      if [ ${#DRAFTS[@]} -eq 0 ] || [ -z "$DRAFTS[1]" ]; then
        echo "没有可删的草稿。"
      else
        echo "选择要删除的草稿："
        for i in {1..${#DRAFTS[@]}}; do
          echo "  $i) ${DRAFTS[$i]:t}"
        done
        echo -n "选序号: "
        read -r IDX
        if [[ ! "$IDX" =~ ^[0-9]+$ ]] || [ "$IDX" -lt 1 ] || [ "$IDX" -gt ${#DRAFTS[@]} ]; then
          echo "无效序号。"
          continue
        fi
        DEL="$DRAFTS[$IDX]"
        echo ""
        echo "即将删除：${DEL}"
        echo "这只是草稿候选文件，删掉不影响已写入的记忆。"
        echo -n "确认删除？(输入 y 确认，其它取消): "
        read -r CONFIRM
        if [ "$CONFIRM" = "y" ] || [ "$CONFIRM" = "Y" ]; then
          rm "$DEL" && echo "已删除。"
        else
          echo "已取消，没删。"
        fi
      fi
      ;;
    5)
      echo "已退出。"
      break
      ;;
    *)
      echo "只认 1/2/3/4/5。"
      ;;
  esac
done
