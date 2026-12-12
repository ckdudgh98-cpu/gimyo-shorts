#!/bin/bash
# Cloud Build 없이 Cloud Shell에서 바로 영상 만들기 (빌드 과금 없음)
# 사용법: bash shell_run.sh script_diatlov.json
set -e
SCRIPT="${1:?대본 파일 이름을 넣으세요 (예: script_diatlov.json)}"
cd "$(dirname "$0")"
PROJECT_ID=$(gcloud config get-value project 2>/dev/null)
export PROJECT_ID
# 처음 한 번만 설치 (이미 있으면 건너뜀)
if ! command -v ffmpeg >/dev/null || ! fc-list | grep -qi "Noto Sans CJK"; then
  sudo apt-get update -qq
  sudo apt-get install -y -qq ffmpeg fonts-noto-cjk >/dev/null
fi
python3 -c "import PIL, playwright" 2>/dev/null || pip install -q --user pillow playwright fal-client
python3 -m playwright install chromium >/dev/null 2>&1 || true
# API 키는 Secret Manager에서 가져와 환경변수로 넣음
for S in GEMINI_API_KEY FAL_KEY PIXABAY_KEY; do
  V=$(gcloud secrets versions access latest --secret=$S 2>/dev/null || echo none)
  export $S="$V"
done
mkdir -p work out cache
python3 pipeline.py "$SCRIPT"
echo "완성: out/ 폴더 확인 (업로드는 직접)"
