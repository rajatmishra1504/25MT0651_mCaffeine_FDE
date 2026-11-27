"""Entry point for gunicorn (production) and `python wsgi.py` (local)."""
from app import create_app

app = create_app()

if __name__ == "__main__":
    # Local development server. In production gunicorn imports `app` from here.
    app.run(host="127.0.0.1", port=5000, debug=False)
