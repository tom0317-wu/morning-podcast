#!/usr/bin/env python3
"""Make a short MP3 for each Taiwan Mandarin voice so the hosts' voices can be chosen by ear."""
import os
from pathlib import Path

import requests

VOICES = ["zh-TW-HsiaoChenNeural", "zh-TW-HsiaoYuNeural", "zh-TW-YunJheNeural"]
TEXT = ("早安，歡迎收聽通勤晨報，這是一段試聽音檔。"
        "我們每天會整理台灣與國際新聞、美股與台股、匯率和半導體產業的消息，"
        "已經確認的事實才當事實講，傳聞會直接說明是傳聞。")

region = os.environ["AZURE_SPEECH_REGION"].strip().lower().replace(" ", "")
url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
headers = {
    "Ocp-Apim-Subscription-Key": os.environ["AZURE_SPEECH_KEY"],
    "Content-Type": "application/ssml+xml",
    "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
    "User-Agent": "morning-podcast",
}
Path("samples").mkdir(exist_ok=True)
for v in VOICES:
    ssml = (f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="zh-TW">'
            f'<voice name="{v}">{TEXT}</voice></speak>')
    r = requests.post(url, headers=headers, data=ssml.encode("utf-8"), timeout=60)
    if r.status_code != 200:
        raise SystemExit(f"{v}: Azure error {r.status_code} {r.text[:200]}")
    Path(f"samples/{v}.mp3").write_bytes(r.content)
    print(f"{v}: {len(r.content)} bytes")
