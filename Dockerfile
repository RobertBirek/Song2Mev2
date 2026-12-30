FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY web/package*.json ./
RUN npm ci
COPY web/ ./
RUN npm run build && chmod -R a+rX dist

FROM python:3.12-slim AS api
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 10001 app && useradd -u 10001 -g app app \
    && mkdir /data && chown app:app /data
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY song2me/ song2me/
COPY --from=frontend /build/dist /app/web
USER 10001:10001
RUN python -c "from pathlib import Path; [p.open('rb').close() for p in Path('/app/web').rglob('*') if p.is_file()]"
CMD ["uvicorn", "song2me.api:app", "--host", "0.0.0.0", "--port", "8000"]

FROM python:3.12-slim AS worker
ENV HOME=/home/app HF_HUB_DISABLE_TELEMETRY=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 10001 app && useradd -m -u 10001 -g app app \
    && mkdir /data && chown app:app /data
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.9.1 \
    && pip install --no-cache-dir demucs==4.1.0 numpy==2.4.4
RUN pip install --no-cache-dir faster-whisper==1.2.1 av==18.1.1
RUN pip install --no-cache-dir lv-chordia==1.1.0
RUN pip install --no-cache-dir piano-transcription-inference==0.0.6 torchlibrosa==0.1.0 audioread==3.1.0
ADD --checksum=sha256:c3fa9730725bf4a762f1c14bc80cd5986eacda01b026f5a4a2525cd607876141 --chmod=0444 https://zenodo.org/api/records/4034264/files/CRNN_note_F1=0.9677_pedal_F1=0.9186.pth/content /app/piano.pth
RUN install -d -o app -g app /home/app/.cache
COPY song2me/ song2me/
USER 10001:10001
CMD ["python", "-m", "song2me.worker"]
