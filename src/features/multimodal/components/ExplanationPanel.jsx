import { useState } from 'react';
import { Type, Eye, Layers, Info, Sparkles } from 'lucide-react';
import { useTranslation } from '@/context/LanguageContext';
import { cn } from '@/lib/utils';

/**
 * ExplanationPanel Component
 * Future-ready Explainability (XAI) UI presenting token weights,
 * visual heatmaps, and multimodal cross-attention cues without claiming clinical causality.
 *
 * @param {object} props
 * @param {'textOnly'|'imageOnly'|'multimodal'} props.modality
 * @param {string} [props.className]
 */
export function ExplanationPanel({
  modality = 'multimodal',
  dynamicResult = null,
  imageResult = null,
  videoResult = null,
  synthesisResult = null,
  className,
}) {
  const { t, language } = useTranslation();
  const isEn = language === 'en';
  const [activeTab, setActiveTab] = useState(() => {
    if (modality === 'imageOnly' || modality === 'videoOnly') return 'vision';
    return 'text';
  });

  const tabs = [
    { id: 'text', label: t('multimodal.results.tabText'), icon: Type, disabled: modality === 'imageOnly' || modality === 'videoOnly' },
    { id: 'vision', label: t('multimodal.results.tabVision'), icon: Eye, disabled: modality === 'textOnly' },
    { id: 'fusion', label: t('multimodal.results.tabCombined'), icon: Layers, disabled: modality === 'textOnly' || modality === 'imageOnly' || modality === 'videoOnly' },
  ];

  const signals = Array.isArray(dynamicResult?.linguisticSignals) ? dynamicResult.linguisticSignals : [];
  const confidencePct = Number.isFinite(dynamicResult?.confidenceScore)
    ? Math.round(dynamicResult.confidenceScore * 100)
    : null;
  const distressPct = Number.isFinite(dynamicResult?.distressProbability)
    ? Math.round(dynamicResult.distressProbability * 100)
    : null;
  const unprocessed = Array.isArray(dynamicResult?.unprocessedModalities)
    ? dynamicResult.unprocessedModalities
    : [];

  return (
    <div
      className={cn(
        'rounded-[var(--radius-xl)] border border-surface-border bg-surface-card p-5 space-y-4',
        className
      )}
    >
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-surface-border pb-3">
        <div className="flex items-center gap-2">
          <Sparkles className="w-4 h-4 text-teal-600" aria-hidden="true" />
          <h4 className="text-sm font-bold text-text-primary">
            {t('multimodal.results.xaiTitle')}
          </h4>
        </div>

        {/* Tab Navigation */}
        <div className="flex items-center gap-1 bg-surface-elevated p-1 rounded-lg border border-surface-border/60">
          {tabs.map((tab) => {
            const Icon = tab.icon;
            const isSelected = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                disabled={tab.disabled}
                onClick={() => setActiveTab(tab.id)}
                className={cn(
                  'flex items-center gap-1.5 px-3 py-1 text-xs font-semibold rounded-md transition-all',
                  isSelected
                    ? 'bg-surface-card text-teal-700 shadow-sm border border-surface-border'
                    : 'text-text-muted hover:text-text-primary disabled:opacity-40 disabled:hover:text-text-muted cursor-pointer disabled:cursor-not-allowed'
                )}
              >
                <Icon className="w-3.5 h-3.5" aria-hidden="true" />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Tab Content Panels */}
      {activeTab === 'text' && (
        <div className="space-y-3 pt-1">
          <div className="p-3 rounded-lg bg-teal-500/5 border border-teal-500/20 text-xs text-text-secondary leading-relaxed">
            <span className="font-semibold text-teal-800">
              {t('multimodal.results.textMarkers')}:
            </span>{' '}
            {signals.length > 0
              ? signals.join(' • ')
              : isEn
              ? 'No recognized Arabic attribution tokens were matched.'
              : 'لم تُطابَق عبارات عربية كافية لاستخراج أوزان التأثير.'}
          </div>

          {confidencePct !== null && distressPct !== null && (
            <div className="space-y-2 text-xs">
              <div className="flex justify-between items-center text-text-muted">
                <span>{isEn ? 'Calibrated Distress Indicator Score' : 'مؤشر الضيق المعايَر (Text Bundle)'}</span>
                <span className="font-semibold text-text-primary font-mono">{distressPct}%</span>
              </div>
              <div className="h-2 w-full bg-surface-border rounded-full overflow-hidden">
                <div className="h-full bg-teal-600 rounded-full transition-all" style={{ width: `${distressPct}%` }} />
              </div>

              <div className="flex justify-between items-center text-text-muted pt-1">
                <span>{isEn ? 'Model Estimate Confidence' : 'درجة الثقة في التقدير'}</span>
                <span className="font-semibold text-text-primary font-mono">{confidencePct}%</span>
              </div>
              <div className="h-2 w-full bg-surface-border rounded-full overflow-hidden">
                <div className="h-full bg-teal-500 rounded-full transition-all" style={{ width: `${confidencePct}%` }} />
              </div>
            </div>
          )}
        </div>
      )}

      {activeTab === 'vision' && (
        <div className="space-y-3 pt-1">
          <div className="p-3 rounded-lg bg-sky-500/5 border border-sky-500/20 text-xs text-text-secondary leading-relaxed">
            <span className="font-semibold text-sky-800">
              {t('multimodal.results.visualMarkers')}:
            </span>{' '}
            {imageResult ? (
              imageResult.facial_analysis?.face_count > 0 ? (
                isEn
                  ? `Detected ${imageResult.facial_analysis.face_count} face(s) via YuNet + ViT FER (${imageResult.facial_analysis.faces.map((f) => `${f.expression} ${Math.round((f.confidence || 0) * 100)}%`).join(', ')}). Standalone visual signal only—not merged with text distress score.`
                  : `تم رصد ${imageResult.facial_analysis.face_count} وجه عبر YuNet + ViT FER (${imageResult.facial_analysis.faces.map((f) => `${f.expression} ${Math.round((f.confidence || 0) * 100)}%`).join('، ')}). إشارة بصرية مستقلة ولا تُدمج مع مؤشر الضيق اللغوي.`
              ) : imageResult.ocr_analysis?.has_text ? (
                isEn
                  ? `Extracted ${imageResult.ocr_analysis.line_count} OCR text line(s) via EasyOCR (no detectable faces).`
                  : `تم استخراج ${imageResult.ocr_analysis.line_count} سطر نصي عبر EasyOCR (بدون وجوه مرصودة).`
              ) : isEn ? (
                'Standalone image analysis completed: no detectable faces or readable text found.'
              ) : (
                'اكتمل التحليل المستقل للصورة: لم يُرصد وجه واضح أو نص مقروء.'
              )
            ) : videoResult ? (
              videoResult.visual_analysis?.frames_with_faces > 0 ? (
                isEn
                  ? `Video frame sampling (${videoResult.visual_analysis.sampled_frames} frames): detected faces in ${videoResult.visual_analysis.frames_with_faces} frame(s), dominant expression ${videoResult.visual_analysis.dominant_expression}.`
                  : `تحليل إطارات الفيديو (${videoResult.visual_analysis.sampled_frames} إطارات): رُصدت وجوه في ${videoResult.visual_analysis.frames_with_faces} إطارات بتعبير سائد (${videoResult.visual_analysis.dominant_expression}).`
              ) : videoResult.ocr_analysis?.has_text ? (
                isEn
                  ? `Extracted ${videoResult.ocr_analysis.line_count} unique on-screen OCR line(s) across sampled video frames.`
                  : `تم استخراج ${videoResult.ocr_analysis.line_count} سطر نصي فريد من شاشة الفيديو عبر OCR.`
              ) : isEn ? (
                'Video frames analyzed: no detectable faces or readable on-screen text found.'
              ) : (
                'تم فحص إطارات الفيديو: لم يُرصد وجه واضح أو نص مقروء على الشاشة.'
              )
            ) : unprocessed.includes('image')
              ? isEn
                ? 'Raw image preprocessing is not bundled (the checkpoint requires 49-d facial landmark sequences). No visual features were fabricated.'
                : 'معالجة الصور الخام غير متاحة لأن النموذج يتطلب متسلسلات خصائص بصرية (49 بُعداً). لم يتم توليد أي نتائج بصرية وهمية.'
              : isEn
              ? 'Visual sequence features were evaluated by the 49-d visual encoder.'
              : 'تم تقييم متسلسلات الخصائص البصرية عبر المشفر ذي 49 بُعداً.'}
          </div>
        </div>
      )}

      {activeTab === 'fusion' && (
        <div className="space-y-3 pt-1">
          <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/30 text-xs text-text-secondary leading-relaxed">
            <span className="font-semibold text-amber-800">
              {t('multimodal.results.fusionMarkers')}:
            </span>{' '}
            {(isEn
              ? synthesisResult?.crossModalNoteEn || synthesisResult?.summaryEn
              : synthesisResult?.crossModalNoteAr || synthesisResult?.summaryAr) ||
              dynamicResult?.visualNote ||
              (isEn
                ? 'Gated fusion runs across all preprocessed modalities supplied to the checkpoint.'
                : 'يعمل الدمج الموزون على الوسائط المعالَجة المتوفرة فقط.')}
          </div>
        </div>
      )}

      {/* Non-diagnostic Transparency Note */}
      <div className="flex items-start gap-2 pt-2 border-t border-surface-border/60 text-[11px] text-text-muted">
        <Info className="w-3.5 h-3.5 shrink-0 text-text-muted mt-0.5" aria-hidden="true" />
        <p>
          {t('multimodal.results.disclaimerNotice')}
        </p>
      </div>
    </div>
  );
}
