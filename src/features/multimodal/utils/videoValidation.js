export const MAX_VIDEO_FILE_SIZE_BYTES = 50 * 1024 * 1024; // 50 MB

export const ACCEPTED_VIDEO_EXTENSIONS = ['.mp4', '.m4v', '.mov', '.webm', '.mkv', '.avi'];

export const ACCEPTED_VIDEO_MIME_TYPES = [
  'video/mp4',
  'video/quicktime',
  'video/webm',
  'video/x-matroska',
  'video/matroska',
  'video/x-msvideo',
  'video/avi',
  'video/msvideo',
];

export const VIDEO_ACCEPT_ATTR = `${ACCEPTED_VIDEO_EXTENSIONS.join(',')},video/*`;

export function formatVideoFileSize(bytes) {
  if (!bytes || bytes <= 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB'];
  const i = Math.min(sizes.length - 1, Math.floor(Math.log(bytes) / Math.log(k)));
  return `${parseFloat((bytes / Math.pow(k, i)).toFixed(1))} ${sizes[i]}`;
}

export function formatVideoDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds <= 0) return '00:00';
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

/**
 * Pure client-side validation for an uploaded video File.
 * Server-side container magic-byte validation remains authoritative.
 *
 * @param {File | null | undefined} file
 * @returns {{ valid: true } | { valid: false, errorCode: 'EMPTY_FILE' | 'FILE_TOO_LARGE' | 'UNSUPPORTED_TYPE' }}
 */
export function validateUploadedVideoFile(file) {
  if (!file || typeof file.size !== 'number' || file.size <= 0) {
    return { valid: false, errorCode: 'EMPTY_FILE' };
  }
  if (file.size > MAX_VIDEO_FILE_SIZE_BYTES) {
    return { valid: false, errorCode: 'FILE_TOO_LARGE' };
  }

  const name = typeof file.name === 'string' ? file.name.toLowerCase().trim() : '';
  const hasAcceptedExt = ACCEPTED_VIDEO_EXTENSIONS.some((ext) => name.endsWith(ext));
  const baseMime = typeof file.type === 'string' ? file.type.split(';')[0].trim().toLowerCase() : '';
  const hasAcceptedMime = baseMime ? ACCEPTED_VIDEO_MIME_TYPES.includes(baseMime) : false;

  if (!hasAcceptedExt && !hasAcceptedMime) {
    return { valid: false, errorCode: 'UNSUPPORTED_TYPE' };
  }

  return { valid: true };
}
