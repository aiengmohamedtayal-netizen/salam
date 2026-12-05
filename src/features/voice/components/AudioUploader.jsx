import { useState, useRef, useCallback } from 'react';
import { UploadCloud, FileAudio, AlertCircle } from 'lucide-react';
import { AudioPreview } from './AudioPreview';
import {
  AUDIO_ACCEPT_ATTR,
  formatAudioFileSize,
  validateUploadedAudioFile,
} from '../utils/audioValidation';
import { useTranslation } from '@/context/LanguageContext';
import { cn } from '@/lib/utils';

/**
 * AudioUploader Component
 * Drag-and-drop and standard file picker for WAV, MP3, M4A, OGG, FLAC, and WebM files.
 * Never uploads automatically — passes the selected File to the parent for explicit analysis.
 */
export function AudioUploader({
  file,
  audioUrl,
  duration = 0,
  onChange,
  disabled = false,
  className,
}) {
  const { t } = useTranslation();
  const fileInputRef = useRef(null);
  const [isDragging, setIsDragging] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);

  const handleFileProcess = useCallback(
    (selectedFile) => {
      if (disabled || !selectedFile) return;
      setErrorMessage(null);

      const validation = validateUploadedAudioFile(selectedFile);
      if (!validation.valid) {
        if (validation.errorCode === 'FILE_TOO_LARGE') {
          setErrorMessage(t('voice.upload.errors.tooLarge'));
        } else if (validation.errorCode === 'UNSUPPORTED_TYPE') {
          setErrorMessage(t('voice.upload.errors.unsupportedType'));
        } else {
          setErrorMessage(t('voice.upload.errors.invalidFile'));
        }
        return;
      }

      if (audioUrl && audioUrl.startsWith('blob:')) {
        URL.revokeObjectURL(audioUrl);
      }

      const newUrl = URL.createObjectURL(selectedFile);
      onChange(selectedFile, newUrl, 0);
    },
    [audioUrl, disabled, onChange, t]
  );

  const handleInputChange = (e) => {
    const selected = e.target.files?.[0];
    if (selected) {
      handleFileProcess(selected);
    }
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const handleDrop = (e) => {
    e.preventDefault();
    setIsDragging(false);
    if (disabled) return;
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      handleFileProcess(e.dataTransfer.files[0]);
    }
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    if (!disabled) {
      setIsDragging(true);
    }
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    setIsDragging(false);
  };

  const handleBrowseClick = () => {
    if (disabled) return;
    fileInputRef.current?.click();
  };

  const handleKeyDown = (e) => {
    if (disabled) return;
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      handleBrowseClick();
    }
  };

  const handleRemove = () => {
    if (disabled) return;
    if (audioUrl && audioUrl.startsWith('blob:')) {
      URL.revokeObjectURL(audioUrl);
    }
    setErrorMessage(null);
    onChange(null, null, 0);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const handleDurationLoaded = (loadedDuration) => {
    if (file && audioUrl && Number.isFinite(loadedDuration) && loadedDuration > 0 && duration === 0) {
      onChange(file, audioUrl, loadedDuration);
    }
  };

  return (
    <div className={cn('flex flex-col gap-4 w-full', className)}>
      <input
        ref={fileInputRef}
        type="file"
        accept={AUDIO_ACCEPT_ATTR}
        onChange={handleInputChange}
        disabled={disabled}
        className="hidden"
        aria-label={t('voice.upload.selectFile')}
      />

      {!audioUrl || !file ? (
        <div
          role="button"
          tabIndex={disabled ? -1 : 0}
          aria-disabled={disabled}
          aria-label={t('voice.upload.dropzoneAria')}
          onClick={handleBrowseClick}
          onKeyDown={handleKeyDown}
          onDrop={handleDrop}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          className={cn(
            'flex flex-col items-center justify-center p-8 rounded-[var(--radius-xl)] border-2 border-dashed transition-all text-center space-y-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500/60',
            disabled
              ? 'opacity-50 cursor-not-allowed border-surface-border bg-surface-elevated/40'
              : isDragging
              ? 'border-teal-500 bg-teal-500/10 cursor-pointer'
              : 'border-surface-border bg-surface-card/60 hover:border-teal-500/60 hover:bg-teal-500/5 cursor-pointer'
          )}
        >
          <div className="w-12 h-12 rounded-2xl bg-teal-500/10 border border-teal-500/20 flex items-center justify-center text-teal-600">
            <UploadCloud className="w-6 h-6" aria-hidden="true" />
          </div>

          <div className="space-y-1">
            <p className="text-sm font-bold text-text-primary">
              {t('voice.upload.dropzoneTitle')}
            </p>
            <p className="text-xs text-text-secondary">
              {t('voice.upload.dropzoneSubtitle')}
            </p>
          </div>

          <div className="flex flex-wrap items-center justify-center gap-2 pt-1 text-[11px] text-text-muted">
            <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-surface-elevated border border-surface-border">
              <FileAudio className="w-3 h-3 text-teal-600" aria-hidden="true" />
              <span>{t('voice.upload.supportedFormats')}</span>
            </span>
            <span className="px-2.5 py-0.5 rounded-full bg-surface-elevated border border-surface-border">
              {t('voice.upload.maxSize')}
            </span>
          </div>
        </div>
      ) : (
        <AudioPreview
          audioUrl={audioUrl}
          duration={duration}
          fileName={file.name}
          fileSize={formatAudioFileSize(file.size)}
          statusLabel={t('voice.upload.fileSelected')}
          reRecordLabel={t('voice.upload.replaceFile')}
          deleteLabel={t('voice.upload.removeFile')}
          onReRecord={handleBrowseClick}
          onDelete={handleRemove}
          onDurationLoaded={handleDurationLoaded}
          disabled={disabled}
        />
      )}

      {errorMessage && (
        <div
          className="flex items-center gap-2 p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700 font-medium"
          role="alert"
        >
          <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" aria-hidden="true" />
          <span>{errorMessage}</span>
        </div>
      )}
    </div>
  );
}
