# @uzdevcommunity NSFW Moderatsiya Userbot

Yagona `main.py` — userbot (kurigram) + NudeNet (NSFW) + SQLite + admin buyruqlar + log-kanal.

> ⚠️ **`main.py` da maxfiy session bor** — uni **public joyga (GitHub) qo'ymang**.
> Public repo bo'lsa, `main.py` ni `.gitignore` ga qo'shing yoki session'ni env'ga ko'chiring.

## 🛡️ Xavfsizlik: DRY_RUN default YOQILGAN
Tizim avval **faqat log** qiladi (ban yo'q). Aniqlikni log-kanalda kuzating, ishonch hosil qilgach:
`/dryrun off` — jonli ban yoqiladi.

## Mahalliy ishga tushirish
```bash
uv sync --frozen                          # + ffmpeg (apt install ffmpeg)
source .venv/bin/activate
python main.py --check                    # ulanishni sinash (chiqib ketadi)
python main.py                            # jonli ishga tushirish (dry-run)
```

## Admin buyruqlari (guruhda, admin yozadi)
```
/modhelp            — yordam
/threshold 0.5      — NSFW chegarasi (0-1)
/frames 15          — video kadr soni
/video on|off       — video tekshiruvi
/dryrun on|off      — sinov / jonli rejim
/unban <id>         — chetlatishni bekor qilish
/whitelist <id>     — foydalanuvchini himoyaga qo'shish
/modstats           — moderatsiya statistikasi
```

## 📈 Analitika (`/stats`)
Har bir xabar **faqat metadata** sifatida yoziladi (kim/qachon/guruh/tur/uzunlik —
**matn mazmuni saqlanmaydi**). Faqat oldinga ishlaydi (eski tarix tiklanmaydi).

`/stats` (hammaga ochiq) — guruh bo'yicha hisobot + matplotlib grafik:
- 📨 Xabarlar: bugun / 7 kun / 30 kun / jami
- 👥 Faol a'zolar: DAU / WAU / MAU
- 📈 A'zo o'sishi: kelish/ketish (7 va 30 kun)
- 🏆 Top-10 faol a'zo (ommaviy leaderboard)
- 🗂 Media taqsimoti
- Grafik: kunlik xabarlar (30 kun) + soatlik faollik (7 kun)

Xom event'lar **90 kun** saqlanadi, kunlik agregat (`daily`) **doimiy** qoladi.

## Bepul serverga deploy
Uchta usul (har biri ffmpeg'ni o'rnatadi):

**A) Railway** — repo'ni ulang; `nixpacks.toml` ffmpeg'ni qo'shadi; avtomatik `python main.py`.

**B) Docker (Railway/Render/Fly/VPS)** — `Dockerfile` tayyor:
```bash
docker build -t modbot . && docker run -d --restart unless-stopped -v $PWD/data:/app modbot
```

**C) Render** — "Background Worker", Docker runtime, `Dockerfile` ishlatiladi.

### Eslatmalar
- **RAM:** NudeNet + onnxruntime ~400-600MB kerak. Free tier 512MB **chegarada** — 1GB tavsiya (yoki Oracle Cloud free ARM).
- **Doimiy disk:** `moderation.db` (ban/whitelist/sozlama/statistika) saqlanishi uchun volume biriktiring; aks holda restart'da reset bo'ladi.
- **Userbot:** session-string ishlatiladi (fayl tizimisiz), shuning uchun ephemeral PaaS'da ham ishlaydi.

## Sozlash
`main.py` boshidagi `DEFAULTS` — boshlang'ich qiymatlar (SQLite'ga yoziladi, keyin buyruq bilan o'zgartiriladi).
`TARGET` (guruh) va `LOG_CHANNEL` — config'da.
