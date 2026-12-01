#!/bin/bash
# Çift tıklayarak uygulamayı başlatır (ilk seferde kurulum yapar).
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
fi
.venv/bin/streamlit run app.py --server.headless false
