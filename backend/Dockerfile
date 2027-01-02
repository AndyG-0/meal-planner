FROM python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d

# Set working directory
WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    gcc \
    postgresql-client \
    && rm -rf /var/lib/apt/lists/*

# Install uv
RUN pip install uv

# Copy project files
COPY pyproject.toml ./
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
COPY data ./data
COPY seed_docker.py ./
COPY populate_sample_data.py ./

# Install dependencies
RUN uv pip install --system -e .

# Run as an unprivileged user (uid 1000, the usual uid of a desktop user, so a bind-mounted
# ./backend/uploads stays writable in local docker-compose). Only uploads/ and logs/ are writable.
RUN useradd --uid 1000 --user-group --no-create-home --home-dir /app --shell /usr/sbin/nologin app \
    && mkdir -p /app/uploads /app/logs \
    && chown app:app /app/uploads /app/logs
USER app

# Expose port
EXPOSE 8000

# Run migrations and start server
CMD ["sh", "-c", "alembic upgrade head && python seed_docker.py && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
