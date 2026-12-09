FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    libreoffice-impress fonts-liberation fonts-crosextra-carlito \
    fonts-crosextra-caladea fonts-inter fonts-roboto-unhinted fonts-noto-core \
    && rm -rf /var/lib/apt/lists/* && install -d -o 65534 -g 65534 /ipc
COPY 65-quizblast-fonts.conf /etc/fonts/conf.d/65-quizblast-fonts.conf
RUN fc-cache -f
COPY worker.py /opt/worker.py
USER 65534:65534
ENV HOME=/tmp
CMD ["python", "/opt/worker.py"]
