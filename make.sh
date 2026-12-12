#!/bin/bash
# 주제 한 줄로 끝까지:  bash make.sh "1872 메리 셀레스트호"
#   대본 자동 작성(사실 조사 포함) -> 영상 제작 -> (설정했다면) 유튜브 업로드
set -e
TOPIC="$*"
[ -z "$TOPIC" ] && { echo '사용법: bash make.sh "주제"'; exit 1; }
PROJECT=$(gcloud config get-value project 2>/dev/null); [ -z "$PROJECT" ] && gcloud config set project gimyo-render --quiet >/dev/null 2>&1
gcloud services enable aiplatform.googleapis.com --quiet
# 무료 AI Studio 키를 Secret Manager에서 가져옴 (없으면 Vertex로 대신 시도)
GEMINI_API_KEY=$(gcloud secrets versions access latest --secret=GEMINI_API_KEY 2>/dev/null || echo none)
export GEMINI_API_KEY
python3 write_script.py "$TOPIC" | tee /tmp/write_script.log
FILE=$(grep '^SCRIPT_FILE=' /tmp/write_script.log | tail -1 | cut -d= -f2)
[ -z "$FILE" ] && { echo "대본 작성 실패"; exit 1; }
bash run.sh "$FILE"
