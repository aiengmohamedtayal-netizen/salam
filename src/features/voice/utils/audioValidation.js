export const MAX_AUDIO_FILE_SIZE_BYTES = 15 * 1024 * 1024; // 15 MB

export const ACCEPTED_AUDIO_EXTENSIONS = ['.wav', '.mp3', '.m4a', '.ogg', '.flac', '.webm'];

export const ACCEPTED_AUDIO_MIME_TYPES = [
  'audio/wav',
  'audio/wave',
  'audio/x-wav',
  'audio/mpeg',
  'audio/mp3',
  'audio/mp4',
  'audio/m4a',
  'audio/x-m4a',
  'audio/ogg',
  'audio/flac',
  'audio/x-flac',
  'audio/webm',
];

export const AUDIO_ACCEPT_ATTR = `${ACCEPTED_AUDIO_EXTENSIONS.join(',')},audio/*`;

export function formatAudioFileSize(bytes) {
  if (!bytes || bytes <= 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB'];
  const i = Math.min(sizes.length - 1, Math.floor(Math.log(bytes) / Math.log(k)));
  return `${parseFloat((bytes / Math.pow(k, i)).toFixed(1))} ${sizes[i]}`;
}

/**
 * Pure client-side validation for an uploaded audio File.
 * Server-side content signature validation remains authoritative.
 *
 * @param {File | null | undefined} file
 * @returns {{ valid: true } | { valid: false, errorCode: 'EMPTY_FILE' | 'FILE_TOO_LARGE' | 'UNSUPPORTED_TYPE' }}
 */
export function validateUploadedAudioFile(file) {
  if (!file || typeof file.size !== 'number' || file.size <= 0) {
    return { valid: false, errorCode: 'EMPTY_FILE' };
  }
  if (file.size > MAX_AUDIO_FILE_SIZE_BYTES) {
    return { valid: false, errorCode: 'FILE_TOO_LARGE' };
  }

  const name = typeof file.name === 'string' ? file.name.toLowerCase().trim() : '';
  const hasAcceptedExt = ACCEPTED_AUDIO_EXTENSIONS.some((ext) => name.endsWith(ext));
  const baseMime = typeof file.type === 'string' ? file.type.split(';')[0].trim().toLowerCase() : '';
  const hasAcceptedMime = baseMime ? ACCEPTED_AUDIO_MIME_TYPES.includes(baseMime) : false;

  if (!hasAcceptedExt && !hasAcceptedMime) {
    return { valid: false, errorCode: 'UNSUPPORTED_TYPE' };
  }

  return { valid: true };
}
