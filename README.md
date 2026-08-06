# SIGMA — KPw Bank Indonesia Provinsi Bali

## Jalankan lokal
```
cd backend
pip install -r requirements.txt
python -m uvicorn main:app --reload --port 8000
```

Buka dashboard: http://127.0.0.1:8000/app/  
API docs:       http://127.0.0.1:8000/docs

Login password: `kpwbalipcpm40`

AI (opsional):
```
$env:DEEPSEEK_API_KEY="sk-..."
$env:SIGMA_LLM_PROVIDER="deepseek"
```

## Persistensi data

| Data | Perilaku |
|------|----------|
| Excel | Tersimpan sampai **upload Excel baru** |
| Identifikasi / profil risiko | **Selalu tersimpan** (tidak ikut hilang saat Excel diganti) |

---

## Deploy Oracle Cloud Always Free (disarankan jika ingin gratis)

### A. Buat akun & VM
1. Daftar: https://cloud.oracle.com/free  
   - Pakai kartu kredit untuk verifikasi (biasanya **tidak ditagih** jika tetap di Always Free)
2. Setelah masuk console: **Create a VM instance**
3. Shape yang disarankan (Always Free):
   - **VM.Standard.A1.Flex** (Ampere ARM) — 2 OCPU + 12 GB RAM (aman untuk pandas/forecast)  
   - Atau AMD: `VM.Standard.E2.1.Micro` (1 GB RAM — pas-pasan)
4. Image: **Canonical Ubuntu 22.04** (pilih ARM jika pakai A1)
5. Networking: centang **Assign a public IPv4 address**
6. Upload / generate **SSH key** (simpan private key `.pem` / `.key`)
7. Create instance → catat **Public IP**

### B. Buka port firewall
1. Di instance → **Subnet** → **Security List** → **Ingress Rules** → Add:
   - Source: `0.0.0.0/0`
   - Destination port: `8000` (atau `80` jika nanti pakai nginx)
2. Di dalam VM nanti juga buka ufw (lihat perintah di bawah)

### C. SSH & install Docker
Dari PC (PowerShell), ganti path key & IP:
```powershell
ssh -i "C:\path\to\ssh-key.key" ubuntu@PUBLIC_IP
```

Di dalam VM (Ubuntu):
```bash
sudo apt update
sudo apt install -y docker.io docker-compose-v2 git
sudo usermod -aG docker ubuntu
# logout/login SSH sekali agar group docker aktif
exit
```
SSH masuk lagi, lalu:
```bash
sudo ufw allow OpenSSH
sudo ufw allow 8000/tcp
sudo ufw --force enable
```

### D. Clone & jalankan SIGMA
```bash
git clone https://github.com/USERNAME/REPO-SIGMA.git
cd REPO-SIGMA
docker compose up -d --build
```

Cek:
```bash
curl http://127.0.0.1:8000/api/health
```

Buka di browser: `http://PUBLIC_IP:8000/app/`

Data Excel + risiko tersimpan di Docker volume `sigma_data` (survive restart container).

### E. Update aplikasi nanti
```bash
cd REPO-SIGMA
git pull
docker compose up -d --build
```

### F. (Opsional) API key LLM
Edit `docker-compose.yml` bagian `environment`, lalu:
```bash
docker compose up -d
```

---

## Catatan Always Free
- Kapasitas Ampere di region tertentu bisa **habis** (“Out of capacity”) → coba region lain (mis. Singapore / Japan) atau coba lagi nanti
- Jangan upgrade ke shape berbayar kalau ingin tetap gratis
- Simpan SSH key dengan aman
- Password login dashboard SIGMA masih di frontend; untuk produksi sebaiknya diganti / dikunci jaringan

---

## Railway (berbayar setelah trial)
Trial habis → perlu **Hobby ~$5/bulan**. Lihat riwayat setup volume `/data` jika kembali ke Railway.
