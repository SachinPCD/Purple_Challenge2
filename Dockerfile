# Production Dockerfile optimized for zero-dependency high-speed CPU runtimes
FROM python:3.11-slim

WORKDIR /workspace

# 1. Pre-install lightweight CPU PyTorch and Torchvision (Only ~150MB instead of 2.5GB CUDA wheel)
# By installing the CPU-wheel directly, we avoid heavy GPU dependency downloads.
RUN pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu

# 2. Copy requirements config
COPY requirements.txt .

# 3. Install remaining Python wheels
# Note: We use 'opencv-python-headless' which is fully self-contained and has ZERO system library dependencies
RUN pip install --no-cache-dir -r requirements.txt

# 4. Copy application source files
COPY . .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
