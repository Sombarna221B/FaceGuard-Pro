# FaceGuard Pro - Face Recognition Attendance System

FaceGuard Pro is a face recognition based attendance system built using Python Flask, OpenCV, SQLite, HTML, CSS and JavaScript. It provides a professional admin dashboard for employee registration, employee management, attendance monitoring, logs, settings and a separate kiosk scan mode for employees.

The system supports face-based attendance marking, admin-only dashboard access, employee registration/removal, CSV export, configurable camera source, distance settings, browser-based voice greeting, sound alerts and basic liveness detection using blink verification to reduce photo/mobile-screen spoofing.

---

## Project Screenshots

### Admin Login

![Admin Login](assets/screenshots/login.png)

### Admin Dashboard

![Admin Dashboard](assets/screenshots/dashboard.png)

### Employee Registration

![Register Employee](assets/screenshots/register.png)

### Employee Management

![Employee](assets/screenshots/emp_management.png)

### Logs and Reports

![Logs and Reports](assets/screenshots/logs.png)

### System Settings

![System Settings](assets/screenshots/settings.png)

### Employee Kiosk Scan Mode

![Kiosk Scan](assets/screenshots/kiosk_scan.png)

---

## Features

* Secure admin login
* Professional admin dashboard
* Employee registration with face capture
* Employee management and remove registration option
* Employee-facing kiosk scan mode
* Face recognition based attendance marking
* Blink-based liveness verification to reduce photo/mobile image spoofing
* Voice greeting after successful recognition
* Unknown face alert
* Persistent colored face overlays:

  * Yellow: Blink to verify
  * Green: Verified employee
  * Red: Unregistered face
* Attendance logs and reports
* CSV export
* Clear logs option
* Configurable camera source
* Configurable allowed distance/radius
* Organized Flask project structure

---

## Default Admin Login

```text
Username: admin
Password: Admin@123
```

Admin pages are protected. Employees do not need login. Employees only use the kiosk scan page.

---

## System Workflow

```text
Admin Login
      ↓
Register Employee
      ↓
Capture Face Image
      ↓
Store Employee Details and Face Profile
      ↓
Employee Uses Kiosk Scan
      ↓
Blink Verification
      ↓
Face Recognition
      ↓
Attendance Marked
      ↓
Admin Views Logs / Exports Report
```

---

## Tech Stack

```text
Backend: Python, Flask
Computer Vision: OpenCV
Face Recognition: face_recognition library
Database: SQLite
Frontend: HTML, CSS, JavaScript
Storage: Local image storage
```

---

## Folder Structure

```text
FACERECOG_PRO
│
├── app.py
├── requirements.txt
├── README.md
├── .gitignore
│
├── templates
│   ├── layout.html
│   ├── kiosk_layout.html
│   ├── login.html
│   ├── index.html
│   ├── register.html
│   ├── employees.html
│   ├── logs.html
│   ├── settings.html
│   └── scan.html
│
├── static
│   ├── css
│   │   └── style.css
│   └── js
│       └── app.js
│
├── instance
│   └── database.db
│
├── data
│   └── employee_images
│
└── assets
    └── screenshots
        ├── login.png
        ├── dashboard.png
        |__ emp_management.png
        ├── register.png
        ├── logs.png
        ├── settings.png
        └── kiosk_scan.png
```

---

## Important Folders

### `app.py`

Contains the Flask backend, routes, database logic, camera streaming, face recognition, attendance marking and liveness detection.

### `templates/`

Contains all HTML pages.

### `static/css/style.css`

Contains the professional UI styling.

### `static/js/app.js`

Contains browser-side logic such as clock, toast notifications, sound alerts and voice greeting.

### `instance/database.db`

SQLite database. It is auto-created when the app runs.

### `data/employee_images/`

Stores registered employee face images.

### `assets/screenshots/`

Stores project screenshots used in this README.

---

## Run Instructions

### 1. Stop old Flask server

Press:

```powershell
Ctrl + C
```

### 2. Install dependencies

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 3. Optional fresh start

This clears database and registered employee images.

```powershell
Remove-Item .\instance\database.db -Force -ErrorAction SilentlyContinue
Remove-Item .\data\employee_images\* -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force .\data\employee_images
```

### 4. Start the app

```powershell
.\.venv\Scripts\python.exe app.py
```

### 5. Open in browser

```text
Admin Panel: http://127.0.0.1:5000
Kiosk Scan: http://127.0.0.1:5000/scan
```

---

## Camera Source Settings

The camera source can be changed from the Settings page.

```text
0 = Built-in laptop camera
1 = External USB webcam
2 = IP camera / camera stream URL
```

For a built-in laptop camera, use:

```text
Camera Source = 0
```

For an external USB webcam, use:

```text
Camera Source = 1
```

For an IP camera or mobile camera stream, use:

```text
Camera Source = 2
```

When using option `2`, provide the camera stream URL supported by the app.

Example IP/mobile camera stream URL:

```text
http://192.168.1.5:8080/video
```

For USB webcam usage, no code change is required. The admin only needs to change the camera source from `0` to `1` in the Settings page.

---

## Liveness Detection

The system includes basic blink-based liveness detection.

This helps prevent attendance from being marked using:

```text
Printed photo
Mobile screen photo
Static face image
```

The user must blink once before the system verifies the face and marks attendance.

---

## Voice and Sound Alerts

The system uses browser-based sound and speech.

For registered employees:

```text
Good morning, FirstName
Good afternoon, FirstName
Good evening, FirstName
Good night, FirstName
```

For unknown faces:

```text
Unable to recognise
```

No MP3 sound files are required. Sound is generated using the browser Web Audio API, and voice uses SpeechSynthesis.

---

## Admin Access

Admin can:

```text
View dashboard
Register employees
Remove employee registration
View logs
Export CSV
Clear logs
Change camera source
Change distance/radius
Open kiosk scan mode
```

Employees do not need login. They only use the kiosk scan screen.

---

## Changing Admin Login

You can change admin login using environment variables without editing code.

PowerShell example:

```powershell
$env:FACEGUARD_ADMIN_USERNAME="admin"
$env:FACEGUARD_ADMIN_PASSWORD="YourNewPassword@123"
.\.venv\Scripts\python.exe app.py
```

---

## Recommended `.gitignore`

```gitignore
.venv/
__pycache__/
*.pyc
instance/
data/employee_images/
*.db
.env
```

Do not upload local/private files such as database, registered employee images or virtual environment.

---

## Future Improvements

* Stronger liveness detection using head movement or depth detection
* Browser-camera capture for mobile/tablet kiosk devices
* Cloud database support
* Role-based admin accounts
* Email attendance reports
* Department-wise analytics
* Deployment support
* Multi-camera support

---

## Project Summary

FaceGuard Pro is a smart face recognition attendance system with an admin dashboard and employee kiosk mode. It automates attendance using face recognition, stores logs in SQLite, supports external camera configuration, prevents basic photo spoofing using blink verification and provides a professional interface for employee and attendance management.

The system is designed as a local admin-kiosk application because it requires real-time camera access and local attendance capture. Deployment is kept as future scope, where browser-based camera capture and cloud database integration can be added.
