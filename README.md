# أمل (Amal) — منظومة الوعي النفسي الذكي باللغة العربية

**أمل** منظومة توعية بالصحة النفسية باللغة العربية (بتركيز على اللهجة المصرية والفصحى)، مبنية بمحركات ذكاء اصطناعي مفسَّرة (Explainable AI). المنظومة بتقدّم:

- **تقييم وتحليل نصي** للمؤشرات اللغوية من كتابة المستخدم
- **تحليل صوتي** للمشاعر من التسجيلات الصوتية
- **تحليل صور** وتعبيرات وجه
- **رادار شائعات** للتحقق من الادعاءات الصحية النفسية المنتشرة
- **مساعد ذكي** ومحتوى توعوي — وكل النتائج بلغة توعوية مسؤولة، **ليست تشخيصًا طبيًا**

---

## ⚡ ابدأ من هنا — تشغيل المشروع في 3 خطوات (للفريق)

### الخطوة 1: حمّل المشروع بـ Git LFS — مش ZIP

المشروع فيه ملف أوزان كبير (`model.pt` بحجم 337 MB) مرفوع عبر **Git LFS**، فالتحميل الصحيح يكون بالاستنساخ:

```bash
git lfs install
git clone https://github.com/aiengmohamedtayal-netizen/salam.git
cd salam
```

> ⚠️ **ممنوع استخدام Download ZIP** من صفحة GitHub — ملفات Git LFS مش هتنزل كاملة وهتلاقي ملفات ناقصة/مؤشرات بدل الأوزان الحقيقية.
> ولو استنسخت قبل ما تثبّت Git LFS، شغّل وانت داخل مجلد `salam`: `git lfs pull`

### الخطوة 2: أول تشغيل — `start(first).bat`

شغّل **`start(first).bat`** (نقر مزدوج، على Windows). هو بيعمل كل حاجة تلقائيًا: إنشاء ملفات البيئة (`api/.env` و`.env.local`)، تثبيت حزم Python وnpm، وتشغيل الخوادم وفتح المتصفح.

> ⏳ أول تشغيل بياخد وقت أطول **مرة واحدة بس** — بيتم فيه تنزيل نماذج الصور ورادار الشائعات (EasyOCR وViT وYuNet ونماذج Radar) من Hugging Face وحفظها في الكاش المحلي.

### الخطوة 3: التشغيل اليومي — `start.bat`

بعد أول مرة، شغّل **`start.bat`** على طول — بيقوم بالخوادم فورًا من غير إعادة تنزيل.

| | الرابط |
| --- | --- |
| الواجهة | `http://localhost:5173` |
| الـ API + التوثيق | `http://127.0.0.1:8000` — التوثيق على `/docs` |

### 🔑 المفاتيح (API Keys) — باختصار

المستودع **عام (Public)** فملف `api/.env` الحقيقي مش مرفوع. الوظائف الأساسية بتشتغل من غير أي مفاتيح:

| بيشتغل من غير مفاتيح ✅ | محتاج مفاتيح في `api/.env` 🔑 |
| --- | --- |
| التقييم النصي، تحليل الصوت، تحليل الصور، رادار الشائعات، تسجيل الدخول العادي | **المساعد الذكي وتوليد المقالات والنصائح:** `AMAL_SOVEREIGN_API_KEY` |
| | **إيميلات رموز التحقق OTP:** ‏`AMAL_SMTP_USER` + `AMAL_SMTP_PASSWORD` |
| | **تسجيل الدخول بـ Google (اختياري):** `AMAL_GOOGLE_CLIENT_ID` + `AMAL_GOOGLE_CLIENT_SECRET` |

المفاتيح بتتشارك مع الفريق في رسالة خاصة — حطها في `api/.env` عندك، **وممنوع رفع أي `.env` حقيقي على المستودع أبدًا**. التفاصيل الكاملة في قسم [إعداد ملفات البيئة](#4-إعداد-ملفات-البيئة-env) تحت.

> **ملحوظة:** عينات الصوت التجريبية (.wav) مش مرفوعة في المستودع — جرّب الصوت بتسجيل أو رفع أي ملف من الموقع نفسه.

---

## 📌 ملاحظات الخصوصية والحساب

> يتطلب التقييم حساباً، وتُحفظ نصوص التقييم وإجاباتك في سجل حسابك للرجوع إليها أو حذفها. راجع صفحة الخصوصية قبل الاستخدام. تكامل الـAPI موثق في [api/README.md](api/README.md) والعقد في [contracts/openapi.json](contracts/openapi.json). تتطلب نتائج الاستدلال نموذجاً مدرباً ومعتمداً غير موجود في المستودع؛ لذلك لا يُنتج الخادم درجات تجريبية.

تتضمن صفحة الحساب إعدادات الملف الشخصي والمظهر واللغة وكلمة المرور وتصدير سجل التقييمات أو حذفه. تسجيل الدخول عبر Google يستخدم OAuth من الخادم ويتطلب إعداد بيانات العميل في `api/.env`؛ راجع [تعليمات إعداد Google OAuth](api/README.md#environment).

واجهة أمامية إنتاجية كاملة لنظام التوعية بالصحة النفسية والاستكشاف المبكر للمؤشرات اللغوية العربية، مع التركيز على اللهجة المصرية واللغة العربية الفصحى، مدعومة بالذكاء الاصطناعي المفسَّر (Explainable AI).

---

## ⚠️ قاعدة السلامة العلمية والأخلاقية الحاسمة
**هذا النظام ليس أداة تشخيص طبي أو نفسي.**
لا يستخدم النظام أي لغة تشخيصية قطعية (مثل "أنت مصاب بـ..." أو "تشخيص طبي")، بل يعتمد لغة توعوية مسؤولة مثل:
- "مؤشرات تستحق الانتباه والرعاية"
- "مؤشر أولي استرشادي"
- "تنبيه توعوي: هذه النتيجة ليست تشخيصاً طبياً"

---

## 🛠 التقنيات المستخدمة (Production Stack)
- **Framework:** React 19 + Vite 8
- **Language:** JavaScript / JSX (خالٍ تماماً من TypeScript)
- **Styling & Design Tokens:** Tailwind CSS v4 (`@theme inline` tokens)
- **Primary Arabic Font:** خط **Cairo** معتمد ومحمّل لكامل التطبيق
- **Layout Direction:** عربي أولاً (`dir="rtl"`) مع خصائص CSS المنطقية
- **Routing:** React Router v7 مع تقسيم الكود والتحميل الكسول (Route-level Lazy Loading)
- **Icons:** `lucide-react`
- **Animations:** `framer-motion` (حركات هادئة مع احترام `prefers-reduced-motion`)

---

## 📂 الهيكل المعماري (Feature-Based Architecture)

```
salam-app/
├── index.html                   # غلاف HTML عربي مع خط Cairo و dir="rtl"
├── vite.config.js               # تكوين Vite مع Tailwind v4 ومسارات @ وبروكسي /api
├── .oxlintrc.json               # قواعد الفحص الساكن (oxlint)
├── .env.example                 # قالب البيئة الأمامية (بدون أي مفاتيح API)
├── DESIGN-SYSTEM.md             # وثيقة مرجعية لتوكنز التصميم والألوان والظلال
├── SECURITY.md                  # ضوابط الأمان والخصوصية
├── contracts/
│   └── openapi.json             # عقد OpenAPI المتزامن مع FastAPI
├── docs/
│   └── backend-architecture.md  # مرجع معمارية الخادم الخلفي
├── api/                         # خادم FastAPI + محرك salam_nlp + اختبارات pytest
│   ├── app/                     # تطبيق API والمصادقة وإعدادات البيئة والبريد
│   ├── salam_nlp/radar/         # خط معالجة التحقق من الادعاءات (Radar NLP)
│   ├── tests/                   # اختبارات API والمصادقة والتحقق
│   ├── Dockerfile               # حاوية إنتاجية للخادم الخلفي
│   ├── pyproject.toml           # إعداد الحزمة والتبعيات المتطابقة مع requirements.txt
│   └── requirements.txt         # تبعيات Python الكاملة للخادم والمحرك اللغوي
└── src/
    ├── main.jsx                 # نقطة الدخول الرئيسية
    ├── App.jsx                  # مغلّف التوجيه والسياقات
    ├── index.css                # توكنز التصميم وقواعد Cairo والاتجاه RTL
    ├── app/
    │   ├── layouts/
    │   │   └── AppShell.jsx     # الهيكل العام (الشريط العلوي، الفوتر، المساعد، التنقل)
    │   └── router/
    │       └── index.jsx        # جدول المسارات وتقسيم الشفرة
    ├── components/
    │   ├── ui/                  # العناصر التفاعلية الأساسية (Button, Card, Input, Dialog, Alert, ...)
    │   ├── feedback/            # ErrorState.jsx, LoadingState.jsx
    │   ├── forms/               # FormField.jsx, FormActions.jsx
    │   ├── navigation/          # Navbar.jsx, MobileMenu.jsx, SidebarCollapse.jsx, Footer.jsx
    │   └── three/               # SalamNeuralNetwork.jsx, WebGLFallback.jsx
    ├── context/                 # AuthContext.jsx, LanguageContext.jsx, ThemeContext.jsx
    ├── features/                # صفحات وميزات التطبيق
    │   ├── home/                # الصفحة الرئيسية والتعريف بالمنظومة
    │   ├── assessment/          # جلسة التقييم الأولي وتحليل النصوص
    │   ├── assistant/           # المساعد الذكي الجانبي (يتصل عبر الخادم الخلفي فقط)
    │   ├── auth/                # تسجيل الدخول، إنشاء الحساب، والتحقق عبر OTP / Google
    │   ├── awareness/           # دليل التوعية النفسية والمفاهيم المغلوطة
    │   ├── multimodal/          # صفحة التحليل متعدد الوسائط
    │   ├── privacy/             # سياسة الخصوصية وسجل البيانات المرتبط بالحساب
    │   ├── rumor-radar/         # رادار التحقق من الشائعات والادعاءات (Radar NLP)
    │   ├── settings/            # إعدادات الحساب والملف الشخصي وكلمة المرور
    │   ├── support/             # دليل الاستشارة المتخصصة وحالات الطوارئ
    │   ├── voice/               # صفحة التسجيل والتحليل الصوتي
    │   └── about/               # كيف يعمل النظام وهندسة NLP و XAI
    ├── services/
    │   ├── amalApi.js           # عميل API الموحّد مع حماية CSRF وجلسات الكوكيز
    │   └── assessmentService.js # خدمة خطوات التقييم اللغوي
    ├── data/
    │   ├── awarenessContent.js  # المحتوى التوعوي والمقالات والتمارين
    │   └── mindfulTips.js       # النصائح والتمارين التفاعلية
    ├── locales/
    │   ├── ar.js                # النصوص العربية
    │   └── en.js                # النصوص الإنجليزية
    └── lib/
        ├── utils.js             # دوال الدمج cn()
        └── motion.js            # إعدادات الحركات الهادئة و reduced-motion
```

---

## 🚀 التشغيل والتطوير (دليل الفريق الكامل)

### 1. المتطلبات الأساسية (Prerequisites)
- **Node.js (LTS 20+)** مع `npm`
- **Python 3.11 – 3.13** (على Windows فعّل خيار **Add Python to PATH** أثناء التثبيت)
- **Git** + **Git LFS** (مطلوب لتحميل أوزان نموذج الصوت الكبيرة `model.pt` بحجم 337 MB)
- **المعالج / كارت الشاشة (CPU / GPU):**
  - يعمل المشروع بالكامل على **CPU** دون الحاجة لكارت شاشة.
  - عند توفر **NVIDIA GPU (CUDA)** يتم استخدامه تلقائياً لنماذج النص والصورة (`AMAL_MODEL_DEVICE=auto`, `AMAL_IMAGE_DEVICE=auto`)، بينما يعمل نموذج الصوت افتراضياً على `cpu` بدقة `float32` (`AMAL_VOICE_DEVICE=cpu`) لضمان استقرار النتائج.

### 2. استنساخ المشروع وتحميل الأوزان الكبيرة (Clone & Git LFS)
```bash
# ثبّت Git LFS مرة واحدة على جهازك قبل الاستنساخ
git lfs install

# استنسخ المستودع (سيقوم بتحميل model.pt تلقائياً)
git clone https://github.com/aiengmohamedtayal-netizen/salam.git
cd salam
```
> إذا قمت بالاستنساخ قبل تفعيل Git LFS، شغّل داخل مجلد المشروع: `git lfs pull`

### 3. أماكن نماذج الذكاء الاصطناعي (AI Models Layout)
| الخدمة / النموذج | المسار داخل المستودع | طريقة التوفير |
| --- | --- | --- |
| **تحليل النص العربي + Tri-Modal** (`arabic_text_cpu_bundle.joblib`, `salam_trimodal_colab.pt`) | `colab_outputs-20261202T132502Z-1-001/colab_outputs/` | مرفق مباشرة في المستودع |
| **نموذج الصوت** (`whisper-small` emotion, `model.pt` ~337 MB) | `aml-model-assets/model_voice_export/model_voice_export/` + `aml-model-assets/voice_model_integration/voice_model_integration/` | عبر **Git LFS** في المستودع |
| **رادار التحقق (Radar NLP)** (`multilingual-e5-small` + `mDeBERTa-v3-base-xnli`) | `api/salam_nlp/radar/artifacts/` + كاش Hugging Face | يُحمَّل تلقائياً من Hugging Face عند أول تشغيل |
| **تحليل الصور (YuNet + ViT FER + EasyOCR ar/en)** | `api/.cache/image_models/` | يُحمَّل تلقائياً عند أول تشغيل للخادم |

### 4. إعداد ملفات البيئة (`.env`)
- **الواجهة الأمامية (`.env.local`):** انسخ `.env.example` إلى `.env.local` (لا تضع أي مفاتيح سرية هنا؛ البروكسي يتصل تلقائياً بـ `http://127.0.0.1:8000`).
- **الخادم الخلفي والذكاء الاصطناعي (`api/.env`):** انسخ `api/.env.example` إلى `api/.env` ثم أضف المفاتيح التالية لتفعيل كافة الميزات:
  - `AMAL_SOVEREIGN_API_KEY`: لتفعيل المساعد الذكي وتوليد المقالات والنصائح.
  - `AMAL_SMTP_USER` و `AMAL_SMTP_PASSWORD`: لإرسال رموز التحقق (OTP) عبر البريد الإلكتروني.
  - `AMAL_GOOGLE_CLIENT_ID` و `AMAL_GOOGLE_CLIENT_SECRET`: اختياري لتفعيل تسجيل الدخول عبر Google OAuth.

---

### 5. التشغيل التلقائي بضغطة زر واحدة (Windows):
- **لأول مرة بعد تنزيل المشروع من GitHub:**
  اضغط نقراً مزدوجاً على ملف **`start(first).bat`**.
  يقوم الملف تلقائياً بـ:
  1. التحقق من تثبيت Python و Node.js.
  2. إنشاء ملفات الإعدادات والبيئة (`api/.env` و `.env.local`) من النماذج تلقائياً (أضف مفاتيح `AMAL_SOVEREIGN_API_KEY` و `AMAL_SMTP_USER` / `AMAL_SMTP_PASSWORD` في `api/.env` لتفعيل التوليد بالذكاء الاصطناعي وإرسال رموز OTP؛ لا تضع أي مفاتيح في `.env.local`).
  3. إنشاء بيئة بايثون افتراضية وتثبيت كافة متطلبات الباك إند (`pip install -r api/requirements.txt`).
  4. تثبيت مكتبات الفرونت إند (`npm install`).
  5. تشغيل سيرفري الباك إند (FastAPI) والفرونت إند (Vite) وفتح المتصفح تلقائياً على الموقع.

- **في المرات التالية للتشغيل السريع اليومي:**
  اضغط مباشرة على **`start.bat`** لتشغيل السيرفرات فوراً دون إعادة تنزيل الحزم.

---

### 6. التشغيل اليدوي عبر سطر الأوامر (CLI):

#### 1. تثبيت الحزم وإعداد البيئة:
```bash
# تثبيت حزم الواجهة
npm install

# إعداد وتثبيت حزم الـ API والذكاء الاصطناعي
cd api
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

> تتطلب مزايا المساعد الذكي وتوليد المقالات/النصائح ضبط `AMAL_SOVEREIGN_API_KEY` داخل `api/.env`، وإرسال رموز التحقق عبر البريد ضبط `AMAL_SMTP_USER` و `AMAL_SMTP_PASSWORD`.

#### 2. تشغيل خوادم التطوير (Frontend + Backend + AI):
```bash
# النافذة الأولى: تشغيل الباك إند ومحركات الذكاء الاصطناعي (من مجلد api)
cd api
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# النافذة الثانية: تشغيل الفرونت إند (من المجلد الرئيسي)
npm run dev
```
> بعد التشغيل: الواجهة على `http://localhost:5173` والـ API على `http://127.0.0.1:8000` والتوثيق على `http://127.0.0.1:8000/docs`.

### 7. الفحص وبناء نسخة الإنتاج:
```bash
# فحص الواجهة بـ oxlint
npm run lint

# تشغيل اختبارات الواجهة للصوت
npm test

# تشغيل اختبارات الخادم الخلفي (من مجلد api)
python -m pytest

# بناء نسخة الإنتاج
npm run build
```

### 8. معاينة نسخة الإنتاج:
```bash
npm run preview
```

---

## 🧰 مشاكل شائعة وحلولها

| المشكلة | السبب والحل |
| --- | --- |
| ملف `model.pt` حجمه صغير جدًا أو مش بيتحمّل | نزلت المشروع ZIP أو استنسخت قبل Git LFS. الحل: `git lfs install` ثم `git lfs pull` من داخل مجلد المشروع |
| أول تشغيل بطيء جدًا | طبيعي في أول مرة فقط — تنزيل نماذج الصور والرادار من Hugging Face للكاش المحلي |
| المساعد الذكي مش بيرد أو توليد المقالات واقف | مفتاح `AMAL_SOVEREIGN_API_KEY` مش موجود في `api/.env` |
| إيميلات OTP مش بتوصل | راجع `AMAL_SMTP_USER` و`AMAL_SMTP_PASSWORD` في `api/.env` |
| عايز أجرب تحليل الصوت ومفيش عينات | سجّل أو ارفع أي ملف صوتي من صفحة التحليل الصوتي في الموقع — العينات التجريبية غير مرفوعة بالمستودع |
