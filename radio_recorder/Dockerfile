# Feste Fassung statt :latest, damit derselbe Tag immer dasselbe Image
# ergibt. Das Abbild enthaelt amd64 und arm64. Anheben von Hand, Liste:
# https://github.com/home-assistant/docker-base/pkgs/container/base
FROM ghcr.io/home-assistant/base:3.24-2026.11.1

RUN apk add --no-cache ffmpeg python3 py3-pip tzdata rclone

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip3 install --no-cache-dir --break-system-packages -r /app/requirements.txt

COPY app.py /app/app.py
COPY radio_recorder/ /app/radio_recorder/
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD ["/run.sh"]
