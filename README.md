# أمل (Amal) — منظومة الوعي النفسي الذكي باللغة العربية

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

## 🚀 التشغيل والتطوير

### التشغيل التلقائي بضغطة زر واحدة (Windows):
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

### التشغيل اليدوي عبر سطر الأوامر (CLI):

#### 1. تثبيت الحزم وإعداد البيئة:
```bash
# تثبيت حزم الواجهة
npm install

# إعداد وتثبيت حزم الـ API
cd api
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

> تتطلب مزايا المساعد الذكي وتوليد المقالات/النصائح ضبط `AMAL_SOVEREIGN_API_KEY` داخل `api/.env`، وإرسال رموز التحقق عبر البريد ضبط `AMAL_SMTP_USER` و `AMAL_SMTP_PASSWORD`.

#### 2. تشغيل خوادم التطوير:
```bash
# تشغيل الفرونت إند (من المجلد الرئيسي)
npm run dev

# تشغيل الباك إند (في نافذة أخرى من مجلد api)
uvicorn app.main:app --reload --port 8000
```

### 3. الفحص وبناء نسخة الإنتاج:
```bash
# فحص الواجهة بـ oxlint
npm run lint

# تشغيل اختبارات الخادم الخلفي (من مجلد api)
python -m pytest

# بناء نسخة الإنتاج
npm run build
```

### 4. معاينة نسخة الإنتاج:
```bash
npm run preview
```
