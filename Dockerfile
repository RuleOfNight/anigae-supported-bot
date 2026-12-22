FROM python:3.12-slim

WORKDIR /app

# Install dependencies as a separate layer so Docker cache reuses it
# when only source code changes (not requirements.txt)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Node bundled with Playwright needs libatomic.so.1, which python:slim lacks
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/*

RUN playwright install chromium --with-deps

COPY . .

CMD ["python", "main.py"]
