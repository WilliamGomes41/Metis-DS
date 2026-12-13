FROM python:3.13-slim AS service-base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY dependencies/requirements.lock dependencies/requirements-console.txt dependencies/requirements-retrieval.txt ./
RUN pip install --no-cache-dir setuptools==82.0.1
RUN pip install --no-cache-dir -r requirements.lock -r requirements-retrieval.txt
COPY . .
RUN pip install --no-deps --no-build-isolation -e .

FROM service-base AS product-api
EXPOSE 8080
# Safe default: REAL corpus. Tenant registry is expected via VVN_TENANT_CONFIG.
CMD ["vvn-data-service", "serve-api", "--mode", "real", "--host", "0.0.0.0", "--port", "8080"]

# Keep inspection last for docker build .
FROM service-base AS inspection
ENV VVN_SERVICE_MODE=real
EXPOSE 8000
CMD ["vvn-data-service", "serve", "--mode", "real", "--host", "0.0.0.0", "--port", "8000"]
