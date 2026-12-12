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
# 브라우저는 한 번만 설치 (이미 있으면 건너뜀)
if ! ls -d ~/.cache/ms-playwright/chromium* >/dev/null 2>&1; then
  python3 -m playwright install chromium || true
fi
# API 키는 Secret Manager에서 가져와 환경변수로 넣음
for S in GEMINI_API_KEY FAL_KEY PIXABAY_KEY; do
  V=$(gcloud secrets versions access latest --secret=$S 2>/dev/null || echo none)
  export $S="$V"
done
mkdir -p work out cache
# 이미 만든 영상은 건너뜀 (FORCE=1 이면 다시 만듦)
NAME=$(basename "$SCRIPT" .json)
if [ -f "out/$NAME.mp4" ] && [ "${FORCE:-0}" != "1" ]; then
  echo "이미 만든 영상이 있어서 건너뜀: out/$NAME.mp4 (다시 만들려면 FORCE=1 bash shell_run.sh $SCRIPT)"
  exit 0
fi
# 버킷에 저장된 이전 음성·이미지 캐시를 가져와서 재사용 (있을 때만)
gsutil -m -q rsync -r "gs://shorts-$PROJECT_ID/cache" cache 2>/dev/null || true
python3 pipeline.py "$SCRIPT"
# 새로 만든 캐시를 버킷에 올려 다음 번에 재사용
gsutil -m -q rsync -r cache "gs://shorts-$PROJECT_ID/cache" 2>/dev/null || true
echo "완성: out/ 폴더 확인 (업로드는 직접)"
