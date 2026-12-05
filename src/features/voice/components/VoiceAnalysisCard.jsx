import { Sparkles, Mic, UploadCloud, Play, Loader2 } from 'lucide-react';
import { Card } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { VoiceRecorder } from './VoiceRecorder';
import { AudioUploader } from './AudioUploader';
import { useTranslation } from '@/context/LanguageContext';
import { cn } from '@/lib/utils';

/**
 * VoiceAnalysisCard Component
 * Container supporting both browser microphone recording (converted to WAV)
 * and audio file upload (WAV, MP3, M4A, OGG, FLAC, WebM), with explicit Analyze CTA.
 */
export function VoiceAnalysisCard({
  mode = 'record',
  onModeChange,
  audioBlob,
  audioUrl,
  duration = 0,
  onAudioChange,
  onAnalyze,
  isLoading = false,
  className,
}) {
  const { t } = useTranslation();

  const isRecordMode = mode === 'record';
  const hasReadyAudio = isRecordMode
    ? Boolean(audioBlob && audioUrl && duration >= 2)
    : Boolean(audioBlob && audioUrl);

  const tabs = [
    { id: 'record', label: t('voice.modes.record'), icon: Mic },
    { id: 'upload', label: t('voice.modes.upload'), icon: UploadCloud },
  ];

  const handleSelectMode = (nextMode) => {
    if (isLoading || nextMode === mode) return;
    onModeChange?.(nextMode);
  };

  return (
    <Card
      variant="default"
      padding="lg"
      className={cn('space-y-6 border border-surface-border bg-surface-card', className)}
    >
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-surface-border pb-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            {isRecordMode ? (
              <Mic className="w-5 h-5 text-teal-600" aria-hidden="true" />
            ) : (
              <UploadCloud className="w-5 h-5 text-teal-600" aria-hidden="true" />
            )}
            <h2 className="text-base font-bold text-text-primary">
              {isRecordMode ? t('voice.cardTitle') : t('voice.upload.cardTitle')}
            </h2>
          </div>
          <p className="text-xs text-text-muted">
            {isRecordMode ? t('voice.cardSubtitle') : t('voice.upload.cardSubtitle')}
          </p>
        </div>

        <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-teal-500/10 border border-teal-500/20 text-xs font-semibold text-teal-800 self-start sm:self-center">
          <Sparkles className="w-3.5 h-3.5 text-teal-600" aria-hidden="true" />
          <span>
            {hasReadyAudio
              ? isRecordMode
                ? t('voice.recordingComplete')
                : t('voice.upload.fileSelected')
              : t('voice.badge')}
          </span>
        </div>
      </div>

      {/* Mode Switcher Tabs: Record vs Upload */}
      <div
        role="tablist"
        aria-label={t('voice.modes.ariaLabel')}
        className="grid grid-cols-2 gap-1.5 p-1 rounded-xl bg-surface-elevated border border-surface-border"
      >
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const selected = mode === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={selected}
              disabled={isLoading}
              onClick={() => handleSelectMode(tab.id)}
              className={cn(
                'flex items-center justify-center gap-2 px-4 py-2 text-xs sm:text-sm font-semibold rounded-lg transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500/60',
                selected
                  ? 'bg-surface-card text-teal-700 shadow-sm border border-surface-border'
                  : 'text-text-muted hover:text-text-primary cursor-pointer',
                isLoading && 'opacity-50 cursor-not-allowed'
              )}
            >
              <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* Active Input Panel */}
      <div role="tabpanel">
        {isRecordMode ? (
          <VoiceRecorder
            audioBlob={audioBlob}
            audioUrl={audioUrl}
            duration={duration}
            onChange={onAudioChange}
            disabled={isLoading}
          />
        ) : (
          <AudioUploader
            file={audioBlob}
            audioUrl={audioUrl}
            duration={duration}
            onChange={onAudioChange}
            disabled={isLoading}
          />
        )}
      </div>

      {/* Action CTA */}
      <div className="pt-2 flex flex-col sm:flex-row items-center justify-between gap-3 border-t border-surface-border">
        <p className="text-xs text-text-muted">
          {t('voice.disclaimerShort')}
        </p>

        <Button
          type="button"
          variant="primary"
          size="md"
          onClick={onAnalyze}
          disabled={!hasReadyAudio || isLoading}
          aria-busy={isLoading}
          className="w-full sm:w-auto flex items-center justify-center gap-2"
        >
          {isLoading ? (
            <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
          ) : (
            <Play className="w-4 h-4 fill-current" aria-hidden="true" />
          )}
          <span>{isLoading ? t('voice.analyzingVoice') : t('voice.analyzeVoice')}</span>
        </Button>
      </div>
    </Card>
  );
}
