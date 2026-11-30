"""
indicators.py — Linguistic risk attribution patterns for the Radar engine.

These are ATTRIBUTION indicators only — they flag linguistic signals that
correlate with misinformation patterns across Modern Standard Arabic (MSA)
and Egyptian Arabic (العامية المصرية). They do NOT determine truth or clinical diagnosis.

Categories:
  1. Miracle / Instant / Absolute Cure Claims
  2. Alarmist / Fatalistic Health Fear-Mongering
  3. Anti-Treatment / Medication Discontinuation Risk
  4. Moralizing / Stigma Framing
  5. Unverified Viral / Missing Source Framing:
     - Primary publishing origin unclear (viral / forwarded / anonymous)
     - Lack of verified sources (absence of accredited health & research entities)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class LinguisticIndicator:
    id: str
    label_ar: str
    label_en: str
    patterns: list[re.Pattern] = field(default_factory=list)


INDICATORS: list[LinguisticIndicator] = [
    # 1. Miracle / Instant / Absolute Cure Claims
    LinguisticIndicator(
        id="miracle_cure",
        label_ar="وعود بعلاج سحري أو فوري غير مثبت علمياً",
        label_en="Unverified claims of miraculous or immediate cure",
        patterns=[
            re.compile(r"(علاج\s*نهائي|نهائياً|نهائي|شفاء\s*كامل|شفاء\s*تام|يشفى\s*تماماً|يشفى\s*كلياً)", re.IGNORECASE),
            re.compile(r"(خلال\s*\d+\s*(أيام|ايام|يوم)|في\s*(يوم|يومين|ثلاثة\s*أيام|٣\s*أيام|3\s*أيام|أسبوع\s*واحد))", re.IGNORECASE),
            re.compile(r"(فوراً|فورا|بشكل\s*سحري|معجزة|سحر\s*العلاج|إعجاز|علاج\s*سحري)", re.IGNORECASE),
            re.compile(r"(مضمون\s*(100%|١٠٠%)|(100%|١٠٠%)\s*مضمون)", re.IGNORECASE),
            re.compile(r"(يغني\s*عن\s*(العلاج|الدكتور|الطبيب)|بدون\s*الحاجة\s*لأي\s*علاج)", re.IGNORECASE),
            re.compile(r"(من\s*غير\s*(دكتور|طبيب|علاج)|بدون\s*(طبيب|دكتور))", re.IGNORECASE),
            re.compile(r"(أعشاب\s*طبيعية\s*تعالج|خلطة\s*سحرية|وصفة\s*مجربة\s*للشفاء)", re.IGNORECASE),
        ],
    ),
    # 2. Alarmist / Fatalistic Health Fear-Mongering
    LinguisticIndicator(
        id="alarmist_fear",
        label_ar="صياغة تهويلية أو تخويفية مبالغ فيها",
        label_en="Sensational or exaggerated alarmist phrasing",
        patterns=[
            re.compile(r"(الموت\s*البطيء|موت\s*بطيء|قاتل\s*صامت|يؤدي\s*(للجنون|إلى\s*الجنون)|يجيب\s*جنان)", re.IGNORECASE),
            re.compile(r"(يدمر\s*المخ|يدمر\s*الدماغ|تلف\s*دائم|كارثة\s*صحية|صادم|خطير\s*جداً|خطير\s*جدًا)", re.IGNORECASE),
            re.compile(r"(لن\s*تصدق|لا\s*يصدق|كارثة\s*محتمة|نهاية\s*حياتك)", re.IGNORECASE),
        ],
    ),
    # 3. Anti-Treatment / Medication Discontinuation Risk
    LinguisticIndicator(
        id="anti_treatment",
        label_ar="تحريض على إيقاف العلاج الطبي دون إشراف",
        label_en="Urging medical treatment discontinuation without supervision",
        patterns=[
            re.compile(r"(وقف\s*(الدواء|العلاج)|توقف\s*(الدواء|العلاج)|توقفها\s*لوحدك|توقفه\s*لوحدك)", re.IGNORECASE),
            re.compile(r"(ارمي\s*الأدوية|ارم\s*الدواء|بلاش\s*(أدوية|ادوية)|اوعى\s*تاخد\s*دوا)", re.IGNORECASE),
            re.compile(r"(مخدرات\s*وتسبب\s*إدمان|كلها\s*مخدرات|بتسبب\s*إدمان|تسبب\s*إدمان|بتعمل\s*إدمان)", re.IGNORECASE),
        ],
    ),
    # 4. Moralizing / Stigma Framing
    LinguisticIndicator(
        id="stigma_framing",
        label_ar="ربط الاضطرابات النفسية بالوصم أو ضعف الإرادة",
        label_en="Attributing psychiatric conditions to moral failing or stigma",
        patterns=[
            re.compile(r"(ضعف\s*إيمان|ضعف\s*ايمان|قلة\s*إيمان|قلة\s*ايمان|قلة\s*دين|ضعف\s*دين)", re.IGNORECASE),
            re.compile(r"(مجرد\s*دلع|دلع|قلة\s*إرادة|ضعف\s*إرادة|مش\s*راجل)", re.IGNORECASE),
            re.compile(r"(ملبوس|لبس\s*جن|مس\s*شيطاني|سحر\s*وحسد|سحر|حسد|عين\s*وصابتك)", re.IGNORECASE),
        ],
    ),
    # 5. Primary publishing origin unclear (viral / forwarded / anonymous)
    LinguisticIndicator(
        id="unclear_origin",
        label_ar="مصدر النشر الأساسي غير واضح",
        label_en="Primary publishing origin unclear",
        patterns=[
            re.compile(r"(أنباء\s*متداولة|تداول\s*منشورات|منشورات\s*متداولة|رسائل\s*متداولة)", re.IGNORECASE),
            re.compile(r"(يُقال|يقال|تزعم|يزعم|سراً|سرا|دون\s*علمهم|من\s*غير\s*ما\s*يعرفوا)", re.IGNORECASE),
            re.compile(r"(ينتشر\s*على|متداول\s*على|ترند|viral|forwarded)", re.IGNORECASE),
        ],
    ),
]

# Authoritative health and research entities in Egypt & globally
_AUTHORITATIVE_ENTITIES = re.compile(
    r"(وزارة\s*الصحة|الأمانة\s*العامة|منظمة\s*الصحة|WHO|16328|دورية\s*محكمة|دراسة\s*سريرية|الجمعية\s*الأمريكية\s*للطب\s*النفسي|APA)",
    re.IGNORECASE,
)

# Indicator for absence of accredited sources
_LACK_OF_SOURCES_INDICATOR = LinguisticIndicator(
    id="lack_of_sources",
    label_ar="نقص المصادر المعتمدة",
    label_en="Lack of verified sources",
    patterns=[],
)

# Circulating-phrasing detector — signals content being forwarded/shared virally
_CIRCULATING_PATTERNS = [
    re.compile(
        r"(ينتشر|متداول|تداول|أنباء\s*عن|أنباء\s*متداولة|رسائل\s*تزعم|منشورات\s*تروج|منشورات\s*متداولة|يُقال|يقال|سراً|سرا|دون\s*علمهم)",
        re.IGNORECASE,
    ),
    re.compile(r"(forwarded|viral|trending)", re.IGNORECASE),
]


def detect_indicators(text: str) -> list[LinguisticIndicator]:
    """
    Return indicators whose patterns match within the text.
    If the text contains claims/narratives without referencing any authoritative entity,
    also append the 'lack_of_sources' indicator.
    """
    matched: list[LinguisticIndicator] = []
    for indicator in INDICATORS:
        if any(p.search(text) for p in indicator.patterns):
            matched.append(indicator)

    # If any risk indicator is present OR viral phrasing is present,
    # and no authoritative entity is cited, flag lack of sources.
    has_authoritative = bool(_AUTHORITATIVE_ENTITIES.search(text))
    if not has_authoritative and (matched or is_circulating_phrasing(text)):
        matched.append(_LACK_OF_SOURCES_INDICATOR)

    return matched


def is_circulating_phrasing(text: str) -> bool:
    """True if the text uses forwarded/viral language patterns."""
    return any(p.search(text) for p in _CIRCULATING_PATTERNS)
