import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    # Streamlit Cloud injects environment variables. This also permits basic
    # local startup in the pre-existing environment before dependencies install.
    if (ROOT / ".env").exists():
        for line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() and not key.lstrip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip('"'))


def setting(name, default=""):
    if os.getenv(name):
        return os.environ[name]
    try:
        import streamlit as st
        return st.secrets.get(name, default)
    except (FileNotFoundError, ImportError):
        return default

