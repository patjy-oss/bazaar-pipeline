#!/bin/bash
# Exit immediately if a command exits with a non-zero status
set -e

# ==============================================================================
# Configuration
# ==============================================================================
# Automatically detect the directory where this script is located
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="$PROJECT_DIR/postgres_data"
LOG_DIR="$PROJECT_DIR/logs"

PORT=5433
DB_NAME="bazaar_db"
ENV_FILE="$PROJECT_DIR/.env"

DB_USER="$(whoami)"

# ==============================================================================
# Pre-flight Checks
# ==============================================================================
echo "Checking prerequisites..."

# Ensure PostgreSQL commands exist in the system's PATH
for cmd in initdb pg_ctl pg_isready psql createdb; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "❌ Error: Required command '$cmd' is not installed or not in your PATH."
    echo "Please install PostgreSQL before running this script."
    exit 1
  fi
done

mkdir -p "$LOG_DIR"

# ==============================================================================
# Database Initialization
# ==============================================================================
if [ ! -d "$DATA_DIR/base" ]; then
  echo "Initializing database cluster in $DATA_DIR..."
  # Note: --auth=trust is used here purely for local development convenience
  initdb -D "$DATA_DIR" --auth-local=trust --auth-host=trust

  echo "Configuring PostgreSQL to run on port $PORT..."
  sed -i "s/#port = 5432/port = $PORT/" "$DATA_DIR/postgresql.conf"
  sed -i "s|#unix_socket_directories = '/var/run/postgresql'|unix_socket_directories = '$DATA_DIR'|" "$DATA_DIR/postgresql.conf"
else
  echo "Database cluster already initialized."
fi

# ==============================================================================
# Starting PostgreSQL
# ==============================================================================
if ! pg_isready -h localhost -p $PORT >/dev/null 2>&1; then
  echo "Starting PostgreSQL on port $PORT..."
  pg_ctl -D "$DATA_DIR" -l "$LOG_DIR/postgres.log" start
  
  # Wait dynamically until the database actually accepts connections
  until pg_isready -h localhost -p $PORT >/dev/null 2>&1; do
    echo "Waiting for database to spin up..."
    sleep 1
  done
else
  echo "PostgreSQL is already running."
fi

# ==============================================================================
# Database Creation
# ==============================================================================
if ! psql -h localhost -p $PORT -lqt | cut -d \| -f 1 | grep -qw "$DB_NAME"; then
  echo "Creating database '$DB_NAME'..."
  createdb -h localhost -p $PORT "$DB_NAME"
else
  echo "Database '$DB_NAME' already exists."
fi

# ==============================================================================
# Environment Setup
# ==============================================================================
DB_URL="DATABASE_URL=postgresql+psycopg2://$DB_USER@localhost:$PORT/$DB_NAME"

if [ -f "$ENV_FILE" ]; then
  if grep -q "DATABASE_URL" "$ENV_FILE"; then
    echo "Updating DATABASE_URL in .env..."
    sed -i "s|^DATABASE_URL=.*|$DB_URL|" "$ENV_FILE"
  else
    echo "Adding DATABASE_URL to .env..."
    echo "$DB_URL" >>"$ENV_FILE"
  fi
else
  echo "Creating new .env with DATABASE_URL..."
  echo "$DB_URL" >"$ENV_FILE"
fi
