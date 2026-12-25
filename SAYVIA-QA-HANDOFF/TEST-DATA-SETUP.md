# SAYVIA Test Data Setup

Run the self-contained synthetic fixture seeder against your disposable PostgreSQL 17 database (`voicecare_test`) AFTER `alembic upgrade head`:

```powershell
cd backend
$env:DATABASE_URL="postgresql+psycopg://sayvia_qa:SayViaQaPass123!@127.0.0.1:55441/voicecare_test"
.\.venv\Scripts\python.exe ..\SAYVIA-QA-HANDOFF\seed_qa_handoff.py
```

This creates **two isolated synthetic hospitals** (`Hosp A` and `Hosp B`), departments, doctors, appointment slots, verified synthetic patients, inventory stock, and role-specific synthetic staff accounts (`admin@qa.example.com`, `doctor@qa.example.com`, `pharm@qa.example.com`, `lab@qa.example.com`, `billing@qa.example.com`, `inv@qa.example.com`) with temporary local password `QaTempPass123!`.
