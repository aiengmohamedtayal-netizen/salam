import {
  Camera,
  FileText,
  Info,
  AlertTriangle,
  CheckCircle2,
  RotateCcw,
  Phone,
  Sparkles,
  ScanFace,
} from 'lucide-react';
import { Card } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { AiGuidanceCard } from '@/components/feedback/AiGuidanceCard';
import { useTranslation } from '@/context/LanguageContext';
import { cn } from '@/lib/utils';

const EXPRESSION_STYLES = {
  neutral: 'bg-slate-500/15 text-slate-800 border-slate-500/30',
  happy: 'bg-emerald-500/15 text-emerald-800 border-emerald-500/30',
  sad: 'bg-sky-500/15 text-sky-800 border-sky-500/30',
  angry: 'bg-rose-500/15 text-rose-800 border-rose-500/30',
  fear: 'bg-amber-500/15 text-amber-900 border-amber-500/30',
  disgust: 'bg-orange-500/15 text-orange-900 border-orange-500/30',
  surprise: 'bg-indigo-500/15 text-indigo-800 border-indigo-500/30',
};

function pct(value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${Math.round(value * 100)}%`;
}

/**
 * ImageAnalysisResult Component
 * Renders genuine standalone image-analysis outputs from `POST /api/v1/analysis/image`:
 * - Path A: Facial Expression Recognition (YuNet + ViT FER2013)
 * - Path B: Arabic/English OCR (EasyOCR) + separate Arabic NLP analysis
 */
export function ImageAnalysisResult({
  result,
  onReset,
  hideReset = false,
  hideDisclaimer = false,
  hideGuidance = false,
  className,
}) {
  const { t, language } = useTranslation();
  const isEn = language === 'en';

  if (!result || typeof result !== 'object') {
    return null;
  }

  const imageInfo = result.image_info || {};
  const facial = result.facial_analysis || {};
  const ocr = result.ocr_analysis || {};
  const textAnalysis = result.text_analysis || null;
  const disclaimer = result.disclaimer || {};
  const faces = Array.isArray(facial.faces) ? facial.faces : [];
  const isNoSignal = result.status === 'no_signal';

  const getExpressionLabel = (key) => {
    const translated = t(`multimodal.imageResults.expressions.${key}`);
    return translated && translated !== `multimodal.imageResults.expressions.${key}` ? translated : key;
  };

  return (
    <div className={cn('space-y-6', className)} data-testid="image-analysis-result" data-status={result.status}>
      <Card variant="default" padding="lg" className="border border-surface-border bg-surface-card space-y-5">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-surface-border pb-4">
          <div className="flex items-start gap-3">
            <div
              className={cn(
                'w-10 h-10 rounded-full flex items-center justify-center shrink-0',
                isNoSignal ? 'bg-amber-500/15 text-amber-700' : 'bg-sky-500/15 text-sky-700'
              )}
            >
              {isNoSignal ? (
                <AlertTriangle className="w-5 h-5" aria-hidden="true" />
              ) : (
                <CheckCircle2 className="w-5 h-5" aria-hidden="true" />
              )}
            </div>
            <div className="space-y-0.5">
              <h3 className="text-base font-bold text-text-primary">
                {isNoSignal ? t('multimodal.imageResults.noSignalTitle') : t('multimodal.imageResults.title')}
              </h3>
              <p className="text-xs text-text-muted leading-relaxed">
                {isNoSignal ? t('multimodal.imageResults.noSignalDesc') : t('multimodal.imageResults.subtitle')}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-[11px] text-text-muted">
            {imageInfo.format && (
              <span dir="ltr" className="px-2.5 py-1 rounded-full bg-surface-elevated border border-surface-border font-mono">
                {String(imageInfo.format).toUpperCase()} {imageInfo.width}×{imageInfo.height}
              </span>
            )}
            {Number.isFinite(result.processing_ms) && (
              <span dir="ltr" className="px-2.5 py-1 rounded-full bg-surface-elevated border border-surface-border font-mono">
                {result.processing_ms} ms
              </span>
            )}
          </div>
        </div>

        {/* Path A: Facial Expression Recognition */}
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <ScanFace className="w-4 h-4 text-sky-600" aria-hidden="true" />
              <h4 className="text-sm font-bold text-text-primary">
                {t('multimodal.imageResults.facialTitle')}
              </h4>
            </div>
            <span className="text-xs font-semibold text-text-secondary">
              {t('multimodal.imageResults.facesDetected')}{' '}
              <span dir="ltr" className="font-mono font-bold text-text-primary">
                {facial.face_count ?? faces.length}
              </span>
            </span>
          </div>

          {faces.length === 0 ? (
            <div className="p-3.5 rounded-lg border border-surface-border bg-surface-elevated/40 text-xs text-text-secondary">
              {facial.note || t('multimodal.imageResults.noFaces')}
            </div>
          ) : (
            <div className="space-y-3">
              {faces.map((face, idx) => {
                const sortedProbs = Object.entries(face.probabilities || {}).sort((a, b) => b[1] - a[1]);
                return (
                  <div
                    key={idx}
                    className="p-4 rounded-[var(--radius-lg)] border border-surface-border bg-surface-elevated/40 space-y-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-bold text-text-secondary">
                          {t('multimodal.imageResults.faceLabel')} #{idx + 1}
                        </span>
                        <span
                          className={cn(
                            'inline-flex items-center px-2.5 py-0.5 rounded-full border text-xs font-bold',
                            EXPRESSION_STYLES[face.expression] || EXPRESSION_STYLES.neutral
                          )}
                        >
                          {getExpressionLabel(face.expression)}
                        </span>
                      </div>

                      <div className="flex flex-wrap items-center gap-3 text-[11px] text-text-muted">
                        <span>
                          {t('multimodal.imageResults.expressionConfidence')}{' '}
                          <strong dir="ltr" className="font-mono text-text-primary">
                            {pct(face.confidence)}
                          </strong>
                        </span>
                        <span>
                          {t('multimodal.imageResults.detectionConfidence')}{' '}
                          <strong dir="ltr" className="font-mono text-text-primary">
                            {pct(face.detection_confidence)}
                          </strong>
                        </span>
                      </div>
                    </div>

                    {sortedProbs.length > 0 && (
                      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                        {sortedProbs.map(([label, prob]) => (
                          <div key={label} className="space-y-1">
                            <div className="flex items-center justify-between text-[11px] text-text-secondary">
                              <span>{getExpressionLabel(label)}</span>
                              <span dir="ltr" className="font-mono font-semibold text-text-primary">
                                {pct(prob)}
                              </span>
                            </div>
                            <div className="h-1.5 w-full rounded-full bg-surface-border overflow-hidden">
                              <div
                                className={cn(
                                  'h-full rounded-full transition-all',
                                  label === face.expression ? 'bg-sky-600' : 'bg-sky-400/50'
                                )}
                                style={{ width: `${Math.max(2, Math.round(prob * 100))}%` }}
                              />
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}

              {facial.note && (
                <p className="text-[11px] text-amber-900 bg-amber-500/10 border border-amber-500/25 rounded-md px-3 py-2 leading-relaxed">
                  {facial.note}
                </p>
              )}
            </div>
          )}

          {facial.model_info?.name && (
            <div className="flex items-center gap-1.5 text-[11px] text-text-muted">
              <Camera className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
              <span>{t('multimodal.imageResults.modelProvenance')}</span>
              <span dir="ltr" className="font-mono">
                {facial.detector_info?.name || 'YuNet'} + {facial.model_info.name} ({facial.model_info.license})
              </span>
            </div>
          )}
        </div>

        {/* Path B: OCR & Separate Arabic NLP Text Analysis */}
        <div className="pt-4 border-t border-surface-border space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <FileText className="w-4 h-4 text-teal-600" aria-hidden="true" />
              <h4 className="text-sm font-bold text-text-primary">
                {t('multimodal.imageResults.ocrTitle')}
              </h4>
            </div>

            {ocr.has_text && (
              <div className="flex items-center gap-3 text-[11px] text-text-muted">
                <span>
                  {t('multimodal.imageResults.ocrLines')}{' '}
                  <strong dir="ltr" className="font-mono text-text-primary">
                    {ocr.line_count}
                  </strong>
                </span>
                {Number.isFinite(ocr.average_confidence) && (
                  <span>
                    {t('multimodal.imageResults.ocrConfidence')}{' '}
                    <strong dir="ltr" className="font-mono text-text-primary">
                      {pct(ocr.average_confidence)}
                    </strong>
                  </span>
                )}
              </div>
            )}
          </div>

          {!ocr.has_text ? (
            <div className="p-3.5 rounded-lg border border-surface-border bg-surface-elevated/40 text-xs text-text-secondary">
              {t('multimodal.imageResults.noText')}
            </div>
          ) : (
            <div className="space-y-3">
              {/* Extracted OCR Text */}
              <div className="p-3.5 rounded-[var(--radius-lg)] border border-surface-border bg-surface-elevated/40 space-y-1.5">
                <span className="text-[11px] font-bold text-text-muted block">
                  {t('multimodal.imageResults.extractedTextLabel')}
                </span>
                <p
                  dir="auto"
                  className="text-xs text-text-primary whitespace-pre-wrap leading-relaxed font-medium"
                >
                  {ocr.extracted_text}
                </p>
              </div>

              {/* Separate Text Analysis Result from Existing Arabic NLP Pipeline */}
              {textAnalysis && (
                <div className="p-4 rounded-[var(--radius-lg)] border border-teal-500/25 bg-teal-500/5 space-y-2">
                  <div className="flex items-center gap-2 text-xs font-bold text-teal-800">
                    <Sparkles className="w-4 h-4 text-teal-600 shrink-0" aria-hidden="true" />
                    <span>{t('multimodal.imageResults.textAnalysisTitle')}</span>
                  </div>

                  {textAnalysis.status === 'ok' ? (
                    <div className="space-y-1.5 text-xs text-text-secondary">
                      <div className="flex flex-wrap items-center gap-4">
                        <span>
                          {t('multimodal.imageResults.textAnalysisLevel')}{' '}
                          <strong className="text-teal-900">{textAnalysis.indicator_level}</strong>
                        </span>
                        {Number.isFinite(textAnalysis.distress_probability) && (
                          <span>
                            {t('multimodal.imageResults.textAnalysisProb')}{' '}
                            <strong dir="ltr" className="font-mono text-text-primary">
                              {pct(textAnalysis.distress_probability)}
                            </strong>
                          </span>
                        )}
                        {Number.isFinite(textAnalysis.confidence_score) && (
                          <span>
                            {t('multimodal.imageResults.textAnalysisConfidence')}{' '}
                            <strong dir="ltr" className="font-mono text-text-primary">
                              {pct(textAnalysis.confidence_score)}
                            </strong>
                          </span>
                        )}
                      </div>

                      {textAnalysis.guidance?.summary && (
                        <p className="text-xs text-text-primary leading-relaxed pt-1">
                          {textAnalysis.guidance.summary}
                        </p>
                      )}

                      {Array.isArray(textAnalysis.influenced_spans) && textAnalysis.influenced_spans.length > 0 && (
                        <p className="text-[11px] text-text-muted">
                          {t('multimodal.imageResults.textAnalysisSpans')}{' '}
                          <span className="text-text-primary font-medium">
                            {textAnalysis.influenced_spans.join(' • ')}
                          </span>
                        </p>
                      )}
                    </div>
                  ) : (
                    <div className="text-xs text-text-secondary space-y-1">
                      <p>
                        {t('multimodal.imageResults.textAnalysisNonOk')}{' '}
                        <span dir="ltr" className="font-mono font-semibold text-text-primary">
                          {textAnalysis.status}
                        </span>
                      </p>
                      {textAnalysis.guidance?.summary && (
                        <p className="text-xs text-text-muted">{textAnalysis.guidance.summary}</p>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {ocr.model_info?.name && (
            <div className="flex items-center gap-1.5 text-[11px] text-text-muted">
              <FileText className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
              <span>{t('multimodal.imageResults.modelProvenance')}</span>
              <span dir="ltr" className="font-mono">
                {ocr.model_info.name} ({ocr.model_info.license})
              </span>
            </div>
          )}
        </div>
      </Card>

      {/* AI-Enhanced Image & OCR Guidance (optional) */}
      {!hideGuidance && result.guidance && (
        <AiGuidanceCard
          guidance={result.guidance}
          aiEnhanced={Boolean(result.ai_enhanced)}
          titleAr="خلاصة وإرشادات تحليل الصورة"
          titleEn="Image Analysis Summary & Guidance"
        />
      )}

      {/* Non-Diagnostic Ethical Disclaimer */}
      {!hideDisclaimer && (
        <div className="p-4 rounded-[var(--radius-xl)] bg-amber-500/10 border border-amber-500/30 space-y-2">
          <div className="flex items-center gap-2 text-amber-900 font-bold text-xs">
            <Info className="w-4 h-4 text-amber-700 shrink-0" aria-hidden="true" />
            <span>{isEn ? 'Scientific & Ethical Notice' : 'تنبيه علمي وأخلاقي مهم'}</span>
          </div>
          {disclaimer.facial_expression_notice && (
            <p className="text-xs text-text-secondary leading-relaxed">
              {disclaimer.facial_expression_notice}
            </p>
          )}
          {disclaimer.text_analysis_notice && (
            <p className="text-xs text-text-secondary leading-relaxed">
              {disclaimer.text_analysis_notice}
            </p>
          )}
          <div className="flex items-center gap-2 pt-1 text-xs text-teal-800 font-semibold">
            <Phone className="w-3.5 h-3.5 text-teal-700 shrink-0" aria-hidden="true" />
            <span>{t('multimodal.results.hotlineAdvice')}</span>
          </div>
        </div>
      )}

      {!hideReset && onReset && (
        <div className="flex justify-center pt-1">
          <Button
            type="button"
            variant="secondary"
            size="md"
            onClick={onReset}
            className="flex items-center gap-2"
          >
            <RotateCcw className="w-4 h-4" aria-hidden="true" />
            <span>{t('multimodal.resetCta')}</span>
          </Button>
        </div>
      )}
    </div>
  );
}
