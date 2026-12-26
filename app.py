import os, sqlite3, math
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from werkzeug.security import generate_password_hash, check_password_hash

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, "finguard.db")
app = Flask(__name__)
app.secret_key = os.environ.get("SESSION_SECRET", "change-this-secret-before-deploying")

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          email TEXT UNIQUE NOT NULL,
          password_hash TEXT NOT NULL,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS profile (
          user_id INTEGER PRIMARY KEY,
          monthly_income REAL DEFAULT 0,
          monthly_expenses REAL DEFAULT 0,
          FOREIGN KEY(user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS loans (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          user_id INTEGER NOT NULL,
          name TEXT NOT NULL,
          principal REAL DEFAULT 0,
          annual_rate REAL DEFAULT 0,
          tenure_months INTEGER DEFAULT 0,
          emi REAL DEFAULT 0,
          outstanding REAL DEFAULT 0,
          due_day INTEGER DEFAULT 5,
          FOREIGN KEY(user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS transactions (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          user_id INTEGER NOT NULL,
          kind TEXT NOT NULL,
          category TEXT NOT NULL,
          amount REAL NOT NULL,
          note TEXT DEFAULT '',
          created_at TEXT DEFAULT CURRENT_TIMESTAMP,
          FOREIGN KEY(user_id) REFERENCES users(id)
        );
        """)

def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper

def money(v):
    return "₹{:,.2f}".format(float(v or 0))

@app.route("/")
def home():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))
    return render_template("landing.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not email or "@" not in email or len(password) < 8:
            flash("Enter a valid email and password of at least 8 characters.", "error")
            return render_template("auth.html", mode="register")
        try:
            with db() as con:
                cur = con.execute("INSERT INTO users(email,password_hash) VALUES(?,?)",
                                  (email, generate_password_hash(password)))
                con.execute("INSERT INTO profile(user_id) VALUES(?)", (cur.lastrowid,))
            flash("Account created. Please sign in.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("An account with that email already exists.", "error")
    return render_template("auth.html", mode="register")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        with db() as con:
            user = con.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["email"] = user["email"]
            return redirect(url_for("dashboard"))
        flash("Email or password is incorrect.", "error")
    return render_template("auth.html", mode="login")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))

@app.route("/dashboard")
@login_required
def dashboard():
    uid = session["user_id"]
    with db() as con:
        profile = con.execute("SELECT * FROM profile WHERE user_id=?", (uid,)).fetchone()
        loans = con.execute("SELECT * FROM loans WHERE user_id=? ORDER BY id DESC", (uid,)).fetchall()
        txns = con.execute("SELECT * FROM transactions WHERE user_id=? ORDER BY created_at DESC LIMIT 8", (uid,)).fetchall()
        totals = con.execute("""SELECT
          COALESCE(SUM(CASE WHEN kind='income' THEN amount ELSE 0 END),0) income,
          COALESCE(SUM(CASE WHEN kind='expense' THEN amount ELSE 0 END),0) expenses
          FROM transactions WHERE user_id=?""", (uid,)).fetchone()
    emi_total = sum(float(x["emi"]) for x in loans)
    income = float(profile["monthly_income"] or 0)
    expenses = float(profile["monthly_expenses"] or 0)
    ratio = (emi_total / income * 100) if income else 0
    remaining = income - expenses - emi_total
    return render_template("dashboard.html", profile=profile, loans=loans, txns=txns,
        income=income, expenses=expenses, emi_total=emi_total, ratio=ratio,
        remaining=remaining, totals=totals, money=money)

@app.route("/profile", methods=["POST"])
@login_required
def save_profile():
    income = max(0, float(request.form.get("income", 0) or 0))
    expenses = max(0, float(request.form.get("expenses", 0) or 0))
    with db() as con:
        con.execute("UPDATE profile SET monthly_income=?, monthly_expenses=? WHERE user_id=?",
                    (income, expenses, session["user_id"]))
    flash("Monthly profile updated.", "success")
    return redirect(url_for("dashboard"))

def calculate_emi(principal, annual_rate, months):
    if months <= 0 or principal < 0 or annual_rate < 0:
        raise ValueError("Invalid loan values.")
    r = annual_rate / 1200
    if r == 0:
        return principal / months
    return principal * r * (1+r)**months / ((1+r)**months - 1)

@app.route("/loans/add", methods=["POST"])
@login_required
def add_loan():
    try:
        name = request.form.get("name", "").strip()
        principal = float(request.form.get("principal", 0))
        rate = float(request.form.get("rate", 0))
        months = int(request.form.get("months", 0))
        due_day = int(request.form.get("due_day", 5))
        if not name or principal <= 0 or months <= 0 or rate < 0 or not 1 <= due_day <= 28:
            raise ValueError()
        emi = calculate_emi(principal, rate, months)
        with db() as con:
            con.execute("""INSERT INTO loans(user_id,name,principal,annual_rate,tenure_months,emi,outstanding,due_day)
                           VALUES(?,?,?,?,?,?,?,?)""",
                        (session["user_id"], name, principal, rate, months, emi, principal, due_day))
        flash("Loan added and estimated EMI calculated.", "success")
    except (ValueError, TypeError):
        flash("Please enter valid loan details.", "error")
    return redirect(url_for("dashboard"))

@app.route("/loans/delete/<int:loan_id>", methods=["POST"])
@login_required
def delete_loan(loan_id):
    with db() as con:
        con.execute("DELETE FROM loans WHERE id=? AND user_id=?", (loan_id, session["user_id"]))
    flash("Loan removed.", "success")
    return redirect(url_for("dashboard"))

@app.route("/transactions/add", methods=["POST"])
@login_required
def add_transaction():
    kind = request.form.get("kind")
    category = request.form.get("category", "").strip()
    note = request.form.get("note", "").strip()
    try:
        amount = float(request.form.get("amount", 0))
        if kind not in ("income", "expense") or not category or amount <= 0:
            raise ValueError()
        with db() as con:
            con.execute("INSERT INTO transactions(user_id,kind,category,amount,note) VALUES(?,?,?,?,?)",
                        (session["user_id"], kind, category, amount, note))
        flash("Transaction saved.", "success")
    except (ValueError, TypeError):
        flash("Enter a valid transaction.", "error")
    return redirect(url_for("dashboard"))

@app.route("/transactions/delete/<int:txn_id>", methods=["POST"])
@login_required
def delete_transaction(txn_id):
    with db() as con:
        con.execute("DELETE FROM transactions WHERE id=? AND user_id=?", (txn_id, session["user_id"]))
    return redirect(url_for("dashboard"))

@app.route("/api/emi", methods=["POST"])
def api_emi():
    data = request.get_json(force=True)
    try:
        p, rate, months = float(data["principal"]), float(data["rate"]), int(data["months"])
        emi = calculate_emi(p, rate, months)
        return jsonify({"emi": round(emi, 2), "total": round(emi*months, 2),
                        "interest": round(emi*months-p, 2)})
    except Exception:
        return jsonify({"error": "Enter valid positive loan amount and tenure, and a non-negative rate."}), 400

@app.route("/api/assistant", methods=["POST"])
@login_required
def assistant():
    q = request.get_json(force=True).get("message", "").strip().lower()
    if not q:
        return jsonify({"answer": "Type a question to get started."})
    if any(w in q for w in ["guaranteed return", "double money", "fixed profit", "scam", "otp", "upi pin"]):
        answer = ("Warning: guaranteed high returns, pressure to act quickly, requests for OTP/UPI PIN, "
                  "or payments to personal accounts are serious red flags. Do not transfer money or share credentials. "
                  "Verify the firm through official regulator and institution websites.")
    elif any(w in q for w in ["loan", "emi", "interest", "borrow"]):
        answer = ("Compare the APR, reducing-balance rate, processing fees, insurance, late charges, prepayment rules, "
                  "total repayment and the lender's Key Facts Statement. Test the EMI against take-home income after "
                  "essential costs, existing debts and a savings buffer. Loan eligibility is not the same as affordability.")
    elif any(w in q for w in ["stock", "share", "crypto", "bitcoin", "invest"]):
        answer = ("I can explain investment concepts and risks, but this prototype does not fetch live prices or make buy/sell calls. "
                  "Check the asset's fundamentals, volatility, fees, liquidity, concentration risk and your time horizon. "
                  "Never invest money needed for essentials or based on guaranteed-return claims.")
    elif any(w in q for w in ["budget", "expense", "save", "income"]):
        answer = ("Build a monthly plan from take-home income, essential expenses, variable spending, debt payments, "
                  "irregular annual costs and savings goals. Keep an emergency buffer. The amount left after bills is not "
                  "automatically safe to spend.")
    else:
        answer = ("I can help with budgeting, loan and EMI concepts, debt planning, and general investment-risk education. "
                  "This first version uses a limited guidance engine, not a connected generative AI or live financial feed. "
                  "Avoid sharing PAN, Aadhaar, bank details, passwords, OTPs or UPI PINs.")
    return jsonify({"answer": answer})

init_db()
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
