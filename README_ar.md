# سيرفر تنزيل فيديو

صفحة واحدة على السيرفر: تلصق لينك، السيرفر ينزّل الفيديو بـ yt-dlp ويلحم مقاطع HLS بـ ffmpeg، وبعدها بتنزّل الملف على الآيفون من نفس الصفحة.

## الملفات

| الملف | وظيفته |
|---|---|
| `app.py` | السيرفر نفسه + الصفحة |
| `requirements.txt` | المكتبات (flask, gunicorn, yt-dlp, imageio-ffmpeg) |
| `Dockerfile` | اللي Railway بيبني عليه (فيه ffmpeg جاهز) |
| `railway.json` | إعدادات النشر |
| `main.py` | مدخل بديل لو ركّبته على Wispbyte |
| `README_ar.md` | الملف ده |

## إعداداته

| المتغير | الافتراضي | معناه |
|---|---|---|
| `MAX_MB` | 400 | أقصى حجم للفيديو. أكبر من كده بيوقف ويقول رسالة |
| `JOB_TTL_MIN` | 30 | الملف بيتشال بعد كام دقيقة لو محدش نزّله |
| `DOWNLOAD_DIR` | /tmp/vg | مكان الملفات المؤقتة |

الملف بيتشال كمان بعد ما تنزّله بـ 10 دقايق (عشان تقدر تجرب تاني لو التنزيل قطع).

## على Railway من الموبايل

محتاج حساب GitHub (ببلاش) وحساب Railway (تسجيل بحساب GitHub، من غير كارت).

1. افتح github.com من سفاري واعمل حساب أو ادخل.
2. من علامة **+** فوق → **New repository**. الاسم `video-downloader`، اختار **Public**، وبعدين **Create repository**.
3. في صفحة الريبو الفاضية دوس على **uploading an existing file**.
4. دوس **choose your files** واختار من تطبيق Files: `app.py`, `requirements.txt`, `Dockerfile`, `railway.json`, `README_ar.md`, `main.py`. لو مش عارف تختار أكتر من ملف، ارفعهم واحد ورا التاني من **Add file → Upload files**.
   - مهم: الملفات تتحط في **أول الريبو** مش جوه فولدر.
5. تحت دوس **Commit changes**.
6. افتح railway.com → **Login with GitHub** → اسمح له.
7. **New Project** → **Deploy from GitHub repo** → اختار `video-downloader` → لو طلب صلاحية على الريبو، وافق.
8. استنى البناء يخلص (٢-٤ دقايق). لو فشل، اتأكد إن `Dockerfile` في أول الريبو.
9. افتح الخدمة → **Settings** → **Networking** → **Generate Domain**. هيديك لينك زي `https://xxxx.up.railway.app`.
10. افتح اللينك في سفاري. أول فتحة بعد النوم بتاخد ٢٠-٣٠ ثانية، بعدها بيبقى سريع.

## على Wispbyte (بديل من غير GitHub)

الخطة المجانية عند Wispbyte فيها 512 ميجا رام و1 جيجا مساحة، وده كفاية لحد 300 ميجا للفيديو.

1. Files → Upload Files → ارفع `app.py`, `main.py`, `requirements.txt`. (لو البانل بيعمل Unarchive للـ zip، ارفع الـ zip وفكّه.)
2. Console → **Server info** → **Address**: الرقم اللي بعد النقطتين هو البورت.
3. افتح `main.py` من Files → عدّل `PORT = 1234` وحط الرقم بتاعك → Save.
4. Startup → في **Additional Python packages** حط: `flask gunicorn yt-dlp imageio-ffmpeg` (أو سيب `requirements.txt` وهو بيقراه).
5. كليك يمين على `main.py` في Files → **Use on startup**.
6. Console → **Start** → دوس على **Address** يفتح الصفحة.

`ffmpeg` مش موجود كنظام على Wispbyte، و`imageio-ffmpeg` في requirements هو اللي بيجيب نسخة جاهزة منه، فسيبها في القائمة.

## حدود لازم تعرفها

- يوتيوب غالبًا بيرفض السيرفرات (بيقول "confirm you're not a bot"). المواقع العادية واللينكات المباشرة شغالة.
- السيرفر بيحتفظ بالفيديو نص ساعة بالكتير، ومفيش قاعدة بيانات ولا تسجيل دخول. أي حد يعرف اللينك يقدر يستخدمه، فمتشاركوش.
- على Railway: الـ 5 دولار في الشهر بتكفي حوالي 100 جيجا تنزيل لو السيرفر نايم وهو مش شغال.
