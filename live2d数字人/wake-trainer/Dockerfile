# 训练镜像。基础服务（数据、评测、打包）不需要它；只有 train/export 两阶段需要。
#
#   docker build -t wake-trainer .
#   docker run --gpus all -p 8090:8090 -v $PWD/work:/app/work wake-trainer
#
# CUDA 版本要和宿主驱动匹配；换版本时同时改 FROM 和 K2_INDEX。
FROM nvidia/cuda:12.1.1-cudnn8-runtime-ubuntu22.04

ARG K2_INDEX=https://k2-fsa.github.io/k2/cu121.html
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION=python

RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-pip python3-venv ffmpeg git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml requirements-train.txt ./
COPY wake_trainer ./wake_trainer

RUN python3 -m pip install --no-cache-dir -U pip setuptools wheel \
    && python3 -m pip install --no-cache-dir -e . \
    && python3 -m pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cu121 \
    && python3 -m pip install --no-cache-dir -r requirements-train.txt \
    && python3 -m pip install --no-cache-dir k2 --find-links ${K2_INDEX}

EXPOSE 8090
ENTRYPOINT ["python3", "-m", "wake_trainer"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8090"]