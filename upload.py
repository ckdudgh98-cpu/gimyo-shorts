#!/usr/bin/env python3
"""유튜브 자동 업로드

처음 한 번 (Cloud Shell):  python3 upload.py setup
  - 구글 클라우드 콘솔에서 만든 OAuth 클라이언트(유형: TV 및 입력 제한 기기)의 ID/비밀번호를 물어봄
  - 휴대폰으로 표시된 주소에 들어가 코드를 입력하고 채널 계정으로 허용
  - 로그인 정보는 Secret Manager(YOUTUBE_TOKEN)에 저장 -> 이후 영상이 만들어지면 자동 업로드
업로드 (Cloud Build가 자동 실행):  python3 upload.py out/영상.mp4 script.json
"""
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

SCOPE = "https://www.googleapis.com/auth/youtube"


def form_post(url, data):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode())
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode() or "{}")


def setup():
    print("구글 클라우드 콘솔 > API 및 서비스 > 사용자 인증 정보 > OAuth 클라이언트 ID (유형: TV 및 입력 제한 기기)")
    cid = input("클라이언트 ID: ").strip()
    secret = input("클라이언트 보안 비밀번호: ").strip()
    subprocess.run("gcloud services enable youtube.googleapis.com --quiet", shell=True)
    d = form_post("https://oauth2.googleapis.com/device/code", {"client_id": cid, "scope": SCOPE})
    if "device_code" not in d:
        sys.exit(f"실패: {d}")
    print(f"\n1) 이 주소를 여세요: {d['verification_url']}\n2) 이 코드를 입력하세요: {d['user_code']}\n"
          "3) '기묘한 기록' 채널 계정으로 로그인 후 허용 (확인되지 않은 앱 경고가 나오면 '고급 > 이동')\n기다리는 중...")
    while True:
        time.sleep(d.get("interval", 5))
        t = form_post("https://oauth2.googleapis.com/token", {
            "client_id": cid, "client_secret": secret, "device_code": d["device_code"],
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        if "refresh_token" in t:
            break
        if t.get("error") not in ("authorization_pending", "slow_down"):
            sys.exit(f"실패: {t}")
    val = json.dumps({"client_id": cid, "client_secret": secret, "refresh_token": t["refresh_token"]})
    p = subprocess.run("gcloud secrets versions add YOUTUBE_TOKEN --data-file=-", shell=True, input=val, text=True)
    if p.returncode != 0:
        subprocess.run("gcloud secrets create YOUTUBE_TOKEN --replication-policy=automatic", shell=True)
        subprocess.run("gcloud secrets versions add YOUTUBE_TOKEN --data-file=-", shell=True, input=val, text=True)
    print("완료! 이제 영상이 만들어지면 유튜브에 자동으로 올라갑니다 (기본: 비공개).")


def access_token(cred):
    t = form_post("https://oauth2.googleapis.com/token", {
        "client_id": cred["client_id"], "client_secret": cred["client_secret"],
        "refresh_token": cred["refresh_token"], "grant_type": "refresh_token"})
    if "access_token" not in t:
        sys.exit(f"유튜브 로그인 만료/실패: {t} -> Cloud Shell에서 python3 upload.py setup 다시 실행")
    return t["access_token"]


def upload(video, script_path):
    raw = os.environ.get("YOUTUBE_TOKEN", "").strip()
    if not raw or raw == "none":
        print("유튜브 업로드 설정 없음 -> 건너뜀 (python3 upload.py setup 으로 설정)")
        return
    cred = json.loads(raw)
    s = json.loads(Path(script_path).read_text(encoding="utf-8"))
    desc = s.get("yt_description", "")
    credits = Path(video).with_name(Path(video).stem + "_credits.txt")
    if credits.exists():
        desc += "\n\n" + credits.read_text(encoding="utf-8")
    if s.get("sources"):
        desc += "\n\n[참고 자료]\n" + "\n".join(s["sources"])
    desc += "\n\n※ 일부 장면은 AI로 재연한 이미지입니다.\n#shorts #미스터리 #기묘한기록"
    meta = {"snippet": {"title": s.get("title", "")[:100], "description": desc[:4900],
                        "tags": s.get("tags", [])[:15], "categoryId": "27", "defaultLanguage": "ko"},
            "status": {"privacyStatus": s.get("privacy", os.environ.get("YT_PRIVACY", "private")),
                       "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}
    tok = access_token(cred)
    req = urllib.request.Request(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
        data=json.dumps(meta).encode(), method="POST",
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8",
                 "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(Path(video).stat().st_size)})
    with urllib.request.urlopen(req, timeout=60) as r:
        loc = r.headers["Location"]
    put = urllib.request.Request(loc, data=Path(video).read_bytes(), method="PUT",
                                 headers={"Authorization": f"Bearer {tok}", "Content-Type": "video/mp4"})
    with urllib.request.urlopen(put, timeout=900) as r:
        res = json.load(r)
    print(f"유튜브 업로드 완료: https://youtube.com/shorts/{res['id']}  (공개 상태: {res['status']['privacyStatus']})")
    print("유튜브 스튜디오 앱에서 확인 후 공개로 바꾸세요.")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "setup":
        setup()
    elif len(sys.argv) == 3:
        upload(sys.argv[1], sys.argv[2])
    else:
        sys.exit(__doc__)
