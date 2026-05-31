import { useState, useEffect } from 'react';

// Clean inline SVG placeholder — a little house on a soft sage→sky gradient.
// Inline data URI so there are no image files in the repo and no network
// request. Used as the LAST-RESORT fallback when a real photo and the remote
// stock placeholder both fail to load.
const PLACEHOLDER =
  'data:image/svg+xml;utf8,' +
  encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300">
      <defs>
        <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stop-color="#CFE3D0"/>
          <stop offset="1" stop-color="#CFE0EC"/>
        </linearGradient>
      </defs>
      <rect width="400" height="300" fill="url(#g)"/>
      <g fill="none" stroke="#5B7A63" stroke-width="9" stroke-linejoin="round" stroke-linecap="round" opacity="0.85">
        <path d="M120 165 L200 105 L280 165 V215 a6 6 0 0 1 -6 6 H126 a6 6 0 0 1 -6 -6 Z"/>
        <path d="M180 221 V185 h40 v36"/>
      </g>
      <text x="200" y="262" font-family="system-ui,Arial,sans-serif" font-size="16" fill="#5B7A63" text-anchor="middle" opacity="0.8">Photo coming soon</text>
    </svg>`
  );

// Small curated set of apartment/house photos from the Unsplash CDN (remote,
// so nothing is committed to the repo). Sized + compressed via query params
// to stay light. If any of these ever fail to load, ListingImage falls back to
// the inline SVG above, so a dead URL never shows a broken image.
const STOCK_PHOTOS = [
  'https://images.unsplash.com/photo-1545324418-cc1a3fa10c00', // apartment building
  'https://images.unsplash.com/photo-1493809842364-78817add7ffb', // cozy living room
  'https://images.unsplash.com/photo-1502672260266-1c1ef2d93688', // bright interior
  'https://images.unsplash.com/photo-1560448204-e02f11c3d0e2', // modern apartment
  'https://images.unsplash.com/photo-1568605114967-8130f3a36994', // house exterior
  'https://images.unsplash.com/photo-1522708323590-d24dbb6b0267', // furnished living room
  'https://images.unsplash.com/photo-1560185007-cde436f6a4d0', // apartment block
  'https://images.unsplash.com/photo-1484154218962-a197022b5858', // kitchen
  'https://images.unsplash.com/photo-1570129477492-45c003edd2be', // suburban house
  'https://images.unsplash.com/photo-1493663284031-b7e3aefcae8e', // student-style room
].map((u) => `${u}?auto=format&fit=crop&w=800&q=70`);

// Stable string hash so a given listing id always maps to the same photo.
function hashSeed(seed) {
  const s = String(seed ?? '');
  let h = 0;
  for (let i = 0; i < s.length; i += 1) {
    h = (h * 31 + s.charCodeAt(i)) | 0;
  }
  return Math.abs(h);
}

// Deterministically pick a stock photo for a listing. Same id -> same image,
// so the grid looks varied but stable between renders.
export function placeholderPhotoFor(seed) {
  if (!STOCK_PHOTOS.length) return PLACEHOLDER;
  return STOCK_PHOTOS[hashSeed(seed) % STOCK_PHOTOS.length];
}

export function isLikelyImageUrl(s) {
  if (!s) return false;
  try {
    const u = new URL(s);
    if (!['http:', 'https:', 'data:'].includes(u.protocol)) return false;
  } catch {
    return false;
  }
  return true;
}

/**
 * URL input + live preview. Designed so we can swap in real file uploads
 * later without changing call sites — `value` is always a string URL or "".
 */
export default function ImagePreviewInput({
  value = '',
  onChange,
  label = 'Photo URL (optional)',
  hint,
}) {
  const [url, setUrl] = useState(value);
  const [valid, setValid] = useState(isLikelyImageUrl(value));
  const [loaded, setLoaded] = useState(false);
  const [errored, setErrored] = useState(false);

  useEffect(() => setUrl(value), [value]);

  function update(v) {
    setUrl(v);
    setErrored(false);
    setLoaded(false);
    setValid(isLikelyImageUrl(v));
    onChange(v);
  }

  return (
    <label className="block">
      <span className="label">{label}</span>
      <input
        type="url"
        value={url}
        onChange={(e) => update(e.target.value)}
        placeholder="https://…"
        className="input"
      />
      {hint && <p className="text-xs text-ink-500 mt-1">{hint}</p>}
      {url && !valid && (
        <p className="text-xs text-red-600 mt-1">Not a valid http(s) URL.</p>
      )}
      <div className="mt-2 w-40 h-32 rounded-lg overflow-hidden bg-cream-100 border border-ink-100">
        <img
          src={valid && !errored ? url : PLACEHOLDER}
          alt="Preview"
          onLoad={() => setLoaded(true)}
          onError={() => setErrored(true)}
          className="w-full h-full object-cover"
        />
      </div>
      {valid && errored && (
        <p className="text-xs text-red-600 mt-1">
          Image failed to load. Check the URL is publicly accessible.
        </p>
      )}
    </label>
  );
}

// Renders a listing photo with a graceful fallback chain:
//   real photo (src)  ->  deterministic stock photo (by seed)  ->  inline SVG
// `seed` is typically the listing id so each card gets a stable, varied photo
// when it has no real one of its own.
export function ListingImage({ src, alt = '', className = '', seed }) {
  const stock = placeholderPhotoFor(seed);
  const chain = [];
  if (src) chain.push(src);
  if (stock && stock !== PLACEHOLDER) chain.push(stock);
  chain.push(PLACEHOLDER);

  const [idx, setIdx] = useState(0);
  // Restart the chain if the inputs change (e.g. list re-renders with new data).
  useEffect(() => setIdx(0), [src, seed]);

  return (
    <img
      src={chain[Math.min(idx, chain.length - 1)]}
      alt={alt}
      onError={() => setIdx((i) => Math.min(i + 1, chain.length - 1))}
      className={className}
      loading="lazy"
    />
  );
}
