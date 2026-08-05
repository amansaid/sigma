# SIGMA — KPw Bank Indonesia Provinsi Bali

Jalankan lokal:
```
cd backend
pip install -r requirements.txt
python -m uvicorn main:app --reload --port 8000
```

Buka dashboard: http://127.0.0.1:8000/app/  
API docs:       http://127.0.0.1:8000/docs

Login:
  Password: kpwbalipcpm40
  (disimpan di session browser; klik Keluar untuk logout)

AI Insight / Risk / Asesmen Tracking:
  - Tanpa API key: tetap jalan (mode lokal)
  - LLM murah (disarankan): DeepSeek
      $env:DEEPSEEK_API_KEY="sk-..."
      $env:SIGMA_LLM_PROVIDER="deepseek"
  - Alternatif: Anthropic
      $env:ANTHROPIC_API_KEY="sk-ant-..."
      $env:SIGMA_LLM_PROVIDER="anthropic"

---

## Persistensi data

| Data | Perilaku |
|------|----------|
| Excel | Tersimpan di server sampai **upload Excel baru** (lalu diganti) |
| Identifikasi / profil risiko | **Selalu tersimpan**, tidak ikut terhapus saat Excel diganti |

Folder data: `SIGMA_DATA_DIR` (default lokal `data_store/`, di Railway `/data`).

---

## Deploy Railway Free (langkah demi langkah)

### 1. Siapkan akun & repo
1. Buat akun di https://railway.app (bisa login GitHub)
2. Push project SIGMA ke GitHub (repo privat OK)
3. Di Railway: **New Project** → **Deploy from GitHub repo** → pilih repo SIGMA

### 2. Volume (penting agar data tidak hilang)
Tanpa volume, data hilang tiap redeploy.

1. Buka service yang sudah dibuat
2. Tab **Settings** → **Volumes** → **Add Volume**
3. Mount path: `/data`
4. Size: **0.5 GB** (batas Free) sudah cukup untuk Excel + JSON risiko

### 3. Variables (opsional)
Di **Variables**, bisa tambah:
```
SIGMA_DATA_DIR=/data
DEEPSEEK_API_KEY=sk-...
SIGMA_LLM_PROVIDER=deepseek
```
(`PORT` diisi otomatis oleh Railway.)

### 4. Generate domain
Settings → **Networking** → **Generate Domain**  
Buka URL itu → `/app/` (atau root `/` akan redirect).

### 5. Cek
- `https://YOUR-APP.up.railway.app/api/health` → `"status":"ok"`
- Login → upload Excel sekali → refresh halaman → data masih ada
- Isi profil risiko → refresh / ganti Excel → risiko tetap ada

### Catatan Free tier
- RAM terbatas (~0.5 GB). Forecast berat bisa lambat / OOM → naik Hobby ($5) jika perlu.
- Volume Free max 0.5 GB.
- Setelah trial, pastikan plan Free masih aktif / usage limit tidak habis.
