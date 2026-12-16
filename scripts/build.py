#!/usr/bin/env python3
"""Turn episode scripts into MP3 files (Google Cloud Text-to-Speech or Azure Speech, set by
"tts_provider" in config.json or the TTS_PROVIDER env var) and rebuild the podcast RSS feed.

Usage:
  python scripts/build.py synth episodes/2026-12-01.md out/2026-12-01.mp3
  python scripts/build.py feed site      # write site/feed.xml + site/keep.txt from episodes/index.json
  python scripts/build.py ssml episodes/2026-12-01.md   # print SSML chunks (no API call)

Script format (episodes/YYYY-MM-DD.md):
  ---
  title: 12/1（二）通勤晨報
  summary: 一句話摘要
  ---
  Peggy：早安……
  Johnny：……（停頓）……
Lines that do not start with a host name are ignored (headings, notes, source lists).
"""
import base64
import json
import os
import re
import sys
import time
from datetime import datetime, timezone, timedelta
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape

import requests

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
TPE = timezone(timedelta(hours=8))


# ---------- parsing ----------

def parse_script(path):
    text = Path(path).read_text(encoding="utf-8")
    meta = {}
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        text = text[m.end():]
    hosts = "|".join(map(re.escape, CONFIG["voices"]))
    pat = re.compile(rf"^\**({hosts})\**\s*[：:]\s*(.+)$")
    turns = []
    for raw in text.splitlines():
        mm = pat.match(raw.strip())
        if mm and mm.group(2).strip():
            turns.append((mm.group(1), mm.group(2).strip()))
    if not turns:
        raise SystemExit(f"No host lines found in {path}")
    return meta, turns


def turn_to_ssml(text):
    text = re.sub(r"\*\*|__|`", "", text)  # strip markdown emphasis
    parts = re.split(r"（停頓）|\(停頓\)", text)
    return '<break time="600ms"/>'.join(escape(p) for p in parts)


def build_chunks(turns):
    """Group turns into SSML documents under the per-request character budget."""
    limit = CONFIG["max_chars_per_request"]
    rate = CONFIG["speaking_rate"]
    pause = CONFIG["pause_between_turns_ms"]
    chunks, cur, size = [], [], 0
    for host, text in turns:
        piece = (f'<voice name="{CONFIG["voices"][host]}"><prosody rate="{rate}">'
                 f'{turn_to_ssml(text)}<break time="{pause}ms"/></prosody></voice>')
        if cur and size + len(text) > limit:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(piece)
        size += len(text)
    if cur:
        chunks.append(cur)
    return ['<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
            'xml:lang="zh-TW">' + "".join(c) + "</speak>" for c in chunks]


# ---------- synthesis ----------

def provider():
    return (os.environ.get("TTS_PROVIDER") or CONFIG.get("tts_provider", "azure")).strip().lower()


def post_with_retry(label, send):
    """Call send() until it returns audio bytes; retry on rate limits and server errors."""
    for attempt in range(6):
        r = send()
        if r.status_code == 200:
            return r
        if r.status_code in (429, 500, 502, 503, 504):
            wait = 10 * (attempt + 1)
            print(f"  {label} got {r.status_code}, retry in {wait}s")
            time.sleep(wait)
            continue
        raise SystemExit(f"TTS error {r.status_code} on {label}: {r.text[:300]}")
    raise SystemExit(f"{label} failed after retries")


def azure_requests(turns):
    key = os.environ["AZURE_SPEECH_KEY"]
    region = os.environ["AZURE_SPEECH_REGION"].strip().lower().replace(" ", "")
    url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
    headers = {
        "Ocp-Apim-Subscription-Key": key,
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": CONFIG["output_format"],
        "User-Agent": "morning-podcast",
    }
    for ssml in build_chunks(turns):
        yield lambda ssml=ssml: requests.post(url, headers=headers, data=ssml.encode("utf-8"), timeout=120), 3


def split_long(text, limit):
    """Split one turn at sentence ends so each piece stays under `limit` characters."""
    if len(text) <= limit:
        return [text]
    pieces, cur = [], ""
    for sent in re.split(r"(?<=[。！？；…])", text):
        if cur and len(cur) + len(sent) > limit:
            pieces.append(cur)
            cur = ""
        while len(sent) > limit:  # a single very long sentence: cut at a comma, else hard cut
            cut = max(sent.rfind("，", 0, limit), sent.rfind("、", 0, limit))
            cut = cut + 1 if cut > 0 else limit
            pieces.append(sent[:cut])
            sent = sent[cut:]
        cur += sent
    if cur:
        pieces.append(cur)
    return pieces


def google_requests(turns):
    """One request per turn (or per piece of a long turn): Google allows 5,000 bytes per request,
    and a Chinese character is 3 bytes, so pieces are kept to max_chars_per_request characters."""
    g = CONFIG["google"]
    key = os.environ["GOOGLE_TTS_API_KEY"].strip()
    url = "https://texttospeech.googleapis.com/v1/text:synthesize"
    headers = {"X-Goog-Api-Key": key, "Content-Type": "application/json; charset=utf-8"}
    pause = CONFIG["pause_between_turns_ms"]
    for host, text in turns:
        pieces = split_long(re.sub(r"\*\*|__|`", "", text), g["max_chars_per_request"])
        for i, piece in enumerate(pieces):
            tail = f'<break time="{pause}ms"/>' if i == len(pieces) - 1 else ""
            body = {
                "input": {"ssml": f"<speak>{turn_to_ssml(piece)}{tail}</speak>"},
                "voice": {"languageCode": g["language_code"], "name": g["voices"][host]},
                "audioConfig": {"audioEncoding": "MP3", "speakingRate": g["speaking_rate"],
                                "pitch": g.get("pitch", {}).get(host, 0)},
            }
            yield lambda body=body: requests.post(url, headers=headers, json=body, timeout=120), 0.3


def audio_bytes(r):
    if provider() == "google":
        return base64.b64decode(r.json()["audioContent"])
    return r.content


def mp3_seconds(path):
    try:
        from mutagen.mp3 import MP3
        return int(round(MP3(path).info.length))
    except Exception as e:  # mutagen missing or file unreadable: estimate from the bitrate
        print(f"  (duration estimated from bitrate: {e})")
        return int(Path(path).stat().st_size * 8 / (CONFIG["bitrate_kbps"] * 1000))


def synth(script_path, out_path):
    meta, turns = parse_script(script_path)
    name = provider()
    calls = list(google_requests(turns) if name == "google" else azure_requests(turns))
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    total_chars = sum(len(t) for _, t in turns)
    print(f"{name}: {len(turns)} turns, {total_chars} chars, {len(calls)} requests")
    with out.open("wb") as f:
        for i, (send, gap) in enumerate(calls, 1):
            data = audio_bytes(post_with_retry(f"request {i}/{len(calls)}", send))
            f.write(data)
            if i % 20 == 0 or i == len(calls):
                print(f"  {i}/{len(calls)} ok")
            time.sleep(gap)
    size = out.stat().st_size
    seconds = mp3_seconds(out)
    print(f"wrote {out} ({size} bytes, ~{seconds // 60} min)")
    return meta, size, seconds, total_chars


# ---------- feed ----------

def rebuild_feed(out_dir):
    """Write feed.xml for the newest KEEP episodes into out_dir, plus keep.txt listing their dates.

    The MP3s are served by GitHub Pages from <site>/episodes/<date>.mp3 (no redirects, so
    podcast apps can stream and seek reliably); the workflow copies them in from the releases.
    """
    idx_path = ROOT / "episodes" / "index.json"
    episodes = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.exists() else []
    episodes.sort(key=lambda e: e["date"], reverse=True)
    episodes = episodes[:CONFIG.get("episodes_in_feed", 14)]
    owner, repo = CONFIG["github_owner"], CONFIG["github_repo"]
    site = f"https://{owner}.github.io/{repo}/"
    items = []
    for e in episodes:
        pub = datetime.fromisoformat(e["date"]).replace(hour=6, tzinfo=TPE)
        mp3 = f"{site}episodes/{e['date']}.mp3"
        dur = e.get("seconds", 0)
        items.append(f"""    <item>
      <title>{escape(e['title'])}</title>
      <description>{escape(e.get('summary', ''))}</description>
      <guid isPermaLink="false">morning-podcast-{e['date']}</guid>
      <pubDate>{format_datetime(pub)}</pubDate>
      <enclosure url="{mp3}" length="{e['bytes']}" type="audio/mpeg"/>
      <itunes:duration>{dur // 3600:02d}:{dur % 3600 // 60:02d}:{dur % 60:02d}</itunes:duration>
    </item>""")
    feed = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
  <channel>
    <title>{escape(CONFIG['show_title'])}</title>
    <link>{site}</link>
    <description>{escape(CONFIG['show_description'])}</description>
    <language>{CONFIG['language']}</language>
    <itunes:author>{escape(CONFIG['show_author'])}</itunes:author>
    <itunes:image href="{site}cover.png"/>
    <itunes:explicit>false</itunes:explicit>
    <itunes:block>Yes</itunes:block>
{chr(10).join(items)}
  </channel>
</rss>
"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "feed.xml").write_text(feed, encoding="utf-8")
    (out / "keep.txt").write_text("".join(e["date"] + "\n" for e in episodes), encoding="utf-8")
    print(f"feed.xml written to {out} with {len(episodes)} episodes")


def record_episode(date, meta, size, seconds, chars):
    idx_path = ROOT / "episodes" / "index.json"
    episodes = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.exists() else []
    episodes = [e for e in episodes if e["date"] != date]
    episodes.append({
        "date": date,
        "title": meta.get("title", f"{date} 通勤晨報"),
        "summary": meta.get("summary", ""),
        "bytes": size,
        "seconds": seconds,
        "chars": chars,
    })
    idx_path.write_text(json.dumps(sorted(episodes, key=lambda e: e["date"]),
                                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "ssml":
        for c in build_chunks(parse_script(sys.argv[2])[1]):
            print(c, "\n")
    elif cmd == "synth":
        script, out = sys.argv[2], sys.argv[3]
        meta, size, seconds, chars = synth(script, out)
        record_episode(Path(script).stem, meta, size, seconds, chars)
    elif cmd == "feed":
        rebuild_feed(sys.argv[2] if len(sys.argv) > 2 else "site")
    else:
        print(__doc__)
