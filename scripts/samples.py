#!/usr/bin/env python3
"""Make short MP3 samples so the hosts' voices can be chosen by ear.

Google Cloud Text-to-Speech (needs GOOGLE_TTS_API_KEY): asks Google for every voice it has for
Taiwan Mandarin (cmn-TW) and makes one sample per voice, at the show's speaking rate.
The list, with each voice's gender, is written to samples/voices.txt.
VARIANTS adds pitch and speed variations of the WaveNet voices (files named variant_...).

Azure (only if AZURE_SPEECH_KEY and AZURE_SPEECH_REGION are set and still work): one sample each of
the current hosts' voices, so the two can be compared side by side.
"""
import base64
import json
import os
from pathlib import Path

import requests

CONFIG = json.loads((Path(__file__).resolve().parent.parent / "config.json").read_text(encoding="utf-8"))
TEXT = ("早安，歡迎收聽通勤晨報，今天是十二月十五日星期二。"
        "據中央社報導，台積電上個月營收約新台幣兩千六百億元，年增百分之三十。"
        "我們每天會整理台灣與國際新聞、美股與台股、匯率和半導體產業的消息，"
        "已經確認的事實才當事實講，傳聞會直接說明是傳聞。"
        "那我們先來看今天的第一則新聞吧！")

# Pitch is in semitones (-20 to +20); 1.05 is the show's normal speed.
VARIANTS = [
    ("cmn-TW-Wavenet-A", 2, 1.05), ("cmn-TW-Wavenet-A", 4, 1.05), ("cmn-TW-Wavenet-A", -2, 1.05),
    ("cmn-TW-Wavenet-A", 2, 1.12),
    ("cmn-TW-Wavenet-B", -2, 1.05), ("cmn-TW-Wavenet-B", -4, 1.05), ("cmn-TW-Wavenet-B", 2, 1.05),
    ("cmn-TW-Wavenet-B", -2, 1.12),
    ("cmn-TW-Wavenet-C", -2, 1.05), ("cmn-TW-Wavenet-C", -4, 1.05), ("cmn-TW-Wavenet-C", 2, 1.05),
    ("cmn-TW-Wavenet-C", -2, 1.12),
]

out = Path("samples")
out.mkdir(exist_ok=True)
ok = 0

# ---------- Google ----------
gkey = os.environ.get("GOOGLE_TTS_API_KEY", "").strip()
if gkey:
    g = CONFIG["google"]
    headers = {"X-Goog-Api-Key": gkey}
    r = requests.get("https://texttospeech.googleapis.com/v1/voices",
                     params={"languageCode": g["language_code"]}, headers=headers, timeout=60)
    voices, info = [], {}
    if r.status_code != 200:
        print(f"Google voice list failed: HTTP {r.status_code} {r.text[:300]}")
    else:
        found = [v for v in r.json().get("voices", []) if g["language_code"] in v.get("languageCodes", [])]
        voices = sorted(v["name"] for v in found)
        info = {v["name"]: v.get("ssmlGender", "?") for v in found}
        (out / "voices.txt").write_text("".join(f"{n}\t{info[n]}\n" for n in voices), encoding="utf-8")
        print(f"Google has {len(voices)} {g['language_code']} voices: {', '.join(voices)}")
    for name in voices:
        body = {
            "input": {"text": TEXT},
            "voice": {"languageCode": g["language_code"], "name": name},
            "audioConfig": {"audioEncoding": "MP3", "speakingRate": g["speaking_rate"]},
        }
        r = requests.post("https://texttospeech.googleapis.com/v1/text:synthesize",
                          headers=headers, json=body, timeout=60)
        if r.status_code == 200:
            label = f"google_{name}_{info[name].lower()}"
            (out / f"{label}.mp3").write_bytes(base64.b64decode(r.json()["audioContent"]))
            print(f"OK   {label}")
            ok += 1
        else:
            print(f"SKIP {name}: HTTP {r.status_code} {r.text[:150]}")
    # Variations of the WaveNet voices: (voice, pitch in semitones, speaking rate)
    for name, pitch, rate in VARIANTS:
        body = {
            "input": {"text": TEXT},
            "voice": {"languageCode": g["language_code"], "name": name},
            "audioConfig": {"audioEncoding": "MP3", "speakingRate": rate, "pitch": pitch},
        }
        r = requests.post("https://texttospeech.googleapis.com/v1/text:synthesize",
                          headers=headers, json=body, timeout=60)
        label = f"variant_{name}_pitch{pitch:+g}_rate{rate:g}"
        if r.status_code == 200:
            (out / f"{label}.mp3").write_bytes(base64.b64decode(r.json()["audioContent"]))
            print(f"OK   {label}")
            ok += 1
        else:
            print(f"SKIP {label}: HTTP {r.status_code} {r.text[:150]}")
else:
    print("GOOGLE_TTS_API_KEY not set: skipping Google samples")

# ---------- Azure (current voices, for comparison) ----------
akey = os.environ.get("AZURE_SPEECH_KEY", "").strip()
region = os.environ.get("AZURE_SPEECH_REGION", "").strip().lower().replace(" ", "")
if akey and region:
    url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
    headers = {
        "Ocp-Apim-Subscription-Key": akey,
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": CONFIG["output_format"],
        "User-Agent": "morning-podcast",
    }
    for host, voice in CONFIG["voices"].items():
        ssml = (f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="zh-TW">'
                f'<voice name="{voice}"><prosody rate="{CONFIG["speaking_rate"]}">{TEXT}</prosody></voice></speak>')
        r = requests.post(url, headers=headers, data=ssml.encode("utf-8"), timeout=60)
        if r.status_code == 200 and len(r.content) > 1000:
            (out / f"azure_{host}_{voice}.mp3").write_bytes(r.content)
            print(f"OK   azure {host} {voice}")
            ok += 1
        else:
            print(f"SKIP azure {voice}: HTTP {r.status_code} {r.text[:150]}")

if not ok:
    raise SystemExit("no samples produced")
