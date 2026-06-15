#!/bin/bash
set -e

PROJECT_DIR="/home/lenovo/bazaar-pipeline"
DATA_DIR="$PROJECT_DIR/postgres_data"
LOG_DIR="$PROJECT_DIR/logs"
PG_BIN="/usr/lib/postgresql/18/bin"
PORT=5433
DB_NAME="bazaar_db"

mkdir -p "$LOG_DIR"

# 1. Initialize DB if not already initialized
if [ ! -d "$DATA_DIR/base" ]; then
    echo "Initializing database cluster in $DATA_DIR..."
    "$PG_BIN/initdb" -D "$DATA_DIR" --auth-local=trust --auth-host=trust
    
    # Configure custom port and socket directory
    echo "Configuring PostgreSQL..."
    sed -i "s/#port = 5432/port = $PORT/" "$DATA_DIR/postgresql.conf"
    sed -i "s|#unix_socket_directories = '/var/run/postgresql'|unix_socket_directories = '$DATA_DIR'|" "$DATA_DIR/postgresql.conf"
else
    echo "Database cluster already initialized."
fi

# 2. Start PostgreSQL if not already running
if ! "$PG_BIN/pg_isready" -h localhost -p $PORT >/dev/null 2>&1; then
    echo "Starting PostgreSQL on port $PORT..."
    "$PG_BIN/pg_ctl" -D "$DATA_DIR" -l "$LOG_DIR/postgres.log" start
    sleep 2
else
    echo "PostgreSQL is already running."
fi

# 3. Create database if it doesn't exist
if ! "$PG_BIN/psql" -h localhost -p $PORT -lqt | cut -d \| -f 1 | grep -qw "$DB_NAME"; then
    echo "Creating database $DB_NAME..."
    "$PG_BIN/createdb" -h localhost -p $PORT "$DB_NAME"
else
    echo "Database $DB_NAME already exists."
fi

# 4. Check/update .env file
ENV_FILE="$PROJECT_DIR/.env"
DB_URL="DATABASE_URL=postgresql+psycopg2://lenovo@localhost:$PORT/$DB_NAME"

if [ -f "$ENV_FILE" ]; then
    if grep -q "DATABASE_URL" "$ENV_FILE"; then
        echo "Updating DATABASE_URL in .env..."
        sed -i "s|^DATABASE_URL=.*|$DB_URL|" "$ENV_FILE"
    else
        echo "Adding DATABASE_URL to .env..."
        echo "$DB_URL" >> "$ENV_FILE"
    fi
else
    echo "Creating new .env with DATABASE_URL..."
    echo "$DB_URL" > "$ENV_FILE"
fi

echo "PostgreSQL setup completed successfully!"
echo "Connection URL: $DB_URL"
