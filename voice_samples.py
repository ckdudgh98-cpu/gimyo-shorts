#!/usr/bin/env python3
"""Cloud Shell에서 실행: 한국어 목소리 샘플을 만들어 저장소(버킷)에 올림 -> 휴대폰으로 들어 보고 고르기
사용: python3 voice_samples.py
고른 뒤: python3 voice_samples.py pick 번호
"""
import base64, json, os, subprocess, sys, urllib.request

LINE = "텐트는 안쪽에서 찢겨 있었습니다. 1959년 2월, 소련 우랄산맥. 그날 밤 아홉 명은 신발도 신지 않은 채 눈보라 속으로 뛰쳐나갔습니다."
VOICES = ["Algenib", "Enceladus", "Charon", "Orus", "Iapetus", "Rasalgethi", "Alnilam", "Sadaltager",
          "Schedar", "Umbriel", "Gacrux", "Kore"]


def sh(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True).stdout.strip()


project = sh("gcloud config get-value project 2>/dev/null") or "gimyo-render"
if len(sys.argv) == 3 and sys.argv[1] == "pick":
    v = f"ko-KR-Chirp3-HD-{VOICES[int(sys.argv[2]) - 1]}"
    json.dump({"voice": v}, open("voice.json", "w"))
    print(f"선택됨: {v}  (voice.json 저장) -> 이제 bash run.sh 를 실행하세요")
    sys.exit()

sh("gcloud services enable texttospeech.googleapis.com --quiet")
token = sh("gcloud auth print-access-token")
bucket = f"shorts-{project}"
os.makedirs("voice_samples", exist_ok=True)
for i, v in enumerate(VOICES, 1):
    name = f"ko-KR-Chirp3-HD-{v}"
    body = {"input": {"text": LINE}, "voice": {"languageCode": "ko-KR", "name": name},
            "audioConfig": {"audioEncoding": "MP3"}}
    req = urllib.request.Request("https://texttospeech.googleapis.com/v1/text:synthesize",
                                 data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {token}", "x-goog-user-project": project,
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = base64.b64decode(json.load(r)["audioContent"])
        path = f"voice_samples/{i:02d}_{v}.mp3"
        open(path, "wb").write(data)
        print(f"{i:2d}. {v} 완료")
    except Exception as e:
        print(f"{i:2d}. {v} 없음 ({str(e)[:60]})")
sh(f"gsutil -m -q cp voice_samples/*.mp3 gs://{bucket}/voice_samples/")
print("\n아래 주소에서 하나씩 눌러 들어 보세요:")
print(f"https://console.cloud.google.com/storage/browser/{bucket}/voice_samples?project={project}")
print("마음에 드는 번호를 고른 뒤: python3 voice_samples.py pick 번호")
