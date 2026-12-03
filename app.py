"""Student Performance Portal - Flask + SQLite + Pandas + NumPy + Matplotlib"""
import io, sqlite3, datetime as dt
import numpy as np, pandas as pd
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from flask import (Flask, request, session, redirect, url_for, render_template,
                   send_file, flash, abort, Response)
from jinja2 import DictLoader
from werkzeug.security import generate_password_hash, check_password_hash

# ---- THEME: colours used across the whole app -------------------------------
THEME = dict(bg="#0e1726", panel="#16233a", ink="#e8eef9", accent="#3ee0c3", warn="#ff7a59")
APP_NAME = "Student Academic Portal"
DEFAULT_SUBJECTS = ["Python", "DBMS", "Maths"]   # only used for the built-in sample data
WEIGHTS = {"subjects": 0.5, "internal": 0.2, "final": 0.3}   # overall % rule: edit to match your college
META = {"id", "name", "attendance", "internal", "final"}   # every other CSV column becomes a subject
DB = "portal2.db"
app = Flask(__name__); app.secret_key = "change-me-for-demo"

def db():
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row; return c

def subs():
    c = db(); r = [x[0] for x in c.execute("SELECT subject FROM marks GROUP BY subject ORDER BY MIN(rowid)")]; c.close(); return r

def wtxt():
    return " + ".join(f"{round(v*100)}% {k}" for k, v in WEIGHTS.items())

def add_student(c, sid, name, marks, internal, final, att):
    c.execute("INSERT OR REPLACE INTO students VALUES(?,?,?,?,?)", (sid, name, internal, final, att))
    for k, v in marks.items(): c.execute("INSERT OR REPLACE INTO marks VALUES(?,?,?)", (sid, k, v))
    for pre, pw, role in (("s", "student123", "student"), ("p", "parent123", "parent")):
        c.execute("INSERT OR IGNORE INTO users VALUES(?,?,?,?)", (f"{pre}{sid}", generate_password_hash(pw), role, sid))

def init_db():
    c = db()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY, name TEXT, internal REAL, final REAL, attendance REAL);
    CREATE TABLE IF NOT EXISTS marks(sid INTEGER, subject TEXT, score REAL, PRIMARY KEY(sid, subject));
    CREATE TABLE IF NOT EXISTS users(username TEXT PRIMARY KEY, pw TEXT, role TEXT, student_id INTEGER);
    CREATE TABLE IF NOT EXISTS audit(ts TEXT, user TEXT, action TEXT);""")
    if not c.execute("SELECT 1 FROM students").fetchone():
        rng = np.random.default_rng(7)
        first = "Rahul Priya Arjun Sneha Kiran Ananya Vikram Meera Rohit Divya Karthik Neha Sai Pooja Aditya Isha Varun Lakshmi Manoj Tanvi".split()
        last = "Sharma Reddy Rao Nair Patel Iyer Gupta Das Kumar Singh".split()
        for i in range(40):
            ability = rng.normal(68, 15); att = float(np.clip(ability + rng.normal(10, 10), 40, 100))
            m = {k: round(float(np.clip(ability + rng.normal(0, 8), 20, 100))) for k in DEFAULT_SUBJECTS}
            avg = np.mean(list(m.values()))
            add_student(c, 101 + i, f"{first[i % 20]} {last[(i * 3) % 10]}", m, round(float(np.clip(avg + rng.normal(0, 6), 15, 100))),
                        round(float(np.clip(avg + rng.normal(0, 6), 15, 100))), round(att))
        if not c.execute("SELECT 1 FROM users WHERE role='faculty'").fetchone():
            c.execute("INSERT INTO users VALUES(?,?,?,?)", ("faculty", generate_password_hash("faculty123"), "faculty", None))
        c.commit()
    c.close()

def log(action):
    c = db(); c.execute("INSERT INTO audit VALUES(?,?,?)", (dt.datetime.now().strftime("%d %b %H:%M"), session.get("user"), action)); c.commit(); c.close()

# ---- analysis (Pandas + NumPy) -----------------------------------------------
def grade(p):
    return "O" if p >= 90 else "A" if p >= 80 else "B" if p >= 70 else "C" if p >= 60 else "D" if p >= 50 else "F"

def load():
    S = subs(); c = db()
    st = pd.read_sql("SELECT * FROM students", c); mk = pd.read_sql("SELECT * FROM marks", c); c.close()
    wide = mk.pivot(index="sid", columns="subject", values="score").reindex(columns=S) if len(mk) else pd.DataFrame(columns=S)
    df = st.merge(wide, left_on="id", right_index=True, how="left")
    df["total"] = df[S].sum(axis=1)
    parts = pd.DataFrame({"subjects": df[S].mean(axis=1), "internal": df["internal"], "final": df["final"]})
    w = pd.Series(WEIGHTS)
    df["pct"] = ((parts * w).sum(axis=1) / (parts.notna() * w).sum(axis=1)).fillna(0).round(1)
    df["grade"] = df["pct"].apply(grade)
    df["risk"] = (df["pct"] < 50) | (df["attendance"] < 75)
    df["rank"] = df["pct"].rank(ascending=False, method="min").astype(int)
    return df

def summary(df):
    S = subs(); corr = float(np.corrcoef(df["attendance"], df["pct"])[0, 1]) if len(df) > 2 else 0.0
    sm = df[S].mean().round(1)
    return dict(n=len(df), avg=round(df.pct.mean(), 1), hi=df.pct.max(), lo=df.pct.min(),
                below=int((df.pct < 50).sum()), risk=int(df.risk.sum()), corr=round(corr, 2),
                weakest=sm.idxmin() if len(sm) else "-", sub_avg=sm.to_dict(),
                int_avg=round(df.internal.mean(), 1), fin_avg=round(df.final.mean(), 1),
                dist=df.grade.value_counts().reindex(list("OABCDF"), fill_value=0).to_dict())

# ---- auth ----------------------------------------------------------------------
def need(*roles):
    if session.get("role") not in roles: abort(redirect(url_for("login")))

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        c = db(); u = c.execute("SELECT * FROM users WHERE username=?", (request.form["u"].strip(),)).fetchone(); c.close()
        if u and check_password_hash(u["pw"], request.form["p"]):
            session.update(user=u["username"], role=u["role"], sid=u["student_id"]); log("login")
            return redirect(url_for("home"))
        flash("Wrong username or password.")
    return render_template("login.html")

@app.route("/logout")
def logout(): session.clear(); return redirect(url_for("login"))

@app.route("/")
def home():
    r = session.get("role")
    return redirect(url_for("faculty" if r == "faculty" else "me")) if r else redirect(url_for("login"))

# ---- faculty -------------------------------------------------------------------
@app.route("/faculty")
def faculty():
    need("faculty"); df = load(); q = request.args.get("q", "").lower()
    view = df[df.name.str.lower().str.contains(q) | df.id.astype(str).str.contains(q)] if q else df
    c = db(); aud = c.execute("SELECT * FROM audit ORDER BY rowid DESC LIMIT 8").fetchall(); c.close()
    return render_template("faculty.html", s=summary(df), rows=view.sort_values("rank").to_dict("records"),
                           top=df.nlargest(3, "pct").to_dict("records"), risk=df[df.risk].sort_values("pct").to_dict("records"),
                           aud=aud, q=q, subjects=subs(), wtxt=wtxt())

@app.route("/update", methods=["POST"])
def update():
    need("faculty"); f = request.form; sid = int(f["id"]); S = subs()
    def val(k):
        v = f.get(k, "").strip(); return max(0, min(100, float(v))) if v else None
    new = {k: val(k) for k in S + ["internal", "final", "attendance"]}
    old = load().set_index("id").loc[sid]
    c = db(); c.execute("UPDATE students SET internal=?,final=?,attendance=? WHERE id=?", (new["internal"], new["final"], new["attendance"], sid))
    for k in S:
        if new[k] is None: c.execute("DELETE FROM marks WHERE sid=? AND subject=?", (sid, k))
        else: c.execute("INSERT OR REPLACE INTO marks VALUES(?,?,?)", (sid, k, new[k]))
    c.commit(); c.close()
    ch = ", ".join(f"{k}: {old[k]:g}->{new[k]:g}" for k in new if new[k] is not None and old[k] != new[k]) or "no change"
    log(f"edited {sid} ({ch})"); flash(f"Saved record {sid}."); return redirect(url_for("faculty"))

@app.route("/upload", methods=["POST"])
def upload():
    need("faculty")
    try:
        d = pd.read_csv(request.files["file"]); d.columns = [x.strip() for x in d.columns]
        low = {x.lower(): x for x in d.columns}
        for k in ("id", "name", "attendance"):
            if k not in low: raise ValueError(f"column '{k}' is missing")
        cols = [x for x in d.columns if x.lower() not in META]
        if not cols: raise ValueError("no subject columns found")
        get = lambda r, k: float(r[low[k]]) if k in low and pd.notna(r[low[k]]) else None
        c = db()
        if request.form.get("replace"):
            for t in ("students", "marks"): c.execute(f"DELETE FROM {t}")
            c.execute("DELETE FROM users WHERE role!='faculty'")
        for _, r in d.iterrows():
            add_student(c, int(r[low["id"]]), str(r[low["name"]]), {k: float(r[k]) for k in cols if pd.notna(r[k])},
                        get(r, "internal"), get(r, "final"), get(r, "attendance") or 0)
        c.commit(); c.close(); log(f"uploaded CSV ({len(d)} rows, subjects: {', '.join(cols)})")
        flash(f"Imported {len(d)} students. Subjects: {', '.join(cols)}.")
    except Exception as e:
        flash(f"Upload failed: {e}. Need columns ID, Name, Attendance, (optional Internal, Final) and one column per subject.")
    return redirect(url_for("faculty"))

@app.route("/template.csv")
def template():
    need("faculty"); S = DEFAULT_SUBJECTS
    t = "ID,Name," + ",".join(S) + ",Internal,Final,Attendance\n101,Student One," + ",".join(["80"] * len(S)) + ",78,82,90\n102,Student Two," + ",".join(["65"] * len(S)) + ",60,70,80\n"
    return Response(t, mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=class_data_template.csv"})

@app.route("/export.csv")
def export():
    need("faculty"); log("exported report")
    return Response(load().to_csv(index=False), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=performance_report.csv"})

# ---- student / parent ----------------------------------------------------------
@app.route("/me")
def me():
    need("student", "parent", "faculty"); df = load()
    sid = int(request.args.get("sid", 0)) if session["role"] == "faculty" else session["sid"]
    row = df[df.id == sid]
    if row.empty: abort(404)
    r = row.iloc[0].to_dict(); cls = df[subs()].mean().round(1).to_dict()
    weak = min(subs(), key=lambda k: r[k] - cls[k])
    tips = []
    if r["attendance"] < 75: tips.append("Attendance is below 75%. Improving it is the quickest way to lift results.")
    if r["pct"] < 50: tips.append("Overall marks are below the pass level. Book a support session with faculty.")
    if r[weak] < cls[weak]: tips.append(f"{weak} is furthest below the class average. Focus revision there first.")
    if not tips: tips.append("Strong standing. Keep the current routine going.")
    return render_template("me.html", r=r, cls=cls, tips=tips, subjects=subs(), n=len(df), parent=session["role"] == "parent")

# ---- charts (Matplotlib) -------------------------------------------------------
def style(ax, fig):
    fig.patch.set_facecolor(THEME["panel"]); ax.set_facecolor(THEME["panel"])
    for s in ax.spines.values(): s.set_color("#33476a")
    ax.tick_params(colors=THEME["ink"]); ax.xaxis.label.set_color(THEME["ink"]); ax.yaxis.label.set_color(THEME["ink"]); ax.title.set_color(THEME["ink"])

@app.route("/chart/<name>.png")
def chart(name):
    need("student", "parent", "faculty"); df = load(); fig, ax = plt.subplots(figsize=(5.2, 3.3), dpi=110); style(ax, fig)
    A, W = THEME["accent"], THEME["warn"]
    if name == "subjects":
        need("faculty"); m = df[subs()].mean(); ax.bar(m.index, m.values, color=[W if v == m.min() else A for v in m.values])
        ax.set_title("Subject-wise class average"); ax.set_ylim(0, 100)
        for i, v in enumerate(m.values): ax.text(i, v + 1.5, f"{v:.1f}", ha="center", color=THEME["ink"])
    elif name == "grades":
        need("faculty"); g = summary(df)["dist"]; ax.bar(list(g), list(g.values()), color=A); ax.set_title("Grade distribution"); ax.set_ylabel("Students")
    elif name == "attendance":
        need("faculty"); ax.scatter(df.attendance, df.pct, c=np.where(df.risk, W, A), s=22)
        z = np.polyfit(df.attendance, df.pct, 1); xs = np.linspace(df.attendance.min(), df.attendance.max(), 10)
        ax.plot(xs, np.polyval(z, xs), color=THEME["ink"], lw=1, ls="--")
        ax.set_title(f"Attendance vs marks (r = {summary(df)['corr']})"); ax.set_xlabel("Attendance %"); ax.set_ylabel("Overall %")
    elif name == "hist":
        need("faculty"); ax.hist(df.pct, bins=10, color=A, edgecolor=THEME["panel"]); ax.axvline(df.pct.mean(), color=W, ls="--")
        ax.set_title("Score distribution (dashed = class mean)"); ax.set_xlabel("Overall %")
    elif name == "me":
        sid = int(request.args.get("sid", 0)) if session["role"] == "faculty" else session["sid"]
        r = df[df.id == sid].iloc[0]; x = np.arange(len(subs())); ax.bar(x - .2, [r[k] for k in subs()], .4, color=A, label="You")
        ax.bar(x + .2, df[subs()].mean().values, .4, color="#6b7fa3", label="Class average")
        ax.set_xticks(x, subs()); ax.set_ylim(0, 100); ax.set_title("Marks vs class average")
        ax.legend(facecolor=THEME["panel"], labelcolor=THEME["ink"], edgecolor="#33476a")
    else: abort(404)
    fig.tight_layout(); buf = io.BytesIO(); fig.savefig(buf, format="png"); plt.close(fig); buf.seek(0)
    return send_file(buf, mimetype="image/png")

# ---- templates -----------------------------------------------------------------
BASE = """<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{{ app }}</title><style>
:root{--bg:{{t.bg}};--panel:{{t.panel}};--ink:{{t.ink}};--accent:{{t.accent}};--warn:{{t.warn}};--line:#2b3d5e}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 "Segoe UI",system-ui,sans-serif}
header{display:flex;justify-content:space-between;align-items:center;padding:14px 28px;border-bottom:1px solid var(--line)}
header b{font-size:18px;letter-spacing:.3px}header b i{color:var(--accent);font-style:normal}header span{opacity:.75;margin-right:14px}
a{color:var(--accent)}main{max-width:1180px;margin:0 auto;padding:24px}h2{margin:28px 0 12px;font-size:17px}
.grid{display:grid;gap:14px}.k{grid-template-columns:repeat(auto-fit,minmax(150px,1fr))}.c{grid-template-columns:repeat(auto-fit,minmax(360px,1fr))}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px}.card img{width:100%;border-radius:6px}
.big{font-size:30px;font-weight:700}.lab{opacity:.7;font-size:13px}.big.w{color:var(--warn)}
table{width:100%;border-collapse:collapse}th,td{padding:8px 10px;text-align:left;border-bottom:1px solid var(--line)}th{font-weight:600;opacity:.75}
.pill{padding:2px 9px;border-radius:99px;background:#22365a}.pill.bad{background:var(--warn);color:#1b0d08}.pill.ok{background:var(--accent);color:#04201a}
input,button{font:inherit;padding:7px 10px;border-radius:7px;border:1px solid var(--line);background:#0b1322;color:var(--ink)}
button,.btn{background:var(--accent);color:#04201a;border:0;font-weight:600;cursor:pointer;text-decoration:none;padding:8px 14px;border-radius:7px;display:inline-block}
.flash{background:#22365a;border-left:4px solid var(--accent);padding:10px 14px;margin-bottom:14px;border-radius:6px}
form.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}td input{width:62px}.tools{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
@media print{header,.noprint{display:none}body{background:#fff;color:#000}}
</style></head><body>
<header><b>{{ app }}</b><div>{% if session.user %}<span>{{ session.user }} ({{ session.role }})</span><a href="{{ url_for('logout') }}">Log out</a>{% endif %}</div></header>
<main>{% with m=get_flashed_messages() %}{% for x in m %}<div class=flash>{{ x }}</div>{% endfor %}{% endwith %}{% block body %}{% endblock %}</main></body></html>"""

LOGIN = """{% extends "base.html" %}{% block body %}<div class=card style="max-width:380px;margin:60px auto">
<h2 style="margin-top:0">Sign in</h2><p class=lab>Parents, students and faculty each see their own view.</p>
<form method=post class=grid><input name=u placeholder="Username" required autofocus><input name=p type=password placeholder="Password" required><button>Sign in</button></form>
<p class=lab style="margin-top:14px">Demo: faculty / faculty123 &middot; s101 / student123 &middot; p101 / parent123</p></div>{% endblock %}"""

FACULTY = """{% extends "base.html" %}{% block body %}
<div class="grid k">
<div class=card><div class=big>{{s.n}}</div><div class=lab>Total students</div></div>
<div class=card><div class=big>{{s.avg}}%</div><div class=lab>Class average</div></div>
<div class=card><div class=big>{{s.hi}}%</div><div class=lab>Highest score</div></div>
<div class=card><div class=big>{{s.lo}}%</div><div class=lab>Lowest score</div></div>
<div class=card><div class="big w">{{s.below}}</div><div class=lab>Below pass level (50%)</div></div>
<div class=card><div class="big w">{{s.risk}}</div><div class=lab>Need academic support</div></div>
<div class=card><div class=big>{{s.int_avg}}%</div><div class=lab>Avg internal marks</div></div><div class=card><div class=big>{{s.fin_avg}}%</div><div class=lab>Avg final exam</div></div></div>
<h2>Insights</h2><div class=card>Weakest subject: <b>{{s.weakest}}</b> ({{s.sub_avg[s.weakest]}} average). Attendance and marks correlation: <b>{{s.corr}}</b>
({{ 'strong positive link' if s.corr>0.6 else 'moderate positive link' if s.corr>0.3 else 'weak link' }}).</div>
<p class=lab>Overall % = {{wtxt}}</p><h2>Analysis</h2><div class="grid c"><div class=card><img src="/chart/subjects.png"></div><div class=card><img src="/chart/grades.png"></div>
<div class=card><img src="/chart/attendance.png"></div><div class=card><img src="/chart/hist.png"></div></div>
<h2>Top performers and students needing support</h2><div class="grid c">
<div class=card><table><tr><th>Top 3<th>Overall<th>Grade</tr>{% for r in top %}<tr><td>{{r.name}}<td>{{r.pct}}%<td><span class="pill ok">{{r.grade}}</span></tr>{% endfor %}</table></div>
<div class=card><table><tr><th>Needs support<th>Overall<th>Attendance</tr>{% for r in risk[:6] %}<tr><td>{{r.name}}<td>{{r.pct}}%<td>{{r.attendance|n}}%</tr>{% endfor %}</table></div></div>
<h2>Manage records</h2><div class="tools noprint"><form class=row><input name=q value="{{q}}" placeholder="Search name or ID"><button>Search</button></form>
<form class=row method=post action="/upload" enctype=multipart/form-data><input type=file name=file accept=.csv required><label class=lab><input type=checkbox name=replace> Replace existing data</label><button>Import CSV</button></form><a class=btn href="/template.csv">CSV template</a>
<a class=btn href="/export.csv">Export report</a></div>
<div class=card style="margin-top:12px;overflow-x:auto"><table><tr><th>Rank<th>ID<th>Name{% for s in subjects %}<th>{{s}}{% endfor %}<th>Internal<th>Final<th>Attend.<th>Overall<th>Grade<th></tr>
{% for r in rows %}<tr><form method=post action="/update"><input type=hidden name=id value="{{r.id}}"><td>{{r['rank']}}<td><a href="/me?sid={{r.id}}">{{r.id}}</a><td>{{r.name}}
{% for s in subjects %}<td><input name="{{s}}" value="{{r[s]|n}}" type=number min=0 max=100>{% endfor %}
<td><input name=internal value="{{r.internal|n}}" type=number min=0 max=100><td><input name=final value="{{r.final|n}}" type=number min=0 max=100>
<td><input name=attendance value="{{r.attendance|n}}" type=number min=0 max=100><td>{{r.pct}}%<td><span class="pill {{'bad' if r.risk else ''}}">{{r.grade}}</span><td><button>Save</button></form></tr>{% endfor %}</table></div>
<h2>Change log</h2><div class=card><table><tr><th>When<th>Who<th>Action</tr>{% for a in aud %}<tr><td>{{a.ts}}<td>{{a.user}}<td>{{a.action}}</tr>{% endfor %}</table></div>{% endblock %}"""

ME = """{% extends "base.html" %}{% block body %}
<h2 style="margin-top:0">{{ "Your child's progress" if parent else "Your progress" }}: {{r.name}} (ID {{r.id}})</h2>
<div class="grid k"><div class=card><div class=big>{{r.pct}}%</div><div class=lab>Overall</div></div>
<div class=card><div class=big>{{r.grade}}</div><div class=lab>Grade</div></div>
<div class=card><div class=big>{{r['rank']}}<small>/{{n}}</small></div><div class=lab>Class rank</div></div>
<div class=card><div class="big {{'w' if r.attendance<75}}">{{r.attendance|n}}%</div><div class=lab>Attendance</div></div></div>
<div class="grid c" style="margin-top:14px"><div class=card><img src="/chart/me.png?sid={{r.id}}"></div>
<div class=card><table><tr><th>Subject<th>Marks<th>Class avg</tr>{% for s in subjects %}<tr><td>{{s}}<td>{{r[s]|n}}<td>{{cls[s]}}</tr>{% endfor %}
<tr><td>Internal exam<td>{{r.internal|n}}<td></tr><tr><td>Final exam<td>{{r.final|n}}<td></tr></table></div></div>
<h2>What to do next</h2><div class=card>{% for t in tips %}<p style="margin:4px 0">&bull; {{t}}</p>{% endfor %}</div>
<p class=noprint><a class=btn href="javascript:print()">Print report</a></p>{% endblock %}"""

app.jinja_loader = DictLoader({"base.html": BASE, "login.html": LOGIN, "faculty.html": FACULTY, "me.html": ME})
app.jinja_env.filters["n"] = lambda v: "" if v is None or v != v else int(round(v))
app.jinja_env.globals.update(t=THEME, app=APP_NAME)

if __name__ == "__main__":
    init_db(); app.run(host="0.0.0.0", port=5000, debug=False)
