#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Catch (Cloud) — 클라우드 유튜브 다운로더 서버
====================================================
Render 같은 클라우드에 올려두면, 수강생은 아무 설치 없이
브라우저로 링크에 접속해서 사용합니다.

로컬 버전과 다른 점:
- 이 서버 하나가 웹페이지(UI)까지 직접 보여줍니다. (같은 주소이므로 CORS 불필요)
- 포트는 클라우드가 주는 환경변수 PORT를 사용합니다.
- 받은 파일은 서버에 저장하지 않고, 곧바로 사용자 브라우저로 흘려보낸 뒤 지웁니다.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "8765"))
HOST = "0.0.0.0"

# index.html 은 이 파일과 같은 폴더에 둔다.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INDEX_PATH = os.path.join(BASE_DIR, "index.html")

# 안전을 위해 유튜브 도메인만 허용 (원하면 추가 가능)
ALLOWED_HOSTS = (
    "youtube.com", "www.youtube.com", "m.youtube.com",
    "youtu.be", "music.youtube.com",
)


def find(bin_name):
    return shutil.which(bin_name)


def is_allowed_url(url):
    if not (url.startswith("http://") or url.startswith("https://")):
        return False
    m = re.match(r"https?://([^/]+)/?", url)
    if not m:
        return False
    host = m.group(1).lower().split(":")[0]
    return any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)


def safe_filename(name):
    name = re.sub(r'[\\/:*?"<>|]+', "_", name).strip()
    return name[:120] or "download"


def do_download(url, fmt, workdir):
    """yt-dlp 실행. 성공 시 (파일경로, 로그), 실패 시 (None, 오류메시지)."""
    ytdlp = find("yt-dlp")
    if not ytdlp:
        return None, "서버에 yt-dlp가 없습니다. (배포 설정의 빌드 명령을 확인하세요)"

    out_tpl = os.path.join(workdir, "%(title)s.%(ext)s")
    if fmt == "audio":
        cmd = [ytdlp, "-x", "--audio-format", "mp3", "--no-playlist",
               "-o", out_tpl, url]
    else:
        cmd = [ytdlp, "-f", "bv*+ba/b", "--merge-output-format", "mp4",
               "--no-playlist", "-o", out_tpl, url]

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return None, "시간 초과(15분). 영상이 너무 길거나 네트워크가 느립니다."
    except Exception as e:
        return None, f"실행 오류: {e}"

    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or proc.stdout or "").splitlines()[-8:])
        return None, "다운로드 실패:\n" + tail

    files = [f for f in os.listdir(workdir)
             if os.path.isfile(os.path.join(workdir, f))]
    if not files:
        return None, "파일이 생성되지 않았습니다."
    return os.path.join(workdir, files[0]), "ok"


class Handler(BaseHTTPRequestHandler):
    server_version = "Catch/1.0"

    def _send(self, code, ctype, body, extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, payload):
        self._send(code, "application/json; charset=utf-8",
                   json.dumps(payload, ensure_ascii=False))

    def do_GET(self):
        path = self.path.split("?")[0].rstrip("/")
        if path in ("", "/index.html"):
            try:
                with open(INDEX_PATH, "rb") as f:
                    self._send(200, "text/html; charset=utf-8", f.read())
            except FileNotFoundError:
                self._send(500, "text/plain; charset=utf-8",
                           "index.html을 찾을 수 없습니다.")
        elif path == "/health":
            self._json(200, {
                "ok": True,
                "ytdlp": find("yt-dlp") is not None,
                "ffmpeg": find("ffmpeg") is not None,
            })
        else:
            self._send(404, "text/plain; charset=utf-8", "not found")

    def do_POST(self):
        if self.path.split("?")[0].rstrip("/") != "/download":
            self._json(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        except Exception:
            self._json(400, {"ok": False, "error": "잘못된 요청입니다."})
            return

        url = (data.get("url") or "").strip()
        fmt = data.get("format", "video")

        if not is_allowed_url(url):
            self._json(200, {"ok": False,
                             "error": "유튜브 링크만 지원합니다. (youtube.com / youtu.be)"})
            return

        workdir = os.path.join(tempfile.gettempdir(), "catch_" + uuid.uuid4().hex[:10])
        os.makedirs(workdir, exist_ok=True)
        try:
            filepath, msg = do_download(url, fmt, workdir)
            if not filepath:
                self._json(200, {"ok": False, "error": msg})
                return

            # 파일을 브라우저로 바로 전송 (다운로드 트리거)
            fname = safe_filename(os.path.basename(filepath))
            size = os.path.getsize(filepath)
            ctype = "audio/mpeg" if fmt == "audio" else "video/mp4"
            # RFC5987 방식으로 한글 파일명 인코딩
            from urllib.parse import quote
            disp = "attachment; filename*=UTF-8''" + quote(fname)

            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", disp)
            self.end_headers()
            with open(filepath, "rb") as f:
                shutil.copyfileobj(f, self.wfile, length=64 * 1024)
        except Exception as e:
            try:
                self._json(200, {"ok": False, "error": f"서버 오류: {e}"})
            except Exception:
                pass
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def log_message(self, *a):
        return


def main():
    print("=" * 50)
    print("  Catch (Cloud) 서버 시작")
    print(f"  포트       : {PORT}")
    print(f"  yt-dlp     : {'있음' if find('yt-dlp') else '없음'}")
    print(f"  ffmpeg     : {'있음' if find('ffmpeg') else '없음'}")
    print("=" * 50)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
