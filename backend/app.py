import os
import time
from contextlib import contextmanager
from datetime import datetime

import psycopg2
from flask import Flask, abort, jsonify, request
from werkzeug.exceptions import HTTPException

DB = {
    "host": os.getenv("DB_HOST"),
    "port": os.getenv("DB_PORT"),
    "user": os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
    "dbname": os.getenv("DB_NAME"),
}

app = Flask(__name__)

def conn():
    return psycopg2.connect(**DB)


@contextmanager
def db_connection():
    connection = conn()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

def init_db():
    for _ in range(20):
        try:
            with db_connection() as connection:
                with connection.cursor() as cur:
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS appointments(
                            id SERIAL PRIMARY KEY,
                            title TEXT NOT NULL,
                            scheduled_for TIMESTAMP NOT NULL
                        );
                        """
                    )
            return
        except Exception:
            time.sleep(1)
    raise RuntimeError("DB nicht erreichbar")


@app.errorhandler(HTTPException)
def handle_http_error(error: HTTPException):
    response = jsonify({"error": error.description})
    response.status_code = error.code
    return response


@app.errorhandler(Exception)
def handle_unexpected_error(error: Exception):
    response = jsonify({"error": "Interner Serverfehler"})
    response.status_code = 500
    return response


def row_to_payload(row):
    appointment_id, title, scheduled_for = row
    return {
        "id": appointment_id,
        "title": title,
        "scheduled_for": scheduled_for.isoformat(timespec="minutes"),
    }


@app.route("/api/appointments", methods=["GET"])
def list_appointments():
    with db_connection() as connection:
        with connection.cursor() as cur:
            cur.execute("SELECT id, title, scheduled_for FROM appointments ORDER BY scheduled_for ASC;")
            data = [row_to_payload(row) for row in cur.fetchall()]
    return jsonify(data)


@app.route("/api/appointments", methods=["POST"])
def create_appointment():
    payload = request.get_json(silent=True) or {}
    title = (payload.get("title") or "").strip()
    scheduled_for_raw = (payload.get("scheduled_for") or "").strip()

    if not title:
        abort(400, description="title darf nicht leer sein")
    if not scheduled_for_raw:
        abort(400, description="scheduled_for ist erforderlich")

    if scheduled_for_raw.endswith("Z"):
        scheduled_for_raw = f"{scheduled_for_raw[:-1]}+00:00"

    try:
        scheduled_for = datetime.fromisoformat(scheduled_for_raw)
    except ValueError as exc:
        abort(400, description=f"Ungültiges Datum: {exc}")

    with db_connection() as connection:
        with connection.cursor() as cur:
            cur.execute(
                "INSERT INTO appointments(title, scheduled_for) VALUES (%s, %s) RETURNING id;",
                (title, scheduled_for),
            )
            appointment_id = cur.fetchone()[0]

    return jsonify({"id": appointment_id, "title": title, "scheduled_for": scheduled_for.isoformat(timespec="minutes")}), 201


@app.route("/api/appointments/<int:appointment_id>", methods=["DELETE"])
def delete_appointment(appointment_id: int):
    with db_connection() as connection:
        with connection.cursor() as cur:
            cur.execute("DELETE FROM appointments WHERE id = %s;", (appointment_id,))
            deleted = cur.rowcount

    if deleted == 0:
        abort(404, description="Termin nicht gefunden")

    return ("", 204)

if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=8080)