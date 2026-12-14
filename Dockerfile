FROM python:3.12-slim

WORKDIR /app
COPY src/api/requirements.txt src/api/requirements.txt
RUN python -m pip install --no-cache-dir -r src/api/requirements.txt

COPY src/api/ src/api/
COPY scripts/start_api.sh scripts/start_api.sh
EXPOSE 8000
CMD ["sh", "scripts/start_api.sh"]
