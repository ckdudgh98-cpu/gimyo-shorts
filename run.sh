#!/bin/bash
# 사용법 (Cloud Shell에서):  bash run.sh            -> script_diatlov.json 으로 영상 제작
#                          bash run.sh 다른대본.json -> 다른 대본으로 영상 제작
# 처음 한 번만 fal.ai 키와 Gemini 키를 물어봅니다.
set -e
SCRIPT=${1:-script_diatlov.json}
PROJECT=$(gcloud config get-value project 2>/dev/null)
if [ -z "$PROJECT" ]; then PROJECT=gimyo-render; gcloud config set project "$PROJECT" --quiet >/dev/null 2>&1; fi
if [ -z "$PROJECT" ]; then
  echo "프로젝트가 선택되지 않았습니다. 콘솔 위쪽에서 프로젝트를 고른 뒤 다시 실행하세요."; exit 1
fi
PN=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
BUCKET="shorts-$PROJECT"

echo "[1/5] 필요한 기능 켜는 중..."
gcloud services enable cloudbuild.googleapis.com secretmanager.googleapis.com storage.googleapis.com texttospeech.googleapis.com aiplatform.googleapis.com --quiet
for SA in "$PN@cloudbuild.gserviceaccount.com" "$PN-compute@developer.gserviceaccount.com"; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$SA" \
    --role=roles/serviceusage.serviceUsageConsumer --condition=None --quiet >/dev/null 2>&1 || true
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$SA" \
    --role=roles/aiplatform.user --condition=None --quiet >/dev/null 2>&1 || true
done

echo "[2/5] API 키 확인 중..."
for NAME in FAL_KEY GEMINI_API_KEY PIXABAY_KEY; do
  gcloud secrets describe "$NAME" >/dev/null 2>&1 || \
    gcloud secrets create "$NAME" --replication-policy=automatic --quiet >/dev/null
  if [ -z "$(gcloud secrets versions list "$NAME" --filter='state:ENABLED' --format='value(name)' --limit=1 2>/dev/null)" ]; then
    [ "$NAME" = "PIXABAY_KEY" ] && echo "(Pixabay 키가 없으면 그냥 엔터 -> 실제 영상 없이 진행)"
    read -r -s -p "$NAME 값을 붙여넣고 엔터: " VAL; echo
    [ -z "$VAL" ] && VAL=none
    printf '%s' "$VAL" | gcloud secrets versions add "$NAME" --data-file=- --quiet >/dev/null
  fi
  for SA in "$PN@cloudbuild.gserviceaccount.com" "$PN-compute@developer.gserviceaccount.com"; do
    gcloud secrets add-iam-policy-binding "$NAME" --member="serviceAccount:$SA" \
      --role=roles/secretmanager.secretAccessor --quiet >/dev/null 2>&1 || true
  done
done

# 유튜브 업로드 설정 자리 (설정 전에는 none -> 업로드 건너뜀)
gcloud secrets describe YOUTUBE_TOKEN >/dev/null 2>&1 || { gcloud secrets create YOUTUBE_TOKEN --replication-policy=automatic --quiet >/dev/null; printf none | gcloud secrets versions add YOUTUBE_TOKEN --data-file=- --quiet >/dev/null; }
for SA in "$PN@cloudbuild.gserviceaccount.com" "$PN-compute@developer.gserviceaccount.com"; do
  gcloud secrets add-iam-policy-binding YOUTUBE_TOKEN --member="serviceAccount:$SA" \
    --role=roles/secretmanager.secretAccessor --quiet >/dev/null 2>&1 || true
done

echo "[3/5] 영상 저장소 확인 중..."
if ! gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1; then
  gcloud storage buckets create "gs://$BUCKET" --location=asia-northeast3 --quiet
fi
for SA in "$PN@cloudbuild.gserviceaccount.com" "$PN-compute@developer.gserviceaccount.com"; do
  gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$SA" \
    --role=roles/storage.objectAdmin --quiet >/dev/null 2>&1 || true
done

echo "[4/5] 영상 만드는 중... (5~15분 걸릴 수 있어요)"
gcloud builds submit --config cloudbuild.yaml \
  --substitutions=_SCRIPT="$SCRIPT",_BUCKET="$BUCKET" .

echo "[5/5] 완료!"
echo "아래 주소를 크롬에서 열어 영상을 내려받으세요:"
echo "https://console.cloud.google.com/storage/browser/$BUCKET/videos?project=$PROJECT"
