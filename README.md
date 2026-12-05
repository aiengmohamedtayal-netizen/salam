<div align="center">

<img src="docs/assets/banner.svg" alt="AMAL — Multimodal Arabic AI Platform" width="100%"/>

# 🌿 أمل — AMAL

### Arabic AI-Powered Mental Health Awareness Platform
### منظومة الوعي النفسي الذكي باللغة العربية — تقييم نصي وصوتي ومرئي ورادار تحقق من الشائعات

[![Python](https://img.shields.io/badge/Python-3.11--3.13-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Node.js](https://img.shields.io/badge/Node.js-20%2B-339933?logo=node.js&logoColor=white)](https://nodejs.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![Git LFS](https://img.shields.io/badge/Git%20LFS-337MB%20Voice%20Model-F05033?logo=git&logoColor=white)](https://git-lfs.com/)
[![AI Powered](https://img.shields.io/badge/AI-Powered%20%7C%20Explainable-7C3AED)]()

</div>

---

## 🌟 نظرة عامة — Overview

**أمل (AMAL)** is a production Arabic mental-health **awareness** platform (Egyptian dialect + Modern Standard Arabic) powered by explainable, multimodal AI. It analyzes language, voice, and facial signals to surface *early awareness indicators* — responsibly worded, never as a medical diagnosis.

| القدرة — Capability | الوصف — What it does | التقنية — Engine |
| --- | --- | --- |
| 📝 **Arabic Text Evaluation** | تحليل المؤشرات اللغوية من كتابة المستخدم | MARBERTv2 / Tri-Modal bundle |
| 🎙️ **Voice Emotion & Speech Analysis** | تحليل المشاعر من التسجيلات الصوتية | Whisper-Small emotion model (`model.pt`, 337 MB via Git LFS) |
| 🖼️ **Facial & Image Analysis** | تحليل تعبيرات الوجه من الصور | YuNet + ViT FER + EasyOCR (ar/en) |
| 📡 **Rumor & Fact-Checking Radar** | التحقق من الادعاءات الصحية النفسية المنتشرة | Radar NLP — multilingual-e5-small + mDeBERTa-v3 XNLI |
| 🤖 **Sovereign AI Assistant** | مساعد ذكي وتوليد مقالات ونصائح توعوية | LLM via `AMAL_SOVEREIGN_API_KEY` |

---

## 🏗️ معمارية النظام — System Architecture

<img src="docs/assets/architecture.svg" alt="AMAL System Architecture" width="100%"/>

### End-to-End Inference Pipeline

```mermaid
%%{init: {'theme': 'base', 'themeVariables': {'primaryColor': '#6D28D9', 'primaryTextColor': '#ffffff', 'primaryBorderColor': '#4C1D95', 'lineColor': '#7C3AED', 'secondaryColor': '#0E7490', 'tertiaryColor': '#1E293B'}}}%%
graph TD
    subgraph IN["User Inputs"]
        T["Arabic Text"]
        A["Audio / Voice"]
        I["Image / Face"]
        C["News / Claims"]
    end
    GW["FastAPI Gateway<br/>Auth · Validation · Routing"]
    T --> GW
    A --> GW
    I --> GW
    C --> GW
    GW --> TM["Text Engine<br/>MARBERTv2 / Tri-Modal"]
    GW --> VM["Voice Engine<br/>Whisper-Small"]
    GW --> IM["Image Engine<br/>YuNet + ViT FER + EasyOCR"]
    GW --> RM["Rumor Radar<br/>e5-small + mDeBERTa XNLI"]
    TM --> OUT["Unified Awareness Insights<br/>Explainable · Non-diagnostic"]
    VM --> OUT
    IM --> OUT
    RM --> OUT
```

---

## ⚡ ابدأ من هنا — Team Quickstart

<img src="docs/assets/setup-flow.svg" alt="AMAL Setup Flow — Clone, First Run, Env Keys, Daily Launch" width="100%"/>

### Step 1 — Clone with Git LFS (⚠️ Crucial)

The voice model (`model.pt`, **337 MB**) is stored with **Git LFS**. You **must** install Git LFS *before* cloning, otherwise you will only get a tiny pointer file instead of the real model:

```bash
git lfs install
git clone https://github.com/aiengmohamedtayal-netizen/salam.git
cd salam
```

> [!IMPORTANT]
> 🚫 **Do NOT use "Download ZIP"** — Git LFS files do not download completely in a ZIP, and the 337 MB voice model will arrive as a tiny pointer file instead of the real weights.
>
> [!TIP]
> Already cloned without Git LFS? Run this inside the project folder: `git lfs pull`

### Step 2 — First-Time Setup: `start(first).bat`

Double-click **`start(first).bat`** (Windows). It automatically:

1. Verifies Python & Node.js are installed
2. Creates the environment files (`api/.env` + `.env.local`) from the examples
3. Creates a Python virtualenv and installs backend deps (`pip install -r api/requirements.txt`)
4. Installs frontend deps (`npm install`)
5. Starts both servers and opens the browser

> ⏳ The first run takes longer **once** — EasyOCR, ViT, YuNet, and the Radar models are downloaded from Hugging Face and cached locally.

### Step 3 — Environment Variables (`api/.env`)

The repository is **public**, so the real `api/.env` is never committed. **Core features work out-of-the-box with no keys:**

| ✅ Works without keys | 🔑 Requires keys (shared privately by the team lead) |
| --- | --- |
| Text evaluation · Voice analysis · Image analysis · Rumor Radar · Standard login | **AI Assistant + article/tip generation:** `AMAL_SOVEREIGN_API_KEY` |
| | **OTP verification emails:** `AMAL_SMTP_USER` + `AMAL_SMTP_PASSWORD` |
| | **Google login (optional):** `AMAL_GOOGLE_CLIENT_ID` + `AMAL_GOOGLE_CLIENT_SECRET` |

> [!NOTE]
> 🔒 Never commit a real `.env` file. Keys are shared with the team in a private message — paste them into your local `api/.env` only.

### Step 4 — Daily Startup: `start.bat`

After the first setup, just run **`start.bat`** — both servers start immediately, no downloads.

| | URL |
| --- | --- |
| Frontend | `http://localhost:5173` |
| API + Docs | `http://127.0.0.1:8000` · docs at `/docs` |

<details>
<summary>🛠️ Manual startup (without the .bat files)</summary>

```bash
# Terminal 1 — Backend (from the api/ folder)
cd api
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# Terminal 2 — Frontend (from the repo root)
npm run dev
```

Full manual setup (venv, installs, env files) is in the detailed team guide below.

</details>


### First Run vs. Daily Run

```mermaid
%%{init: {'theme': 'base', 'themeVariables': {'primaryColor': '#2563EB', 'primaryTextColor': '#ffffff', 'primaryBorderColor': '#1D4ED8', 'lineColor': '#38BDF8', 'secondaryColor': '#059669', 'tertiaryColor': '#1E293B'}}}%%
flowchart LR
    subgraph FIRST["First Run — start(first).bat (once)"]
        F1["Create .env files"] --> F2["Install pip + npm dependencies"] --> F3["Cache HF models<br/>EasyOCR · ViT · YuNet · Radar"] --> F4["Start servers"]
    end
    subgraph DAILY["Daily — start.bat"]
        D1["Start servers instantly"]
    end
    FIRST --> DAILY
```

> **Note:** Sample voice files (`.wav`) are not included in the repo — test voice analysis by recording or uploading any audio from the Voice page in the app.

---

## 📌 ملاحظات الخصوصية والحساب

> يتطلب التقييم حساباً، وتُحفظ نصوص التقييم وإجاباتك في سجل حسابك للرجوع إليها أو حذفها. راجع صفحة الخصوصية قبل الاستخدام. تكامل الـAPI موثق في [api/README.md](api/README.md) والعقد في [contracts/openapi.json](contracts/openapi.json). تتطلب نتائج الاستدلال نموذجاً مدرباً ومعتمداً غير موجود في المستودع؛ لذلك لا يُنتج الخادم درجات تجريبية.

تتضمن صفحة الحساب إعدادات الملف الشخصي والمظهر واللغة وكلمة المرور وتصدير سجل التقييمات أو حذفه. تسجيل الدخول عبر Google يستخدم OAuth من الخادم ويتطلب إعداد بيانات العميل في `api/.env`؛ راجع [تعليمات إعداد Google OAuth](api/README.md#environment).

واجهة أمامية إنتاجية كاملة لنظام التوعية بالصحة النفسية والاستكشاف المبكر للمؤشرات اللغوية العربية، مع التركيز على اللهجة المصرية واللغة العربية الفصحى، مدعومة بالذكاء الاصطناعي المفسَّر (Explainable AI).

---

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
