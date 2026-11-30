#!/usr/bin/env python3
"""Make short MP3 samples so the hosts' voices can be chosen by ear.

Each entry: (file label, voice name, language to speak, prosody attributes).
Multilingual voices are asked to speak zh-TW via <lang>; their accent may still lean Mainland,
so listen for retroflex sounds before choosing one. Voices the account cannot use are skipped.
"""
import os
from pathlib import Path

import requests

SAMPLES = [
    ("01_HsiaoChen", "zh-TW-HsiaoChenNeural", None, None),
    ("02_HsiaoYu", "zh-TW-HsiaoYuNeural", None, None),
    ("03_HsiaoYu_pitch+8_rate+8", "zh-TW-HsiaoYuNeural", None, 'pitch="+8%" rate="+8%"'),
    ("04_HsiaoYu_pitch-5_rate+3", "zh-TW-HsiaoYuNeural", None, 'pitch="-5%" rate="+3%"'),
    ("05_YunJhe_male", "zh-TW-YunJheNeural", None, None),
    ("06_Xiaoxiao_multilingual_zhTW", "zh-CN-XiaoxiaoMultilingualNeural", "zh-TW", None),
    ("07_Xiaochen_multilingual_zhTW", "zh-CN-XiaochenMultilingualNeural", "zh-TW", None),
    ("08_Xiaoyu_multilingual_zhTW", "zh-CN-XiaoyuMultilingualNeural", "zh-TW", None),
    ("09_Xiaochen_DragonHD", "zh-CN-Xiaochen:DragonHDLatestNeural", "zh-TW", None),
    ("10_Ava_multilingual_zhTW", "en-US-AvaMultilingualNeural", "zh-TW", None),
]
TEXT = ("早安，歡迎收聽通勤晨報，這是一段試聽音檔。"
        "我們每天會整理台灣與國際新聞、美股與台股、匯率和半導體產業的消息，"
        "已經確認的事實才當事實講，傳聞會直接說明是傳聞。"
        "那我們先來看今天的第一則新聞吧！")

region = os.environ["AZURE_SPEECH_REGION"].strip().lower().replace(" ", "")
url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
headers = {
    "Ocp-Apim-Subscription-Key": os.environ["AZURE_SPEECH_KEY"],
    "Content-Type": "application/ssml+xml",
    "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
    "User-Agent": "morning-podcast",
}
Path("samples").mkdir(exist_ok=True)
ok = 0
for label, voice, lang, prosody in SAMPLES:
    body = TEXT
    if prosody:
        body = f"<prosody {prosody}>{body}</prosody>"
    if lang:
        body = f'<lang xml:lang="{lang}">{body}</lang>'
    ssml = (f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
            f'xmlns:mstts="https://www.w3.org/2001/mstts" xml:lang="zh-TW">'
            f'<voice name="{voice}">{body}</voice></speak>')
    r = requests.post(url, headers=headers, data=ssml.encode("utf-8"), timeout=60)
    if r.status_code == 200 and len(r.content) > 1000:
        Path(f"samples/{label}.mp3").write_bytes(r.content)
        print(f"OK   {label}: {len(r.content)} bytes")
        ok += 1
    else:
        print(f"SKIP {label}: HTTP {r.status_code} {r.text[:150]}")
if not ok:
    raise SystemExit("no samples produced")
