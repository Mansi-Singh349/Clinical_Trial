"""
seed_data.py — Populate the database with realistic sample data for demo.
Run: python seed_data.py
"""
import sqlite3, json, random
from datetime import datetime, timedelta

DB = "clinical.db"

PATIENTS = [
    ("PT-2024-001", 34, "120/80", "CardioShield", 50.0),
    ("PT-2024-002", 67, "180/110", "Metformin", 500.0),
    ("PT-2024-003", -5, "90/60", "Aspirin", 100.0),        # invalid age
    ("PT-2024-004", 45, "140/92", "CardioShield", 9999.0), # insane dosage
    ("PT-2024-005", 52, None, "Lisinopril", 10.0),          # missing BP
    ("PT-2024-006", 28, "115/75", "Atorvastatin", 20.0),
    ("PT-2024-007", 71, "155/98", "Amlodipine", 5.0),
]

PROTOCOLS = [
    ("CardioShield Phase III", "Phase III",
     json.dumps(["Age 30-70","Hypertension diagnosis","Informed consent"]),
     json.dumps(["Pregnancy","Renal impairment","Prior allergy"]),
     json.dumps(["Week 0: Screening","Week 4: Visit 1","Week 12: Endpoint"]),
    ),
    ("DiabetaX Phase II", "Phase II",
     json.dumps(["Age 18-60","T2DM diagnosis","HbA1c > 7.5%"]),
     json.dumps(["Insulin use","Liver failure","BMI > 45"]),
     json.dumps(["Day 0: Baseline","Week 2: Safety","Week 8: Primary"]),
    ),
]

USERS = ["analyst", "nurse_1", "dr_smith", "admin", "auditor"]
ACTIONS = ["upload_protocol","upload_patient","view_data","export_records","delete_record","view_phi"]

def ts(minutes_ago):
    return (datetime.now() - timedelta(minutes=minutes_ago)).isoformat()

def main():
    conn = sqlite3.connect(DB)
    c = conn.cursor()

    # Patients
    for pid, age, bp, drug, dosage in PATIENTS:
        raw = f"Patient ID: {pid}\nAge: {age}\nBP: {bp}\nDrug: {drug}\nDosage: {dosage}"
        c.execute("INSERT INTO patients (patient_id,age,bp,drug,dosage,raw,redacted,created_at) VALUES (?,?,?,?,?,?,?,?)",
                  (pid,age,bp,drug,dosage,raw,raw,ts(random.randint(5,1440))))

    # Protocols
    for title,phase,inc,exc,sched in PROTOCOLS:
        raw = f"Protocol: {title}\nPhase: {phase}"
        c.execute("INSERT INTO protocols (title,phase,inclusion,exclusion,schedule,raw,created_at) VALUES (?,?,?,?,?,?,?)",
                  (title,phase,inc,exc,sched,raw,ts(random.randint(60,2880))))

    # Access logs
    risks = []
    for i in range(40):
        user = random.choice(USERS)
        action = random.choice(ACTIONS)
        risk = "High" if i < 5 else ("Medium" if i < 15 else "Low")
        c.execute("INSERT INTO access_logs (user,action,ip,timestamp,risk) VALUES (?,?,?,?,?)",
                  (user,action,"192.168.1."+str(random.randint(1,50)),ts(random.randint(1,300)),risk))

    # Alerts
    ALERT_DATA = [
        ("PHI","PHI detected in patient upload: name, phone","High"),
        ("Inconsistency","[PT-2024-003] Invalid age: -5","High"),
        ("Inconsistency","[PT-2024-004] Dangerously high dosage: 9999.0mg","High"),
        ("Inconsistency","[PT-2024-005] Missing blood pressure","Low"),
        ("Security","Suspicious activity: analyst performed export_records (High risk)","High"),
        ("Inconsistency","[PT-2024-006] Missing dosage field","Low"),
    ]
    for atype, msg, sev in ALERT_DATA:
        c.execute("INSERT INTO alerts (alert_type,message,severity,timestamp) VALUES (?,?,?,?)",
                  (atype,msg,sev,ts(random.randint(1,200))))

    conn.commit()
    conn.close()
    print("✅ Sample data seeded successfully!")
    print("   Patients:", len(PATIENTS))
    print("   Protocols:", len(PROTOCOLS))
    print("   Access logs: 40")
    print("   Alerts:", len(ALERT_DATA))

if __name__ == "__main__":
    main()
