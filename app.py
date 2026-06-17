import os
import sqlite3
import base64
import threading
import time
import csv
import io
from functools import wraps
from math import radians, cos, sin, asin, sqrt
from datetime import datetime

import cv2
import face_recognition
import numpy as np
from flask import (
    Flask, Response, render_template, request, jsonify,
    stream_with_context, redirect, url_for, flash, session
)

app = Flask(__name__)
app.secret_key = os.environ.get("FACEGUARD_SECRET_KEY", "faceguard-dev-secret-change-later")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_NAME = os.path.join(BASE_DIR, "instance", "database.db")
IMAGE_DIR = os.path.join(BASE_DIR, "data", "employee_images")

# Default admin login for demo. You can change it later using environment variables.
ADMIN_USERNAME = os.environ.get("FACEGUARD_ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("FACEGUARD_ADMIN_PASSWORD", "Admin@123")

# Defaults used only when settings table is empty
DEFAULT_CAMPUS_LAT = 22.051984
DEFAULT_CAMPUS_LON = 88.105497
DEFAULT_ALLOWED_RADIUS_METERS = 100.0
DEFAULT_CAMERA_SOURCE = "0"
DEFAULT_CONFIDENCE_THRESHOLD = 0.45

# Runtime recognition settings
RECOGNITION_TOLERANCE = 0.50
CONFIDENCE_THRESHOLD = DEFAULT_CONFIDENCE_THRESHOLD
DEBOUNCE_SECONDS = 4
OVERLAY_HOLD_SECONDS = 4
face_overlay_state = {}

# Basic liveness detection settings
LIVENESS_REQUIRED = True
BLINK_EAR_THRESHOLD = 0.21
BLINK_RESET_THRESHOLD = 0.25
LIVENESS_VALID_SECONDS = 8

liveness_sessions = {}

# Thread/state locks
face_cache_lock = threading.Lock()
recognition_lock = threading.Lock()

KNOWN_ENCODINGS = []
KNOWN_EMP_IDS = []
recent_recognitions = {}

recognition_state = {
    "status": "idle",
    "emp_id": None,
    "name": None,
    "first_name": None,
    "department": None,
    "timestamp": None,
    "greeting": None,
    "seq": 0
}


def is_admin_logged_in():
    return bool(session.get("admin_logged_in"))


def wants_json_response():
    return request.is_json or request.path.startswith(("/register_employee", "/stats", "/list_cameras", "/verify_location"))


@app.before_request
def require_admin_login():
    public_endpoints = {"login", "logout", "scan_page", "video_feed", "recognition_events", "static"}
    if request.endpoint in public_endpoints or request.endpoint is None:
        return None
    if not is_admin_logged_in():
        if wants_json_response():
            return jsonify({"status": "error", "message": "Admin login required."}), 401
        return redirect(url_for("login", next=request.full_path if request.query_string else request.path))
    return None


@app.route("/login", methods=["GET", "POST"])
def login():
    if is_admin_logged_in():
        return redirect(url_for("index"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session.clear()
            session["admin_logged_in"] = True
            session["admin_username"] = username
            flash("Admin login successful.", "success")
            next_url = request.args.get("next") or url_for("index")
            if not next_url.startswith("/"):
                next_url = url_for("index")
            return redirect(next_url)
        flash("Invalid admin username or password.", "danger")

    return render_template("login.html", default_username=ADMIN_USERNAME)


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully.", "success")
    return redirect(url_for("login"))


def calculate_distance(lat1, lon1, lat2, lon2):
    lon1, lat1, lon2, lat2 = map(radians, [lon1, lat1, lon2, lat2])
    dlon = lon2 - lon1
    dlat = lat2 - lat1
    a = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 2 * asin(sqrt(a)) * 6371000


def get_db_connection():
    conn = sqlite3.connect(DB_NAME, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def column_exists(conn, table_name, column_name):
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return any(row[1] == column_name for row in rows)


def add_column_if_missing(conn, table_name, column_sql):
    column_name = column_sql.split()[0]
    if not column_exists(conn, table_name, column_name):
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_sql}")


def init_db():
    os.makedirs(os.path.dirname(DB_NAME), exist_ok=True)
    os.makedirs(IMAGE_DIR, exist_ok=True)
    conn = get_db_connection()
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS employees (
            emp_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            department TEXT DEFAULT 'General',
            registered_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS attendance (
            log_id INTEGER PRIMARY KEY AUTOINCREMENT,
            emp_id TEXT,
            date TEXT,
            time TEXT,
            status TEXT DEFAULT 'VERIFIED',
            FOREIGN KEY(emp_id) REFERENCES employees(emp_id),
            UNIQUE(emp_id, date)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)

    # Safe migrations for older database.db files
    add_column_if_missing(conn, "employees", "department TEXT DEFAULT 'General'")
    add_column_if_missing(conn, "employees", "registered_at TEXT")
    add_column_if_missing(conn, "attendance", "status TEXT DEFAULT 'VERIFIED'")

    defaults = {
        "campus_lat": str(DEFAULT_CAMPUS_LAT),
        "campus_lon": str(DEFAULT_CAMPUS_LON),
        "allowed_radius_m": str(DEFAULT_ALLOWED_RADIUS_METERS),
        "camera_source": DEFAULT_CAMERA_SOURCE,
        "confidence_threshold": str(DEFAULT_CONFIDENCE_THRESHOLD),
        "app_name": "FaceGuard Pro"
    }
    for key, value in defaults.items():
        c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (key, value))

    conn.commit()
    conn.close()


def get_setting(key, default=None):
    conn = get_db_connection()
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else default


def set_setting(key, value):
    conn = get_db_connection()
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value))
    )
    conn.commit()
    conn.close()


def get_settings_dict():
    conn = get_db_connection()
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    conn.close()
    data = {row["key"]: row["value"] for row in rows}
    return {
        "campus_lat": float(data.get("campus_lat", DEFAULT_CAMPUS_LAT)),
        "campus_lon": float(data.get("campus_lon", DEFAULT_CAMPUS_LON)),
        "allowed_radius_m": float(data.get("allowed_radius_m", DEFAULT_ALLOWED_RADIUS_METERS)),
        "camera_source": data.get("camera_source", DEFAULT_CAMERA_SOURCE),
        "confidence_threshold": float(data.get("confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD)),
        "app_name": data.get("app_name", "FaceGuard Pro")
    }


def greeting_for_name(name):
    first = (name or "Employee").strip().split()[0]
    hour = datetime.now().hour
    if 5 <= hour < 12:
        period = "morning"
    elif 12 <= hour < 17:
        period = "afternoon"
    elif 17 <= hour < 21:
        period = "evening"
    else:
        period = "night"
    return first, f"Good {period}, {first}"


init_db()


def sync_and_load_faces():
    global KNOWN_ENCODINGS, KNOWN_EMP_IDS
    enc_tmp, id_tmp = [], []
    os.makedirs(IMAGE_DIR, exist_ok=True)

    conn = get_db_connection()
    rows = conn.execute("SELECT emp_id FROM employees ORDER BY registered_at DESC").fetchall()
    conn.close()

    for row in rows:
        emp_id = row["emp_id"]
        for ext in [".jpg", ".jpeg", ".png"]:
            path = os.path.join(IMAGE_DIR, f"{emp_id}{ext}")
            if os.path.exists(path):
                try:
                    img = face_recognition.load_image_file(path)
                    encs = face_recognition.face_encodings(img)
                    if encs:
                        enc_tmp.append(encs[0])
                        id_tmp.append(emp_id)
                except Exception as exc:
                    print(f"[WARN] Could not load face profile for {emp_id}: {exc}")
                break

    with face_cache_lock:
        KNOWN_ENCODINGS = enc_tmp
        KNOWN_EMP_IDS = id_tmp

    print(f"[INFO] Loaded {len(KNOWN_EMP_IDS)} face profiles into memory.")


sync_and_load_faces()


def parse_camera_source(value):
    value = str(value).strip()
    if value.isdigit():
        return int(value)
    return value


def get_camera(source=None):
    if source is None:
        source = get_setting("camera_source", DEFAULT_CAMERA_SOURCE)
    cap = cv2.VideoCapture(parse_camera_source(source))
    if not cap.isOpened():
        return None
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    cap.set(cv2.CAP_PROP_FPS, 30)
    return cap

def draw_overlay(frame, text, color, top, right, bottom, left, score=None):
    h, w = frame.shape[:2]

    top = max(0, top)
    right = min(w - 1, right)
    bottom = min(h - 1, bottom)
    left = max(0, left)

    # Thick face box
    cv2.rectangle(frame, (left, top), (right, bottom), color, 4)

    if score is not None:
        text = f"{text} | {score:.2f}"

    font = cv2.FONT_HERSHEY_SIMPLEX
    font_scale = 0.7
    thickness = 2

    text_size, _ = cv2.getTextSize(text, font, font_scale, thickness)
    text_w, text_h = text_size

    # Label below face box
    label_x1 = left
    label_y1 = bottom + 8
    label_x2 = min(left + text_w + 22, w - 1)
    label_y2 = min(bottom + text_h + 26, h - 1)

    # If label goes outside frame, put it above
    if label_y2 >= h - 5:
        label_y1 = max(top - text_h - 26, 0)
        label_y2 = max(top - 8, text_h + 10)

    cv2.rectangle(frame, (label_x1, label_y1), (label_x2, label_y2), color, -1)

    cv2.putText(
        frame,
        text,
        (label_x1 + 10, label_y2 - 9),
        font,
        font_scale,
        (255, 255, 255),
        thickness,
        cv2.LINE_AA
    )

def set_face_overlay(face_key, text, color, box=None):
    face_overlay_state[face_key] = {
        "text": text,
        "color": color,
        "box": box,
        "until": time.time() + OVERLAY_HOLD_SECONDS
    }

def update_face_overlay_box(face_key, box):
    if face_key in face_overlay_state:
        face_overlay_state[face_key]["box"] = box
        face_overlay_state[face_key]["until"] = time.time() + OVERLAY_HOLD_SECONDS


def draw_active_overlays(frame):
    now = time.time()
    expired_keys = []

    for face_key, overlay in face_overlay_state.items():
        if overlay["until"] < now:
            expired_keys.append(face_key)
            continue

        box = overlay.get("box")
        if not box:
            continue

        top, right, bottom, left = box
        draw_overlay(
            frame,
            overlay["text"],
            overlay["color"],
            top, right, bottom, left
        )

    for key in expired_keys:
        face_overlay_state.pop(key, None)

def get_face_overlay(face_key):
    overlay = face_overlay_state.get(face_key)

    if not overlay:
        return None

    if overlay["until"] < time.time():
        face_overlay_state.pop(face_key, None)
        return None

    return overlay

def eye_aspect_ratio(eye):
    """
    Calculates eye openness ratio.
    Lower value means eye is closed/blinking.
    """
    if not eye or len(eye) < 6:
        return 1.0

    eye = np.array(eye, dtype="float")
    vertical_1 = np.linalg.norm(eye[1] - eye[5])
    vertical_2 = np.linalg.norm(eye[2] - eye[4])
    horizontal = np.linalg.norm(eye[0] - eye[3])

    if horizontal == 0:
        return 1.0

    return (vertical_1 + vertical_2) / (2.0 * horizontal)


def check_liveness_blink(rgb_small, face_loc, face_key):
    """
    Returns True only after a blink is detected.
    This prevents static mobile/photo spoofing for demo-level security.
    """
    if not LIVENESS_REQUIRED:
        return True

    now = time.time()

    landmarks_list = face_recognition.face_landmarks(rgb_small, [face_loc])
    if not landmarks_list:
        return False

    landmarks = landmarks_list[0]
    left_eye = landmarks.get("left_eye")
    right_eye = landmarks.get("right_eye")

    if not left_eye or not right_eye:
        return False

    left_ear = eye_aspect_ratio(left_eye)
    right_ear = eye_aspect_ratio(right_eye)
    ear = (left_ear + right_ear) / 2.0

    session = liveness_sessions.setdefault(face_key, {
        "eye_closed": False,
        "live_until": 0
    })

    # If liveness was recently passed, keep it valid for few seconds
    if session.get("live_until", 0) > now:
        return True

    # Eye closed
    if ear < BLINK_EAR_THRESHOLD:
        session["eye_closed"] = True

    # Eye opened after being closed = blink detected
    elif session.get("eye_closed") and ear > BLINK_RESET_THRESHOLD:
        session["eye_closed"] = False
        session["live_until"] = now + LIVENESS_VALID_SECONDS
        return True

    return False

def save_attendance_event(emp_id, status="VERIFIED"):
    today = datetime.now().strftime("%Y-%m-%d")
    t_str = datetime.now().strftime("%H:%M:%S")
    conn = get_db_connection()
    if status == "VERIFIED" and emp_id:
        conn.execute(
            "INSERT OR IGNORE INTO attendance (emp_id, date, time, status) VALUES (?, ?, ?, ?)",
            (emp_id, today, t_str, status)
        )
    else:
        conn.execute(
            "INSERT INTO attendance (emp_id, date, time, status) VALUES (?, ?, ?, ?)",
            (None, today, t_str, status)
        )
    conn.commit()
    conn.close()
    return today, t_str


def gen_frames(camera_source=None):
    global recognition_state, recent_recognitions

    settings = get_settings_dict()
    threshold = settings["confidence_threshold"]
    cap = get_camera(camera_source or settings["camera_source"])

    if cap is None:
        blank = np.zeros((480, 720, 3), dtype=np.uint8)
        cv2.putText(blank, "Camera not available", (170, 230),
                    cv2.FONT_HERSHEY_SIMPLEX, 1, (70, 80, 255), 2)
        cv2.putText(blank, "Check Settings > Camera Source", (165, 270),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.65, (180, 180, 180), 1)
        _, buf = cv2.imencode(".jpg", blank)
        yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + buf.tobytes() + b"\r\n"
        return

    frame_count = 0

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break

            frame_count += 1

            # For skipped frames, still draw the last active overlay
            if frame_count % 3 != 0:
                draw_active_overlays(frame)

                ret, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ret:
                    yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + buf.tobytes() + b"\r\n"
                continue

            small = cv2.resize(frame, (0, 0), fx=0.25, fy=0.25)
            rgb_small = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)

            locs = face_recognition.face_locations(rgb_small, model="hog")
            encs = face_recognition.face_encodings(rgb_small, locs)

            with face_cache_lock:
                known_enc = list(KNOWN_ENCODINGS)
                known_ids = list(KNOWN_EMP_IDS)

            any_unknown = False

            for face_enc, face_loc in zip(encs, locs):
                top, right, bottom, left = [v * 4 for v in face_loc]
                box = (top, right, bottom, left)

                if known_enc:
                    distances = face_recognition.face_distance(known_enc, face_enc)
                    best_idx = int(np.argmin(distances))
                    best_dist = float(distances[best_idx])

                    if best_dist <= threshold:
                        emp_id = known_ids[best_idx]

                        conn = get_db_connection()
                        row = conn.execute(
                            "SELECT emp_id, name, department FROM employees WHERE emp_id=?",
                            (emp_id,)
                        ).fetchone()
                        conn.close()

                        name = row["name"] if row else emp_id
                        department = row["department"] if row else "General"
                        first_name, greeting = greeting_for_name(name)

                        live_ok = check_liveness_blink(rgb_small, face_loc, emp_id)

                        if not live_ok:
                            set_face_overlay(
                                emp_id,
                                "BLINK TO VERIFY",
                                (0, 165, 255),
                                box
                            )
                            continue

                        now = time.time()
                        last = recent_recognitions.get(emp_id, 0)

                        # Keep green box visible while face is being seen
                        set_face_overlay(
                            emp_id,
                            f"VERIFIED  {emp_id}",
                            (0, 255, 0),
                            box
                        )

                        if now - last > DEBOUNCE_SECONDS:
                            recent_recognitions[emp_id] = now
                            _, t_str = save_attendance_event(emp_id, "VERIFIED")

                            with recognition_lock:
                                recognition_state = {
                                    "status": "verified",
                                    "emp_id": emp_id,
                                    "name": name,
                                    "first_name": first_name,
                                    "department": department,
                                    "timestamp": t_str,
                                    "greeting": greeting,
                                    "seq": recognition_state.get("seq", 0) + 1
                                }

                    else:
                        live_ok = check_liveness_blink(rgb_small, face_loc, "__unknown__")

                        if not live_ok:
                            set_face_overlay(
                                "__unknown__",
                                "BLINK TO VERIFY",
                                (0, 165, 255),
                                box
                            )
                            continue

                        any_unknown = True

                        set_face_overlay(
                            "__unknown__",
                            "UNREGISTERED",
                            (0, 0, 255),
                            box
                        )

                else:
                    any_unknown = True

                    set_face_overlay(
                        "__no_profiles__",
                        "NO PROFILES",
                        (0, 0, 255),
                        box
                    )

            if any_unknown:
                now = time.time()
                last_unknown = recent_recognitions.get("__unknown__", 0)

                if now - last_unknown > DEBOUNCE_SECONDS:
                    recent_recognitions["__unknown__"] = now
                    _, t_str = save_attendance_event(None, "UNKNOWN")

                    with recognition_lock:
                        recognition_state = {
                            "status": "unknown",
                            "emp_id": None,
                            "name": None,
                            "first_name": None,
                            "department": None,
                            "timestamp": t_str,
                            "greeting": "Unable to recognise",
                            "seq": recognition_state.get("seq", 0) + 1
                        }

            # Draw persistent overlays after recognition logic
            draw_active_overlays(frame)

            ts = datetime.now().strftime("%Y-%m-%d  %H:%M:%S")
            cv2.putText(frame, ts, (10, frame.shape[0] - 14),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (190, 190, 190), 1)

            cv2.putText(frame, f"Profiles: {len(known_ids)}", (10, 24),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (190, 190, 190), 1)

            ret, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 82])
            if ret:
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + buf.tobytes() + b"\r\n"

    finally:
        cap.release()


def get_dashboard_data(limit=8):
    conn = get_db_connection()
    today = datetime.now().strftime("%Y-%m-%d")
    total = conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0]
    present = conn.execute("SELECT COUNT(*) FROM attendance WHERE date=? AND status='VERIFIED'", (today,)).fetchone()[0]
    unknown = conn.execute("SELECT COUNT(*) FROM attendance WHERE date=? AND status='UNKNOWN'", (today,)).fetchone()[0]
    logs = conn.execute("""
        SELECT a.log_id, a.emp_id, COALESCE(e.name, 'Unknown Face') AS name,
               COALESCE(e.department, '-') AS department, a.date, a.time, a.status
        FROM attendance a
        LEFT JOIN employees e ON a.emp_id = e.emp_id
        WHERE a.date = ?
        ORDER BY a.time DESC
        LIMIT ?
    """, (today, limit)).fetchall()
    conn.close()
    return total, present, unknown, logs


@app.route("/")
def index():
    total, present, unknown, logs = get_dashboard_data()
    settings = get_settings_dict()
    return render_template("index.html", total=total, present=present,
                           unknown=unknown, logs=logs, settings=settings)


@app.route("/scan")
def scan_page():
    settings = get_settings_dict()
    return render_template("scan.html", settings=settings)


@app.route("/register")
def register_page():
    return render_template("register.html")


@app.route("/employees")
def employees_page():
    conn = get_db_connection()
    employees = conn.execute("""
        SELECT e.emp_id, e.name, e.department, e.registered_at,
               COUNT(a.log_id) AS total_logs,
               MAX(a.date || ' ' || a.time) AS last_seen
        FROM employees e
        LEFT JOIN attendance a ON e.emp_id = a.emp_id AND a.status='VERIFIED'
        GROUP BY e.emp_id, e.name, e.department, e.registered_at
        ORDER BY e.registered_at DESC
    """).fetchall()
    conn.close()
    return render_template("employees.html", employees=employees)


@app.route("/register_employee", methods=["POST"])
def register_employee():
    data = request.get_json() or {}
    emp_id = data.get("emp_id", "").strip().upper()
    name = data.get("name", "").strip()
    department = data.get("department", "General").strip() or "General"
    image_b64 = data.get("image", "")

    if not emp_id or not name or not image_b64:
        return jsonify({"status": "error", "message": "Employee ID, name and face image are required."}), 400

    try:
        if "," in image_b64:
            _, encoded = image_b64.split(",", 1)
        else:
            encoded = image_b64
        image_data = base64.b64decode(encoded)

        os.makedirs(IMAGE_DIR, exist_ok=True)
        img_path = os.path.join(IMAGE_DIR, f"{emp_id}.jpg")
        with open(img_path, "wb") as f:
            f.write(image_data)

        test_img = face_recognition.load_image_file(img_path)
        encs = face_recognition.face_encodings(test_img)
        if not encs:
            os.remove(img_path)
            return jsonify({"status": "error", "message": "No face detected. Retake the photo with face centered and good lighting."}), 400

        conn = get_db_connection()
        conn.execute(
            "INSERT OR REPLACE INTO employees (emp_id, name, department, registered_at) VALUES (?, ?, ?, COALESCE((SELECT registered_at FROM employees WHERE emp_id=?), CURRENT_TIMESTAMP))",
            (emp_id, name, department, emp_id)
        )
        conn.commit()
        conn.close()

        sync_and_load_faces()
        return jsonify({"status": "success", "message": f"{name} ({emp_id}) registered successfully."})
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500


@app.route("/delete_employee/<emp_id>", methods=["POST"])
def delete_employee(emp_id):
    emp_id = emp_id.strip().upper()
    conn = get_db_connection()
    conn.execute("DELETE FROM attendance WHERE emp_id=?", (emp_id,))
    conn.execute("DELETE FROM employees WHERE emp_id=?", (emp_id,))
    conn.commit()
    conn.close()

    for ext in [".jpg", ".jpeg", ".png"]:
        path = os.path.join(IMAGE_DIR, f"{emp_id}{ext}")
        if os.path.exists(path):
            os.remove(path)

    sync_and_load_faces()
    flash(f"Registration removed for {emp_id}.", "success")
    return redirect(url_for("employees_page"))


@app.route("/verify_location", methods=["POST"])
def verify_location():
    data = request.get_json() or {}
    user_lat = data.get("lat")
    user_lon = data.get("lon")
    if user_lat is None or user_lon is None:
        return jsonify({"status": "error", "message": "Invalid coordinates."}), 400

    settings = get_settings_dict()
    dist = calculate_distance(settings["campus_lat"], settings["campus_lon"], float(user_lat), float(user_lon))
    if dist <= settings["allowed_radius_m"]:
        return jsonify({
            "status": "success",
            "distance": round(dist, 1),
            "message": f"Within range — {round(dist, 1)} m from registered location."
        })
    return jsonify({
        "status": "denied",
        "distance": round(dist, 1),
        "message": f"Out of range — {round(dist, 1)} m from registered location."
    })


@app.route("/video_feed")
def video_feed():
    cam = request.args.get("cam") or get_setting("camera_source", DEFAULT_CAMERA_SOURCE)
    return Response(gen_frames(cam), mimetype="multipart/x-mixed-replace; boundary=frame")

@app.route("/recognition_events")
def recognition_events():
    import json

    def event_stream():
        # Start from current sequence so old greeting is NOT replayed on page load
        with recognition_lock:
            last_seq = recognition_state.get("seq", 0)

        while True:
            with recognition_lock:
                state = dict(recognition_state)

            if state.get("status") != "idle" and state.get("seq", 0) != last_seq:
                last_seq = state.get("seq", 0)
                yield f"data: {json.dumps(state)}\n\n"

            time.sleep(0.2)

    return Response(
        stream_with_context(event_stream()),
        content_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@app.route("/list_cameras")
def list_cameras():
    available = []
    for i in range(6):
        cap = cv2.VideoCapture(i)
        if cap.isOpened():
            available.append({"index": i, "label": f"Camera {i}" + (" (Built-in)" if i == 0 else " (External)")})
            cap.release()
    if not available:
        available.append({"index": 0, "label": "Camera 0"})
    return jsonify(available)


@app.route("/logs")
def logs():
    conn = get_db_connection()
    all_logs = conn.execute("""
        SELECT a.log_id, a.emp_id, COALESCE(e.name, 'Unknown Face') AS name,
               COALESCE(e.department, '-') AS department, a.date, a.time, a.status
        FROM attendance a
        LEFT JOIN employees e ON a.emp_id = e.emp_id
        ORDER BY a.date DESC, a.time DESC
    """).fetchall()
    conn.close()
    return render_template("logs.html", logs=all_logs)


@app.route("/export_logs")
def export_logs():
    conn = get_db_connection()
    rows = conn.execute("""
        SELECT a.log_id, a.emp_id, COALESCE(e.name, 'Unknown Face') AS name,
               COALESCE(e.department, '-') AS department, a.date, a.time, a.status
        FROM attendance a
        LEFT JOIN employees e ON a.emp_id = e.emp_id
        ORDER BY a.date DESC, a.time DESC
    """).fetchall()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Log ID", "Employee ID", "Name", "Department", "Date", "Time", "Status"])
    for row in rows:
        writer.writerow([row["log_id"], row["emp_id"] or "-", row["name"], row["department"], row["date"], row["time"], row["status"]])

    filename = f"attendance_{datetime.now().strftime('%Y-%m-%d')}.csv"
    return Response(output.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


@app.route("/clear_logs", methods=["POST"])
def clear_logs():
    conn = get_db_connection()
    conn.execute("DELETE FROM attendance")
    conn.commit()
    conn.close()
    flash("Attendance logs cleared.", "success")
    return redirect(url_for("logs"))


@app.route("/settings", methods=["GET", "POST"])
def settings_page():
    if request.method == "POST":
        set_setting("allowed_radius_m", request.form.get("allowed_radius_m", DEFAULT_ALLOWED_RADIUS_METERS))
        set_setting("campus_lat", request.form.get("campus_lat", DEFAULT_CAMPUS_LAT))
        set_setting("campus_lon", request.form.get("campus_lon", DEFAULT_CAMPUS_LON))
        set_setting("camera_source", request.form.get("camera_source", DEFAULT_CAMERA_SOURCE).strip() or DEFAULT_CAMERA_SOURCE)
        set_setting("confidence_threshold", request.form.get("confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD))
        flash("Settings saved successfully.", "success")
        return redirect(url_for("settings_page"))
    return render_template("settings.html", settings=get_settings_dict())


@app.route("/stats")
def stats():
    total, present, unknown, _ = get_dashboard_data(limit=1)
    return jsonify({
        "total": total,
        "present": present,
        "unknown": unknown,
        "profiles": len(KNOWN_EMP_IDS)
    })


if __name__ == "__main__":
    app.run(debug=False, port=5000, threaded=True)
