# SAYVIA Local Startup Commands (Disposable QA)

1. **Start Disposable PostgreSQL 17 & Migrate**:
   ```powershell
   initdb -D $env:TEMP\sayvia_qa_pg -U sayvia_qa --pwfile=pw.txt -A scram-sha-256 -E UTF8
   postgres -D $env:TEMP\sayvia_qa_pg -p 55441 -h 127.0.0.1
   createdb -h 127.0.0.1 -p 55441 -U sayvia_qa voicecare_test
   cd backend ; .\.venv\Scripts\python.exe -m alembic upgrade head
   ```
2. **Seed Synthetic Data**:
   ```powershell
   .\.venv\Scripts\python.exe ..\SAYVIA-QA-HANDOFF\seed_qa_handoff.py
   ```
3. **Start Backend + Worker**:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8011
   .\.venv\Scripts\python.exe -m app.worker
   ```
4. **Start Frontend**:
   ```powershell
   cd frontend
   $env:API_BASE_URL="http://127.0.0.1:8011"
   $env:NEXT_PUBLIC_WS_BASE_URL="ws://127.0.0.1:8011"
   npm run build ; npm run start -- -p 3011 -H 127.0.0.1
   ```
