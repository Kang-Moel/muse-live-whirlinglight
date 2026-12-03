#!/usr/bin/env python3
"""
Muse Live Stream — YouTube Data API v3 CLI

Perintah:
  create-stream   Buat liveStream persisten (sekali saja), simpan stream_id ke state
  create          Buat liveBroadcast (dari --config muse-config.yaml atau flag)
  bind            Ikatkan broadcast ke stream
  transition      Pindah status broadcast: testing | live | complete
  status          Tampilkan status broadcast + stream + health
  thumbnail       Set thumbnail broadcast dari file jpg/png
  complete        Akhiri broadcast (= transition complete, dengan cek status)
  list            Daftar broadcast milik channel
  print-ingestion-key  (dipakai workflow) cetak stream key untuk stream_id — JANGAN
                       jalankan manual di terminal yang terekam/log publik

Kredensial (env, JANGAN commit / jangan cetak):
  YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN

State (default: muse-live-state.json di direktori kerja; atur dengan --state):
  {"stream_id": ..., "broadcast_id": ..., "broadcast_url": ..., "status": ..., "updated_at": ...}

Dependensi: google-api-python-client, google-auth, PyYAML (hanya untuk --config)
  pip install -r requirements.txt

Kuota (perkiraan, kuota harian default 10.000): insert broadcast/stream 100,
bind 50, transition 50, thumbnails.set 50, list 1.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

try:
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
except ImportError:
    sys.exit("Dependensi belum terpasang. Jalankan: pip install -r requirements.txt")

SCOPES = ["https://www.googleapis.com/auth/youtube"]
RETRYABLE = {500, 502, 503, 504}
MAX_RETRIES = 3


# ---------------------------------------------------------------- state
def load_state(path: str) -> dict:
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(path: str, state: dict) -> None:
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


# ---------------------------------------------------------------- client
def get_service():
    missing = [k for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")
               if not os.environ.get(k)]
    if missing:
        sys.exit(f"Env belum di-set: {', '.join(missing)} "
                 f"(lihat README — jangan taruh nilai ini di file/chat).")
    creds = Credentials(
        token=None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"],
        client_id=os.environ["YT_CLIENT_ID"],
        client_secret=os.environ["YT_CLIENT_SECRET"],
        token_uri="https://oauth2.googleapis.com/token",
        scopes=SCOPES,
    )
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def call(fn, *args, **kwargs):
    """Jalankan request API dengan retry terbatas untuk error server sesaat."""
    last = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            return fn(*args, **kwargs).execute()
        except HttpError as e:
            last = e
            reason = ""
            try:
                reason = e.error_details[0].get("reason", "") if e.error_details else ""
            except Exception:
                pass
            if reason in ("quotaExceeded", "dailyLimitExceeded"):
                sys.exit("Kuota YouTube Data API habis untuk hari ini. "
                         "Berhenti memanggil API; coba lagi setelah reset (00.00 Pasifik).")
            if e.resp.status == 401 or reason in ("invalid_grant", "authError"):
                sys.exit("Otorisasi YouTube ditolak (401/invalid_grant). "
                         "Refresh token tidak berlaku — owner perlu otorisasi ulang. "
                         "Jangan coba berulang-ulang.")
            if e.resp.status in RETRYABLE and attempt < MAX_RETRIES:
                time.sleep(2 ** attempt)
                continue
            raise
    raise last  # pragma: no cover


def pick_id(args, state, key, flag_value):
    val = flag_value or state.get(key)
    if not val:
        sys.exit(f"{key} tidak diketahui: beri flag terkait atau buat dulu lewat perintah sebelumnya.")
    return val


# ---------------------------------------------------------------- commands
def cmd_create_stream(args, yt, state):
    if state.get("stream_id") and not args.force:
        print(f"Stream persisten sudah ada: {state['stream_id']} "
              f"(pakai --force hanya bila memang ingin stream baru).")
        return
    body = {
        "snippet": {"title": args.title, "description": "Muse persistent stream — jangan hapus."},
        "cdn": {"frameRate": args.frame_rate, "ingestionType": "rtmp",
                "resolution": args.resolution},
        "contentDetails": {"isReusable": True},
    }
    resp = call(yt.liveStreams().insert, part="snippet,cdn,contentDetails", body=body)
    state["stream_id"] = resp["id"]
    save_state(args.state, state)
    # Sengaja TIDAK mencetak ingestion key.
    print(f"stream_id : {resp['id']}")
    print(f"ingestion : {resp['cdn']['ingestionInfo']['ingestionAddress']} (key disembunyikan)")


def load_config(path):
    try:
        import yaml
    except ImportError:
        sys.exit("PyYAML belum terpasang (dibutuhkan untuk --config): pip install pyyaml")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def cmd_create(args, yt, state):
    cfg = load_config(args.config) if args.config else {}
    title = args.title or cfg.get("default_title")
    if not title:
        sys.exit("Judul kosong: beri --title atau default_title di muse-config.yaml.")
    desc = args.description if args.description is not None else cfg.get("default_description", "")
    privacy = args.privacy or cfg.get("default_privacy", "unlisted")
    if privacy not in ("public", "unlisted", "private"):
        sys.exit(f"privacy tidak valid: {privacy}")
    if args.start_now:
        start = datetime.now(timezone.utc).isoformat()
    elif args.scheduled_start:
        start = args.scheduled_start
    elif cfg.get("scheduled_start"):
        start = str(cfg["scheduled_start"])
    else:
        sys.exit("Waktu mulai kosong: pakai --start-now atau --scheduled-start (ISO-8601).")
    body = {
        "snippet": {"title": title, "description": desc, "scheduledStartTime": start},
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": bool(cfg.get("made_for_kids", False)),
        },
        "contentDetails": {
            "enableAutoStart": True,
            "enableAutoStop": False,   # jeda estafet tidak boleh mengakhiri broadcast
            "enableDvr": True,
            "enableContentEncryption": False,
            "latencyPreference": cfg.get("latency", "normal"),  # normal|low|ultraLow
            "enableEmbed": True,
        },
    }
    resp = call(yt.liveBroadcasts().insert,
                part="snippet,status,contentDetails", body=body)
    state["broadcast_id"] = resp["id"]
    state["broadcast_url"] = f"https://www.youtube.com/watch?v={resp['id']}"
    state["status"] = "created"
    save_state(args.state, state)
    print(f"broadcast_id : {resp['id']}")
    print(f"url          : {state['broadcast_url']}")
    print(f"privacy      : {privacy} | mulai: {start}")
    if cfg.get("category_id"):
        print(f"Catatan: categoryId ({cfg['category_id']}) & tags diatur lewat videos.update "
              f"setelah broadcast live/complete — Data API liveBroadcasts tidak menerima field itu.")


def cmd_bind(args, yt, state):
    bid = pick_id(args, state, "broadcast_id", args.broadcast)
    sid = pick_id(args, state, "stream_id", args.stream)
    resp = call(yt.liveBroadcasts().bind, id=bid, part="id,snippet,contentDetails,status",
                streamId=sid)
    state.update(broadcast_id=bid, stream_id=sid, status="bound")
    save_state(args.state, state)
    print(f"Terikat: broadcast {resp['id']} -> stream {sid} (status: {resp['status']['lifeCycleStatus']})")


def cmd_transition(args, yt, state):
    if args.to not in ("testing", "live", "complete"):
        sys.exit("--to harus salah satu dari: testing, live, complete")
    bid = pick_id(args, state, "broadcast_id", args.broadcast)
    resp = call(yt.liveBroadcasts().transition, broadcastStatus=args.to, id=bid,
                part="id,snippet,status")
    state.update(broadcast_id=bid, status=resp["status"]["lifeCycleStatus"])
    save_state(args.state, state)
    print(f"Broadcast {bid} -> {resp['status']['lifeCycleStatus']}")
    if args.to in ("testing", "live"):
        print("Catatan: transition ke testing/live hanya sah bila stream sudah active "
              "(ffmpeg sudah mengirim data). Bila API menolak, cek `status` dulu.")


def cmd_complete(args, yt, state):
    bid = pick_id(args, state, "broadcast_id", args.broadcast)
    cur = call(yt.liveBroadcasts().list, part="status", id=bid)
    items = cur.get("items", [])
    if not items:
        sys.exit(f"Broadcast {bid} tidak ditemukan.")
    life = items[0]["status"]["lifeCycleStatus"]
    if life == "complete":
        print(f"Broadcast {bid} sudah complete — tidak ada yang dilakukan.")
        return
    if life not in ("live", "testing", "liveStarting", "testStarting"):
        print(f"Status sekarang '{life}' — complete hanya dari live/testing. Tidak ada yang dilakukan.")
        return
    cmd_transition(argparse.Namespace(to="complete", broadcast=bid, state=args.state), yt, state)


def cmd_status(args, yt, state):
    bid = args.broadcast or state.get("broadcast_id")
    sid = args.stream or state.get("stream_id")
    if bid:
        r = call(yt.liveBroadcasts().list, part="snippet,status,contentDetails", id=bid)
        for it in r.get("items", []):
            print(f"BROADCAST {it['id']}")
            print(f"  judul     : {it['snippet']['title']}")
            print(f"  lifecycle : {it['status']['lifeCycleStatus']} | privacy: {it['status']['privacyStatus']}")
            print(f"  url       : https://www.youtube.com/watch?v={it['id']}")
    if sid:
        r = call(yt.liveStreams().list, part="status,cdn", id=sid)
        for it in r.get("items", []):
            st = it["status"]
            print(f"STREAM {it['id']}")
            print(f"  streamStatus : {st['streamStatus']} | health: {st.get('healthStatus', {}).get('status', '-')}")
    if not bid and not sid:
        print("Tidak ada broadcast_id/stream_id di state — jalankan create-stream / create dulu.")


def cmd_thumbnail(args, yt, state):
    bid = pick_id(args, state, "broadcast_id", args.broadcast)
    if not os.path.isfile(args.file):
        sys.exit(f"File thumbnail tidak ditemukan: {args.file}")
    if os.path.getsize(args.file) > 2 * 1024 * 1024:
        sys.exit("Thumbnail > 2MB — YouTube akan menolak. Kompres dulu.")
    media = MediaFileUpload(args.file, mimetype="image/jpeg" if args.file.lower().endswith((".jpg", ".jpeg")) else "image/png")
    call(yt.thumbnails().set, videoId=bid, media_body=media)
    print(f"Thumbnail terpasang untuk broadcast {bid} dari {args.file}")


def cmd_list(args, yt, state):
    r = call(yt.liveBroadcasts().list, part="snippet,status",
             broadcastStatus="all", maxResults=args.max, mine=True)
    for it in r.get("items", []):
        print(f"{it['id']}  [{it['status']['lifeCycleStatus']:>10}]  {it['snippet']['title']}")


def cmd_print_ingestion_key(args, yt, state):
    sid = pick_id(args, state, "stream_id", args.stream)
    r = call(yt.liveStreams().list, part="cdn", id=sid)
    items = r.get("items", [])
    if not items:
        sys.exit("Stream tidak ditemukan.")
    # Satu-satunya perintah yang mencetak key — dipakai workflow dengan ::add-mask::.
    print(items[0]["cdn"]["ingestionInfo"]["streamName"])


# ---------------------------------------------------------------- main
def main():
    p = argparse.ArgumentParser(description="Muse — YouTube Live Data API CLI")
    p.add_argument("--state", default="muse-live-state.json",
                   help="Path file state JSON (default: muse-live-state.json)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("create-stream"); s.add_argument("--title", default="Muse Persistent Stream")
    s.add_argument("--resolution", default="1080p", choices=["240p", "360p", "480p", "720p", "1080p", "1440p", "2160p", "variable"])
    s.add_argument("--frame-rate", default="30fps", choices=["30fps", "60fps", "variable"])
    s.add_argument("--force", action="store_true")

    s = sub.add_parser("create")
    s.add_argument("--config"); s.add_argument("--title"); s.add_argument("--description")
    s.add_argument("--privacy", choices=["public", "unlisted", "private"])
    s.add_argument("--start-now", action="store_true"); s.add_argument("--scheduled-start")

    s = sub.add_parser("bind"); s.add_argument("--broadcast"); s.add_argument("--stream")
    s = sub.add_parser("transition"); s.add_argument("--to", required=True); s.add_argument("--broadcast")
    s = sub.add_parser("complete"); s.add_argument("--broadcast")
    s = sub.add_parser("status"); s.add_argument("--broadcast"); s.add_argument("--stream")
    s = sub.add_parser("thumbnail"); s.add_argument("--broadcast"); s.add_argument("--file", required=True)
    s = sub.add_parser("list"); s.add_argument("--max", type=int, default=10)
    s = sub.add_parser("print-ingestion-key"); s.add_argument("--stream")

    args = p.parse_args()
    state = load_state(args.state)
    yt = get_service()
    {
        "create-stream": cmd_create_stream, "create": cmd_create, "bind": cmd_bind,
        "transition": cmd_transition, "complete": cmd_complete, "status": cmd_status,
        "thumbnail": cmd_thumbnail, "list": cmd_list,
        "print-ingestion-key": cmd_print_ingestion_key,
    }[args.cmd](args, yt, state)


if __name__ == "__main__":
    main()
