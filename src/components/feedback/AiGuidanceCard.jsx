import { CheckCircle2, Sparkles, GitMerge } from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { useTranslation } from '@/context/LanguageContext';
import { cn } from '@/lib/utils';

/**
 * Shared non-diagnostic AI-enhanced guidance and recommendations card.
 * Resolves Arabic/English strings dynamically from the active UI language.
 */
export function AiGuidanceCard({
  guidance,
  aiEnhanced = false,
  crossModalNoteAr = null,
  crossModalNoteEn = null,
  titleAr = 'التفسير والإرشادات الداعمة',
  titleEn = 'Supportive Insight & Guidance',
  className,
}) {
  const { language } = useTranslation();
  const isEn = language === 'en';

  if (!guidance || typeof guidance !== 'object') {
    return null;
  }

  const summary = isEn
    ? guidance.summaryEn || guidance.summary || guidance.summaryAr || ''
    : guidance.summaryAr || guidance.summary || guidance.summaryEn || '';

  const crossModalNote = isEn
    ? crossModalNoteEn || crossModalNoteAr || ''
    : crossModalNoteAr || crossModalNoteEn || '';

  const recommendations = Array.isArray(guidance.recommendations)
    ? guidance.recommendations
    : [];

  if (!summary && recommendations.length === 0 && !crossModalNote) {
    return null;
  }

  return (
    <div
      className={cn(
        'p-4 sm:p-5 rounded-2xl bg-teal-50/60 dark:bg-teal-950/25 border border-teal-200/80 dark:border-teal-800/60 space-y-4 text-start',
        className
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-teal-900 dark:text-teal-200 font-bold text-xs sm:text-sm">
          <Sparkles className="w-4 h-4 text-teal-600 dark:text-teal-400 shrink-0" aria-hidden="true" />
          <span>{isEn ? titleEn : titleAr}</span>
        </div>

        {aiEnhanced && (
          <Badge variant="primary" size="sm" className="gap-1 text-[11px]">
            <Sparkles className="w-3 h-3" aria-hidden="true" />
            <span>{isEn ? 'AI-Enhanced Response' : 'تحسين الاستجابة بالذكاء الاصطناعي'}</span>
          </Badge>
        )}
      </div>

      {summary && (
        <p className="text-xs sm:text-sm leading-relaxed text-text-primary font-medium">
          {summary}
        </p>
      )}

      {crossModalNote && (
        <div className="p-3 rounded-xl bg-surface-card/80 border border-teal-500/20 flex items-start gap-2 text-xs text-text-secondary leading-relaxed">
          <GitMerge className="w-4 h-4 text-teal-600 shrink-0 mt-0.5" aria-hidden="true" />
          <span>{crossModalNote}</span>
        </div>
      )}

      {recommendations.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3 pt-1">
          {recommendations.map((rec, idx) => {
            const recTitle = isEn ? rec.titleEn || rec.titleAr : rec.titleAr || rec.titleEn;
            const recText = isEn ? rec.textEn || rec.textAr : rec.textAr || rec.textEn;
            return (
              <div
                key={idx}
                className="p-3.5 rounded-xl bg-surface-card border border-teal-200/70 dark:border-teal-800/50 space-y-1.5"
              >
                <div className="flex items-center gap-1.5 text-teal-800 dark:text-teal-300 font-bold text-xs">
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-teal-600" aria-hidden="true" />
                  <span>{recTitle}</span>
                </div>
                <p className="text-[11px] sm:text-xs text-text-secondary leading-relaxed">
                  {recText}
                </p>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
