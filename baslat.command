#!/bin/bash
# Çift tıklayarak uygulamayı başlatır (ilk seferde kurulum yapar).
cd "$(dirname "$0")"
if [ ! -x .venv/bin/streamlit ]; then
  echo "İlk kurulum yapılıyor, 1-3 dakika sürebilir..."
  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt || { echo "Kurulum başarısız."; read; exit 1; }
fi
echo "Uygulama açılıyor: http://localhost:8501  (kapatmak için bu pencereyi kapat)"
(sleep 4; open http://localhost:8501) &
.venv/bin/streamlit run app.py --server.headless true --browser.gatherUsageStats false
