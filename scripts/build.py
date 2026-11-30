#!/usr/bin/env python3
"""Turn episode scripts into MP3 files (Azure Speech) and rebuild the podcast RSS feed.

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

def synth(script_path, out_path):
    key = os.environ["AZURE_SPEECH_KEY"]
    region = os.environ["AZURE_SPEECH_REGION"].strip().lower().replace(" ", "")
    url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
    headers = {
        "Ocp-Apim-Subscription-Key": key,
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": CONFIG["output_format"],
        "User-Agent": "morning-podcast",
    }
    meta, turns = parse_script(script_path)
    chunks = build_chunks(turns)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    total_chars = sum(len(t) for _, t in turns)
    print(f"{len(turns)} turns, {total_chars} chars, {len(chunks)} requests")
    with out.open("wb") as f:
        for i, ssml in enumerate(chunks, 1):
            for attempt in range(6):
                r = requests.post(url, headers=headers, data=ssml.encode("utf-8"), timeout=120)
                if r.status_code == 200:
                    f.write(r.content)
                    print(f"  chunk {i}/{len(chunks)} ok ({len(r.content)} bytes)")
                    break
                if r.status_code in (429, 500, 502, 503):
                    wait = 10 * (attempt + 1)
                    print(f"  chunk {i} got {r.status_code}, retry in {wait}s")
                    time.sleep(wait)
                    continue
                raise SystemExit(f"Azure error {r.status_code}: {r.text[:300]}")
            else:
                raise SystemExit(f"chunk {i} failed after retries")
            time.sleep(3)  # stay well under the free tier's request rate
    size = out.stat().st_size
    seconds = int(size * 8 / (CONFIG["bitrate_kbps"] * 1000))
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
