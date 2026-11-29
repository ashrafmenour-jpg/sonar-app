# Sonar — المرحلة 0 من Sonar Next · المطلوب من أحمد (مرة واحدة، حوالي 10 دقايق)

**إيه الجديد:**
1. **جامع بيانات** (`server/collector.py`): كل 5 دقايق بيسجل الـ funding والـ Open Interest وعمق دفتر الأوامر لأكبر 30 عقد على Binance، وعمق نفس العملات على XT وKuCoin. بيانات عامة بس: مفيش مفاتيح ولا أوامر. الحجم حوالي 100–150 ميجا في السنة، والملفات بتتحفظ 30 يوم على السيرفر ونسخة يومية بتتنقل لـ GitHub.
2. **مُشغّل جديد** (`server/launch.py`): بيشغّل `runner.py` و`collector.py` من نسخة الـ repo اللي بتتسحب كل 20 دقيقة. من هنا ورايح أي تحديث لكود السيرفر هيوصل لوحده **من غير rebuild**. لو نسخة الـ repo فيها مشكلة ووقعت مرتين ورا بعض، بيرجع للنسخة اللي جوا الـ image لوحده.
3. **`mem_limit` من 2g لـ 3g:** صفحة Sonar كانت بتقع كل حوالي 6 ساعات، والسيرفر فيه 4 جيجا.

## الخطوات
```bash
cd /opt/sonar-app && git pull
cd server && docker compose up -d --build
docker compose logs --tail 50 sonar
```
لازم تشوف في الـ logs:
- `launch: started /app/repo/server/runner.py`
- `launch: started /app/repo/server/collector.py`
- `Sonar اشتغل على السيرفر (نسخة …)`

## التأكد (بعد 10 دقايق)
- `https://ashraf.zedshub.net/status` ← سطر **«جامع البيانات»** فيه `ok: True` وعدد صفوف أكبر من صفر.
- `https://ashraf.zedshub.net/c?k=<READ_TOKEN>` ← قايمة الملفات (ملف اليوم `YYYY-MM-DD.jsonl.gz`).
- الملفات نفسها في `server/data/collect/` على السيرفر.

## سر واحد على GitHub (علشان النسخة اليومية تتنقل)
GitHub ← repo `ashrafmenour-jpg/sonar-app` ← **Settings → Secrets and variables → Actions → New repository secret**
- الاسم: `SONAR_READ_TOKEN`
- القيمة: نفس `READ_TOKEN` اللي في `server/.env`

ده مفتاح قراءة بس، مابيفتحش Sonar ولا بيتحكم في حاجة. من غيره الجمع شغال عادي، بس النسخة اليومية مش هتتنقل لـ GitHub.

## لو حصلت مشكلة
- الكونتينر مش بيقوم: `docker compose logs --tail 200 sonar` وابعت الناتج لأشرف.
- الرجوع للنسخة القديمة: `cd /opt/sonar-app && git checkout HEAD~1 -- server && cd server && docker compose up -d --build`
- الجامع لوحده فيه مشكلة ← `server/data/collect/_error.log`. وقوع الجامع مايأثرش على Sonar نفسه.
