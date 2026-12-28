FROM python:3.11-slim

# Prevent interactive prompts during package install
ENV DEBIAN_FRONTEND=noninteractive

WORKDIR /app

# Install system deps needed by matplotlib / fastf1
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# FastF1 disk cache directory (mounted as volume for persistence)
RUN mkdir -p /app/cache

# Docker build/run instructions:
#   1) Build the image:
#      docker build -t fastf1_pitwall .
#
#   2) Run the container:
#      docker run --rm -p 8501:8501 \
#        -v "$PWD/cache:/app/cache" \
#        --name fastf1-pitwall \
#        fastf1_pitwall
#
#   3) Open the app in a browser:
#      http://localhost:8501

EXPOSE 8501

# Cloud hosts choose the port and pass it in $PORT; 8501 is the default everywhere else
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import os, urllib.request as u; u.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8501') + '/_stcore/health', timeout=4)"

# `exec` lets Streamlit receive the stop signal directly, so the container shuts down cleanly
CMD ["sh", "-c", "exec streamlit run app.py --server.port=${PORT:-8501} --server.address=0.0.0.0 --server.headless=true"]
