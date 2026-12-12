#!/usr/bin/env python3
"""Cloud Shell에서 실행: 목소리 샘플 만들기 -> 휴대폰으로 들어 보고 고르기
사용: python3 voice_samples.py          (Gemini-TTS: 톤 지시 가능, 사람 같은 목소리)
      python3 voice_samples.py pick 번호
"""
import base64, json, os, subprocess, sys, urllib.request

LINES = ("텐트는 안쪽에서 찢겨 있었습니다.\n1959년 2월, 소련 우랄산맥. 기온은 영하 30도에 가까웠습니다.\n"
         "더 이상한 건, 세 사람이 텐트 쪽을 향한 채 발견됐다는 겁니다.\n"
         "아홉 명을 신발도 없이 눈보라 속으로 내몬, 그날 밤,")
PROMPT = ("기묘한 미스터리 다큐멘터리 내레이터. 낮고 어둡고 담담하게, 긴장감 있게 이어서 읽어. "
          "각 줄이 끝날 때마다 1초 정도 쉬어. 마지막 줄은 아주 낮고 느리게, 속삭이듯 소름 돋게, 끝을 흐리며.")
VOICES = ["Algenib", "Charon", "Enceladus", "Orus", "Iapetus", "Fenrir", "Schedar", "Sadaltager",
          "Rasalgethi", "Umbriel", "Gacrux", "Kore"]
MODEL = "gemini-2.5-pro-tts"


def sh(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True).stdout.strip()


project = sh("gcloud config get-value project 2>/dev/null") or "gimyo-render"
if len(sys.argv) == 3 and sys.argv[1] == "pick":
    v = VOICES[int(sys.argv[2]) - 1]
    json.dump({"engine": "gemini", "voice": v, "model": MODEL}, open("voice.json", "w"))
    print(f"선택됨: {v} ({MODEL})  -> 이제 bash run.sh 를 실행하세요")
    sys.exit()

sh("gcloud services enable texttospeech.googleapis.com --quiet")
token = sh("gcloud auth print-access-token")
bucket = f"shorts-{project}"
os.makedirs("voice_samples", exist_ok=True)
sh("rm -f voice_samples/*")
for i, v in enumerate(VOICES, 1):
    body = {"input": {"text": LINES, "prompt": PROMPT},
            "voice": {"languageCode": "ko-KR", "name": v, "model_name": MODEL},
            "audioConfig": {"audioEncoding": "MP3"}}
    req = urllib.request.Request("https://texttospeech.googleapis.com/v1/text:synthesize",
                                 data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {token}", "x-goog-user-project": project,
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=240) as r:
            data = base64.b64decode(json.load(r)["audioContent"])
        open(f"voice_samples/g{i:02d}_{v}.mp3", "wb").write(data)
        print(f"{i:2d}. {v} 완료")
    except urllib.error.HTTPError as e:
        print(f"{i:2d}. {v} 실패 ({e.code}: {e.read().decode()[:120]})")
sh(f"gsutil -m -q rm gs://{bucket}/voice_samples/** 2>/dev/null")
sh(f"gsutil -m -q cp voice_samples/*.mp3 gs://{bucket}/voice_samples/")
print("\n아래 주소에서 g01~g12를 하나씩 눌러 들어 보세요:")
print(f"https://console.cloud.google.com/storage/browser/{bucket}/voice_samples?project={project}")
print("마음에 드는 번호를 고른 뒤: python3 voice_samples.py pick 번호")
