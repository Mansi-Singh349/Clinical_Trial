# 🏥 ClinicalAI — Trial Data Management & Security Platform

A hackathon-ready, AI-powered clinical trial data management system with PHI detection,
security monitoring, inconsistency alerts, and a real-time dashboard.

---

## 🚀 Quick Start

### 1. Install dependencies
```bash
pip install flask
```

### 2. Initialize & seed the database
```bash
python app.py &        # starts Flask (also creates the DB)
# OR run once to init:
python -c "import app; app.init_db()"

# Then seed with sample data:
python seed_data.py
```

### 3. Run the application
```bash
python app.py
```

Open your browser at: **http://localhost:5000**

---

## 📁 Project Structure
```
.
├── app.py            ← Flask backend (all logic)
├── seed_data.py      ← Demo data seeder
├── requirements.txt
├── clinical.db       ← SQLite database (auto-created)
└── templates/
    └── index.html    ← Full-stack frontend (single page app)
```

---

## 🔌 API Endpoints

| Method | Endpoint               | Description                        |
|--------|------------------------|------------------------------------|
| POST   | /upload-protocol       | Parse & store trial protocol       |
| POST   | /upload-patient        | Process patient data, detect PHI   |
| GET    | /structured-data       | Retrieve all patient records       |
| GET    | /alerts                | Get all system alerts              |
| POST   | /alerts/resolve/<id>   | Mark alert as resolved             |
| GET    | /risk-score?user=X     | Get risk score for a user          |
| GET    | /security-log          | Access logs with risk levels       |
| GET    | /stats                 | Dashboard summary statistics       |
| GET    | /protocols             | Get all uploaded protocols         |

---

## 🧠 AI Modules

### 1. Protocol Reader
- Regex + NLP to extract: trial phase, inclusion/exclusion criteria, visit schedule
- Input: freeform text  →  Output: structured JSON

### 2. PHI Detection & Redaction
- Detects: full names, phone numbers, email addresses, SSNs, MRNs, dates of birth
- Auto-redacts using pattern substitution
- Triggers High-severity alert on detection

### 3. Data Inconsistency Detection
- Age validation: < 0 or > 120 = invalid; < 18 = below inclusion minimum
- Dosage validation: ≤ 0 or > 5000mg flagged
- Blood pressure: systolic > 180 or diastolic > 120 = critical
- Missing fields: required fields tracked and alerted

### 4. Security & Access Monitoring
- Every API call logs: user, action, IP, timestamp, risk level
- Risk scoring: based on action count per 10-minute window
  - Low: < 7 actions
  - Medium: 7–14 actions
  - High: ≥ 15 actions → auto-generates security alert

---

## 🎮 Demo Flow

1. **Dashboard** → See overview stats
2. **Protocol Reader** → Click "Load Sample" → "Parse Protocol"
3. **Patient Upload** → Click "Load Sample" → "Process"
   - Observe: PHI detected (name, phone)
   - Observe: Data inconsistency alerts
   - Observe: Redacted output
4. **Alerts Panel** → View all alerts by type
5. **Security Logs** → See all access events with risk levels
6. **Risk Monitor** → Enter username → Check risk score

---

## 🏗️ Team Architecture

| Role       | Module                        |
|------------|-------------------------------|
| Person 1   | Protocol Reader (`parse_protocol`)    |
| Person 2   | PHI + Data Structuring (`detect_and_redact`, `extract_patient_fields`) |
| Person 3   | Security + Inconsistency (`log_access`, `check_inconsistencies`)       |
| Person 4   | Dashboard + Integration (HTML/JS frontend + Flask routes)              |
