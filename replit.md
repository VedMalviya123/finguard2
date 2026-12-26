# FinGuard AI
Run with `python app.py` or configure Replit to run `python app.py`.
This is an educational personal-finance prototype, not a regulated investment adviser.
Before public deployment:
- Set a long random SESSION_SECRET in Secrets.
- Use HTTPS and a production WSGI server (Gunicorn).
- Add CSRF protection, rate limiting, backups and privacy/legal review.
- Do not collect bank credentials, PAN, Aadhaar, OTPs or UPI PINs.
