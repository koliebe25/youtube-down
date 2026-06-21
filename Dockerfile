# Catch (Cloud) — Render 배포용 Dockerfile
# 파이썬 + ffmpeg + yt-dlp 를 한 번에 갖춘 이미지를 만듭니다.

FROM python:3.12-slim

# ffmpeg 설치 (영상 병합 / 오디오 추출에 필요)
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# yt-dlp 설치 (최신 버전)
RUN pip install --no-cache-dir -U yt-dlp

# 앱 파일 복사
WORKDIR /app
COPY server.py index.html ./

# Render가 PORT 환경변수를 주입합니다. 서버가 이를 사용합니다.
CMD ["python", "server.py"]
