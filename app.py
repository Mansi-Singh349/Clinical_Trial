from flask import Flask, request, jsonify, render_template, Response
import sqlite3, json, re, random, io, csv
from datetime import datetime, timedelta

try:
    import pdfplumber
    PDF_SUPPORTED = True
except ImportError:
    PDF_SUPPORTED = False

app = Flask(__name__)
DB = "clinical.db"

# ══════════════════════════════════════════════════════════════════════════════
# DATABASE
# ══════════════════════════════════════════════════════════════════════════════
def init_db():
    conn = sqlite3.connect(DB)
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS patients (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id TEXT, age INTEGER, bp TEXT, drug TEXT, dosage REAL,
        gender TEXT, visit TEXT, site TEXT,
        confidence TEXT, raw TEXT, redacted TEXT, source TEXT, created_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS protocols (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT, phase TEXT, inclusion TEXT, exclusion TEXT,
        schedule TEXT, endpoints TEXT, raw TEXT, created_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS access_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user TEXT, action TEXT, ip TEXT, timestamp TEXT, risk TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        alert_type TEXT, message TEXT, severity TEXT, timestamp TEXT,
        resolved INTEGER DEFAULT 0, patient_id TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS audit_trail (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        record_type TEXT, record_id TEXT, field TEXT,
        old_value TEXT, new_value TEXT, changed_by TEXT,
        reason TEXT, timestamp TEXT)""")
    conn.commit()
    conn.close()

def get_conn():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

# ══════════════════════════════════════════════════════════════════════════════
# PROBLEM 1 — PDF EXTRACTION
# ══════════════════════════════════════════════════════════════════════════════
def extract_text_from_pdf(file_bytes):
    if not PDF_SUPPORTED:
        return "", "PDF support not available. Run: pip install pdfplumber"
    try:
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        return text, None
    except Exception as e:
        return "", str(e)

# ══════════════════════════════════════════════════════════════════════════════
# PROBLEM 2+4 — PROTOCOL PARSING WITH CONFIDENCE SCORES
# ══════════════════════════════════════════════════════════════════════════════
def parse_protocol(text):
    text_lower = text.lower()
    confidence = {}

    phase, phase_conf = "Unknown", 0
    for p in ["phase iv","phase iii","phase ii","phase i","phase 4","phase 3","phase 2","phase 1"]:
        if p in text_lower:
            phase = p.replace("phase ","Phase ").replace("iv","IV").replace("iii","III").replace("ii","II").replace("i","I")
            phase_conf = 95; break
    confidence["phase"] = phase_conf

    inclusion, inc_conf = [], 40
    m = re.search(r'inclusion[:\s]+(.*?)(?=exclusion|visit|schedule|endpoint|$)', text, re.I|re.DOTALL)
    if m:
        inclusion = [i.strip() for i in re.split(r'[\n\r;•\-]+', m.group(1)) if len(i.strip()) > 5][:6]
        inc_conf = min(92, 55 + len(inclusion)*6)
    if not inclusion:
        inclusion = ["Age 18–65", "Informed consent obtained", "Diagnosed with target condition"]
    confidence["inclusion"] = inc_conf

    exclusion, exc_conf = [], 40
    m = re.search(r'exclusion[:\s]+(.*?)(?=visit|schedule|endpoint|phase|$)', text, re.I|re.DOTALL)
    if m:
        exclusion = [i.strip() for i in re.split(r'[\n\r;•\-]+', m.group(1)) if len(i.strip()) > 5][:6]
        exc_conf = min(92, 55 + len(exclusion)*6)
    if not exclusion:
        exclusion = ["Pregnant or lactating", "Severe renal impairment", "Prior allergic reaction"]
    confidence["exclusion"] = exc_conf

    schedule, sch_conf = [], 40
    m = re.search(r'(?:visit|schedule)[:\s]+(.*?)(?=inclusion|exclusion|endpoint|$)', text, re.I|re.DOTALL)
    if m:
        schedule = [i.strip() for i in re.split(r'[\n\r;•\-]+', m.group(1)) if len(i.strip()) > 5][:8]
        sch_conf = min(90, 50 + len(schedule)*5)
    if not schedule:
        schedule = ["Week 0: Screening","Week 4: Visit 1","Week 12: Primary endpoint","Week 24: Follow-up"]
    confidence["schedule"] = sch_conf

    endpoints, ep_conf = [], 30
    m = re.search(r'(?:endpoint|objective)[:\s]+(.*?)(?=inclusion|exclusion|visit|$)', text, re.I|re.DOTALL)
    if m:
        endpoints = [i.strip() for i in re.split(r'[\n\r;•\-]+', m.group(1)) if len(i.strip()) > 5][:4]
        ep_conf = min(88, 45 + len(endpoints)*10)
    if not endpoints:
        endpoints = ["Primary: Change in primary outcome at Week 12", "Secondary: Safety and tolerability"]
    confidence["endpoints"] = ep_conf

    title_m = re.search(r'(?:trial|study|protocol)[:\s]+([^\n\.]{5,80})', text, re.I)
    title = title_m.group(1).strip() if title_m else "Clinical Trial Protocol"
    confidence["title"] = 85 if title_m else 30

    confidence["overall"] = int(sum(confidence.values()) / len(confidence))
    return {"title":title,"phase":phase,"inclusion":inclusion,"exclusion":exclusion,
            "schedule":schedule,"endpoints":endpoints,"confidence":confidence}

# ══════════════════════════════════════════════════════════════════════════════
# PROBLEM 1+6 — PHI DETECTION WITH SOURCE SNIPPETS
# ══════════════════════════════════════════════════════════════════════════════
PHI_PATTERNS = {
    "name":    r'\b([A-Z][a-z]+ [A-Z][a-z]+)\b',
    "phone":   r'\b(\+?1?[\s\-.]?\(?\d{3}\)?[\s\-.]?\d{3}[\s\-.]?\d{4})\b',
    "email":   r'\b([a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,})\b',
    "ssn":     r'\b(\d{3}-\d{2}-\d{4})\b',
    "aadhaar": r'\b(\d{4}\s\d{4}\s\d{4})\b',
    "dob":     r'(?:DOB|Date of Birth)[:\s]+([^\n,]{4,20})',
    "mrn":     r'(?:MRN|Medical Record)[:\s#]+(\w+)',
    "address": r'(\d+\s+[A-Z][a-z]+\s+(?:Street|St|Road|Rd|Avenue|Ave|Nagar|Colony))',
}

def _snippet(text, value, ctx=35):
    idx = text.find(value)
    if idx < 0: return ""
    s, e = max(0,idx-ctx), min(len(text),idx+len(value)+ctx)
    return "…" + text[s:e].replace("\n"," ") + "…"

def detect_and_redact(text):
    phi_found, redacted = [], text
    for phi_type, pattern in PHI_PATTERNS.items():
        for m in re.findall(pattern, text):
            val = m if isinstance(m, str) else m
            phi_found.append({"type":phi_type,"value":val,"snippet":_snippet(text,val)})
            redacted = redacted.replace(val, f"[{phi_type.upper()}-REDACTED]")
    return phi_found, redacted

# ══════════════════════════════════════════════════════════════════════════════
# PROBLEM 1+6 — PATIENT FIELD EXTRACTION WITH PER-FIELD CONFIDENCE
# ══════════════════════════════════════════════════════════════════════════════
def extract_patient_fields(text):
    fields, confidence, snippets = {}, {}, {}

    def _ex(pattern, name, cast=str, conf_hit=88, conf_miss=0):
        m = re.search(pattern, text, re.I)
        if m:
            try: val = cast(m.group(1).strip())
            except: val = None
            fields[name] = val
            confidence[name] = conf_hit
            snippets[name] = _snippet(text, m.group(0))
        else:
            fields[name] = None; confidence[name] = conf_miss

    pid = re.search(r'(?:patient[\s_]?id|pid|subject)[:\s#]+(\w[\w\-]+)', text, re.I)
    fields["patient_id"] = pid.group(1) if pid else f"P{random.randint(1000,9999)}"
    confidence["patient_id"] = 90 if pid else 25
    snippets["patient_id"] = _snippet(text, pid.group(0)) if pid else ""

    _ex(r'age[:\s]+(\d{1,3})', "age", int)
    _ex(r'(?:bp|blood[\s_]?pressure)[:\s]+(\d{2,3}/\d{2,3})', "bp")
    _ex(r'(?:drug|medication|treatment)[:\s]+([a-zA-Z][a-zA-Z\s\-]{1,30}?)(?:\n|,|;|$)', "drug", str, 85)
    _ex(r'dosage?[:\s]+([\d.]+)\s*(?:mg|mcg|ml|g|IU)?', "dosage", float, 85)
    _ex(r'(?:gender|sex)[:\s]+(male|female|m|f|other)', "gender", str.title)
    _ex(r'(?:visit|week|day)\s*(?:\d+)?[:\s]+([^\n,]{3,30})', "visit", str, 75)
    _ex(r'(?:site|center|hospital|clinic)[:\s]+([^\n,]{3,40})', "site", str, 80)

    filled = [v for v in confidence.values() if v > 0]
    confidence["overall"] = int(sum(filled)/max(1,len(filled)))
    return fields, confidence, snippets

# ══════════════════════════════════════════════════════════════════════════════
# PROBLEM 2+4 — INCONSISTENCY DETECTION WITH GCP REFERENCES
# ══════════════════════════════════════════════════════════════════════════════
def check_inconsistencies(fields):
    issues = []

    age = fields.get("age")
    if age is not None:
        if age < 0 or age > 120:
            issues.append({"field":"age","message":f"Invalid age: {age}","severity":"High",
                           "rule":"Age must be 0–120","gcp_ref":"ICH E6(R2) 4.9.1"})
        elif age < 18:
            issues.append({"field":"age","message":f"Age {age} below protocol minimum (18)","severity":"Medium",
                           "rule":"Inclusion criterion: Age ≥ 18","gcp_ref":"Protocol §3.1"})
        elif age > 75:
            issues.append({"field":"age","message":f"Age {age} — verify elderly dosing protocol","severity":"Low",
                           "rule":"Dose adjustment required for age >75","gcp_ref":"ICH E7"})
    else:
        issues.append({"field":"age","message":"Age missing — mandatory field","severity":"Medium",
                       "rule":"Age required per CRF","gcp_ref":"21 CFR 312.62"})

    dosage = fields.get("dosage")
    if dosage is not None:
        if dosage > 5000:
            issues.append({"field":"dosage","message":f"Dangerously high dosage: {dosage} mg","severity":"High",
                           "rule":"Max dose = 5000 mg per protocol","gcp_ref":"Protocol §5.2"})
        elif dosage <= 0:
            issues.append({"field":"dosage","message":f"Invalid dosage: {dosage}","severity":"High",
                           "rule":"Dosage must be > 0","gcp_ref":"Protocol §5.2"})
        elif dosage > 1000:
            issues.append({"field":"dosage","message":f"Dosage {dosage} mg exceeds 1000 mg — confirm with PI","severity":"Medium",
                           "rule":"PI sign-off required for doses >1000 mg","gcp_ref":"Protocol §5.3"})
    else:
        issues.append({"field":"dosage","message":"Dosage missing","severity":"Low",
                       "rule":"Dosage required for CRF","gcp_ref":"ICH E6(R2) 8.3.5"})

    bp = fields.get("bp")
    if bp:
        try:
            sys_bp, dia_bp = map(int, bp.split("/"))
            if sys_bp > 180 or dia_bp > 120:
                issues.append({"field":"bp","message":f"CRITICAL: BP {bp} — study stopping rule triggered","severity":"High",
                               "rule":"BP >180/120 = immediate stopping rule","gcp_ref":"Protocol §7.1"})
            elif sys_bp > 160 or dia_bp > 100:
                issues.append({"field":"bp","message":f"Elevated BP {bp} — enhanced monitoring required","severity":"Medium",
                               "rule":"BP 160–180/100–120 = enhanced monitoring","gcp_ref":"Protocol §7.2"})
            elif sys_bp < 70:
                issues.append({"field":"bp","message":f"Critically low BP: {bp}","severity":"High",
                               "rule":"SBP <70 = stopping rule","gcp_ref":"Protocol §7.1"})
        except:
            issues.append({"field":"bp","message":f"BP format invalid: '{bp}' — expected SYS/DIA","severity":"Medium",
                           "rule":"BP must be numeric SYS/DIA","gcp_ref":"CRF §4"})
    else:
        issues.append({"field":"bp","message":"Blood pressure missing","severity":"Low",
                       "rule":"BP required at each visit","gcp_ref":"Protocol §4.3"})

    for f in ["drug","patient_id"]:
        if not fields.get(f):
            issues.append({"field":f,"message":f"Missing required field: {f}","severity":"Medium",
                           "rule":f"{f} is mandatory","gcp_ref":"ICH E6(R2) 4.9"})
    return issues

# ══════════════════════════════════════════════════════════════════════════════
# PROBLEM 3 — CDISC SDTM EXPORT
# ══════════════════════════════════════════════════════════════════════════════
SDTM_MAP = {"patient_id":"USUBJID","age":"AGE","gender":"SEX","bp":"VSORRES",
            "drug":"EXTRT","dosage":"EXDOSE","visit":"VISIT","site":"SITEID"}

def to_sdtm(row):
    return {SDTM_MAP.get(k,k.upper()): v for k,v in row.items()
            if k in SDTM_MAP and v is not None}

# ══════════════════════════════════════════════════════════════════════════════
# PROBLEM 5 — AUDIT TRAIL
# ══════════════════════════════════════════════════════════════════════════════
def write_audit(record_type, record_id, field, old_val, new_val, user, reason=""):
    conn = sqlite3.connect(DB)
    conn.execute(
        "INSERT INTO audit_trail (record_type,record_id,field,old_value,new_value,changed_by,reason,timestamp) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (record_type, str(record_id), field, str(old_val), str(new_val), user, reason,
         datetime.now().isoformat()))
    conn.commit(); conn.close()

# ══════════════════════════════════════════════════════════════════════════════
# SECURITY
# ══════════════════════════════════════════════════════════════════════════════
def compute_risk(user):
    conn = sqlite3.connect(DB)
    since = (datetime.now()-timedelta(minutes=10)).isoformat()
    count = conn.execute("SELECT COUNT(*) FROM access_logs WHERE user=? AND timestamp>?",
                         (user,since)).fetchone()[0]
    conn.close()
    return "High" if count>=15 else "Medium" if count>=7 else "Low"

def log_access(user, action, ip="127.0.0.1"):
    risk = compute_risk(user)
    ts = datetime.now().isoformat()
    conn = sqlite3.connect(DB)
    conn.execute("INSERT INTO access_logs (user,action,ip,timestamp,risk) VALUES (?,?,?,?,?)",
                 (user,action,ip,ts,risk))
    if risk=="High":
        conn.execute("INSERT INTO alerts (alert_type,message,severity,timestamp) VALUES (?,?,?,?)",
                     ("Security",f"Suspicious: {user} → {action} (HIGH rate)","High",ts))
    conn.commit(); conn.close()
    return risk

def save_alert(atype, msg, sev, patient_id=""):
    conn = sqlite3.connect(DB)
    conn.execute("INSERT INTO alerts (alert_type,message,severity,timestamp,patient_id) VALUES (?,?,?,?,?)",
                 (atype,msg,sev,datetime.now().isoformat(),patient_id))
    conn.commit(); conn.close()

# ══════════════════════════════════════════════════════════════════════════════
# ROUTES
# ══════════════════════════════════════════════════════════════════════════════
@app.route("/")
def index(): return render_template("index.html")

@app.route("/pdf-supported")
def pdf_check(): return jsonify({"supported":PDF_SUPPORTED})

# ── Protocol ──────────────────────────────────────────────────────────────────
@app.route("/upload-protocol", methods=["POST"])
def upload_protocol():
    if request.content_type and "multipart" in request.content_type:
        user = request.form.get("user","analyst")
        f = request.files.get("file")
        if not f: return jsonify({"error":"No file"}),400
        ext = f.filename.rsplit(".",1)[-1].lower()
        text, err = (extract_text_from_pdf(f.read()) if ext=="pdf"
                     else (f.read().decode("utf-8","ignore"),None))
        if err: return jsonify({"error":err}),400
        source = ext
    else:
        data = request.json or {}
        text = data.get("text",""); user = data.get("user","analyst"); source="text"

    log_access(user,"upload_protocol")
    result = parse_protocol(text)
    conn = sqlite3.connect(DB)
    conn.execute("INSERT INTO protocols (title,phase,inclusion,exclusion,schedule,endpoints,raw,created_at) "
                 "VALUES (?,?,?,?,?,?,?,?)",
                 (result["title"],result["phase"],
                  json.dumps(result["inclusion"]),json.dumps(result["exclusion"]),
                  json.dumps(result["schedule"]),json.dumps(result["endpoints"]),
                  text[:5000],datetime.now().isoformat()))
    rid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.commit(); conn.close()
    write_audit("protocol",rid,"created","",result["title"],user,f"Uploaded via {source}")
    return jsonify({"success":True,"data":result,"source":source})

# ── Patient ───────────────────────────────────────────────────────────────────
@app.route("/upload-patient", methods=["POST"])
def upload_patient():
    if request.content_type and "multipart" in request.content_type:
        user = request.form.get("user","nurse")
        f = request.files.get("file")
        if not f: return jsonify({"error":"No file"}),400
        ext = f.filename.rsplit(".",1)[-1].lower()
        text, err = (extract_text_from_pdf(f.read()) if ext=="pdf"
                     else (f.read().decode("utf-8","ignore"),None))
        if err: return jsonify({"error":err}),400
        source = ext
    else:
        data = request.json or {}
        text = data.get("text",""); user = data.get("user","nurse"); source="text"

    log_access(user,"upload_patient")
    phi_found, redacted = detect_and_redact(text)
    fields, confidence, snippets = extract_patient_fields(text)
    issues = check_inconsistencies(fields)

    pid = fields.get("patient_id","?")
    for issue in issues:
        save_alert("Inconsistency",
                   f"[{pid}] {issue['message']} | {issue.get('gcp_ref','')}",
                   issue["severity"], pid)
    if phi_found:
        save_alert("PHI",
                   f"PHI in upload for {pid}: {', '.join(set(p['type'] for p in phi_found))}",
                   "High", pid)

    conn = sqlite3.connect(DB)
    conn.execute(
        "INSERT INTO patients (patient_id,age,bp,drug,dosage,gender,visit,site,"
        "confidence,raw,redacted,source,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (pid, fields.get("age"), fields.get("bp"), fields.get("drug"),
         fields.get("dosage"), fields.get("gender"), fields.get("visit"), fields.get("site"),
         json.dumps(confidence), text[:5000], redacted[:5000], source, datetime.now().isoformat()))
    row_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.commit(); conn.close()
    write_audit("patient",row_id,"created","",pid,user,f"Auto-extracted via {source}")

    return jsonify({"success":True,"fields":fields,"confidence":confidence,"snippets":snippets,
                    "phi_detected":phi_found,"redacted":redacted,"issues":issues,"source":source})

# ── Edit with audit ───────────────────────────────────────────────────────────
@app.route("/patient/<int:pid>/edit", methods=["POST"])
def edit_patient(pid):
    data = request.json or {}
    field = data.get("field"); new_val = data.get("value")
    user = data.get("user","editor"); reason = data.get("reason","Manual correction")
    allowed = {"age","bp","drug","dosage","gender","visit","site"}
    if field not in allowed: return jsonify({"error":"Field not editable"}),400
    conn = sqlite3.connect(DB)
    row = conn.execute(f"SELECT {field} FROM patients WHERE id=?",(pid,)).fetchone()
    if not row: conn.close(); return jsonify({"error":"Not found"}),404
    old_val = row[0]
    conn.execute(f"UPDATE patients SET {field}=? WHERE id=?",(new_val,pid))
    conn.commit(); conn.close()
    write_audit("patient",pid,field,old_val,new_val,user,reason)
    log_access(user,f"edit_patient_{field}")
    return jsonify({"success":True,"old":old_val,"new":new_val})

# ── Read endpoints ────────────────────────────────────────────────────────────
@app.route("/structured-data")
def structured_data():
    log_access("viewer","view_data")
    conn = get_conn()
    rows = [dict(r) for r in conn.execute("SELECT * FROM patients ORDER BY id DESC LIMIT 100")]
    conn.close(); return jsonify(rows)

@app.route("/export/sdtm.csv")
def export_sdtm():
    log_access("exporter","export_sdtm")
    conn = get_conn()
    rows = [dict(r) for r in conn.execute("SELECT * FROM patients ORDER BY id")]
    conn.close()
    if not rows: return Response("No data",mimetype="text/plain")
    sdtm_rows = [to_sdtm(r) for r in rows]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(SDTM_MAP.values()))
    w.writeheader(); w.writerows(sdtm_rows)
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition":"attachment;filename=sdtm_export.csv"})

@app.route("/alerts")
def get_alerts():
    conn = get_conn()
    rows = [dict(r) for r in conn.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT 200")]
    conn.close(); return jsonify(rows)

@app.route("/alerts/resolve/<int:alert_id>", methods=["POST"])
def resolve_alert(alert_id):
    data = request.json or {}
    user = data.get("user","reviewer")
    conn = sqlite3.connect(DB)
    conn.execute("UPDATE alerts SET resolved=1 WHERE id=?",(alert_id,))
    conn.commit(); conn.close()
    write_audit("alert",alert_id,"resolved","0","1",user,"Manually resolved")
    return jsonify({"success":True})

@app.route("/risk-score")
def risk_score():
    user = request.args.get("user","admin")
    risk = compute_risk(user)
    conn = get_conn()
    total = conn.execute("SELECT COUNT(*) FROM access_logs WHERE user=?",(user,)).fetchone()[0]
    recent = conn.execute("SELECT COUNT(*) FROM access_logs WHERE user=? AND timestamp>?",
                          (user,(datetime.now()-timedelta(minutes=10)).isoformat())).fetchone()[0]
    conn.close()
    return jsonify({"user":user,"risk":risk,"total_actions":total,"recent_10min":recent})

@app.route("/security-log")
def security_log():
    conn = get_conn()
    rows = [dict(r) for r in conn.execute("SELECT * FROM access_logs ORDER BY id DESC LIMIT 200")]
    conn.close(); return jsonify(rows)

@app.route("/audit-trail")
def audit_trail():
    conn = get_conn()
    rows = [dict(r) for r in conn.execute("SELECT * FROM audit_trail ORDER BY id DESC LIMIT 200")]
    conn.close(); return jsonify(rows)

@app.route("/stats")
def stats():
    conn = get_conn()
    r = lambda q: conn.execute(q).fetchone()[0]
    s = {"patients":r("SELECT COUNT(*) FROM patients"),
         "protocols":r("SELECT COUNT(*) FROM protocols"),
         "active_alerts":r("SELECT COUNT(*) FROM alerts WHERE resolved=0"),
         "high_severity":r("SELECT COUNT(*) FROM alerts WHERE severity='High' AND resolved=0"),
         "access_logs":r("SELECT COUNT(*) FROM access_logs"),
         "audit_entries":r("SELECT COUNT(*) FROM audit_trail")}
    conn.close(); return jsonify(s)

@app.route("/protocols")
def get_protocols():
    conn = get_conn()
    rows = [dict(r) for r in conn.execute("SELECT * FROM protocols ORDER BY id DESC LIMIT 10")]
    conn.close()
    for r in rows:
        for f in ["inclusion","exclusion","schedule","endpoints"]:
            try: r[f] = json.loads(r[f])
            except: pass
    return jsonify(rows)

if __name__ == "__main__":
    init_db()
    app.run(debug=True, port=5000)
