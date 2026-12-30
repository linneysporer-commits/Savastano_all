# 🤖 بوت غلاب الشامل — نسخة ملف واحد

بوت تلغرام يجمع الأخبار والقرآن والأذكار والذكاء الاصطناعي والملفات والتحميل.
كل كود البوت موجود في `bot.py`، بلا مجلدات، لتسهيل الرفع اليدوي إلى GitHub.

## الملفات
- `bot.py` — البوت كاملاً
- `config.json` — مصادر الأخبار
- `.env.example` — مثال الإعدادات
- `requirements.txt` — yt-dlp للتحميل
- `Dockerfile` و`docker-compose.yml` — التشغيل بـ Docker
- `LICENSE` — رخصة MIT

## التشغيل
1. أنشئ البوت من `@BotFather` واحتفظ بالتوكن سراً.
2. انسخ `.env.example` إلى `.env` وضع `TELEGRAM_BOT_TOKEN`.
3. لتفعيل الذكاء الاصطناعي ضع `AI_API_KEY` أيضاً.
4. شغّل:

```bash
pip install -r requirements.txt
python3 bot.py
```

أو بـ Docker:

```bash
docker compose up -d --build
```

## أهم الأوامر
`/news`، `/subscribe`، `/surah 36`، `/ayah 2:255`، `/tafsir 2:255`، `/audio 36`،
`/qsearch الرحمة`، `/adhkar morning`، `/adhkar evening`، `/dhikr`،
`/ai سؤالك`، `/summary النص`، `/translate النص`، `/zip`، `/download رابط`، `/mp3 رابط`.

استعمل التحميل فقط للمحتوى الذي تملك حق تحميله. لا ترفع `.env` إلى GitHub أبداً.
