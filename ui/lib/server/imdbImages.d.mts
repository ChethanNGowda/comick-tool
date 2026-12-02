export class ImdbImageError extends Error { code: string; }
export const MAX_IMDB_IMAGE_BYTES: number;
export const IMDB_IMAGE_HOSTS: Set<string>;
export function validateImdbImageUrl(value: string): URL | null;
export function localEpisodeImagePath(episodeId: string, extension: string): string;
export function isLocalEpisodeImage(value: string): boolean;
export function countLocalEpisodeImages(rows: Array<{ preview?: string | null }>): number;
export function downloadAndRecordEpisodeImage(options: {
  outputFile: string;
  imagesDir: string;
  episodeId: string;
  fetchImpl?: typeof fetch;
  maxBytes?: number;
}): Promise<{ path: string; bytes: number; type: string; status: "downloaded" }>;
