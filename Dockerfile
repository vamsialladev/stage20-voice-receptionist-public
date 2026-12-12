# Stage 20 voice receptionist: core image (unit tests, offline dialog, eval scoring). Not published.
#
# The speech extras (faster-whisper, Kokoro) are NOT installed here: kokoro-onnx loads eSpeak NG and phonemizer
# (GPL-3.0+) in-process, so an image that contains them must meet the GPL if it is ever distributed (decision 13).
# Build locally only:  docker build -t s20-voice-receptionist .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-dev.txt

COPY . .
RUN useradd --create-home s20 && chown -R s20 /app
USER s20

CMD ["python", "-m", "pytest", "-q"]
