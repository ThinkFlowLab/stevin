/** A link to somewhere outside the page, from a URL the page did not write (a citation's scan, a reference's record,
 *  a release's notes): only an `http:` or `https:` URL becomes one, so a `javascript:` or `data:` URL in a record
 *  is never run by a tap. */

/** The URL as an absolute `http:` or `https:` address, or null for any other scheme or a string that is not a URL. */
export function webHref(url) {
  if (typeof url !== 'string' || !url.trim()) return null;
  let u;
  try { u = new URL(url.trim()); } catch { return null; }      // a relative or malformed URL is not a link out
  return u.protocol === 'http:' || u.protocol === 'https:' ? u.href : null;
}

/** Makes `a` open the URL in a new tab, without access to this page, when `webHref` takes it; says whether it did. */
export function linkOut(a, url) {
  const href = webHref(url);
  if (!href) return false;
  a.href = href; a.target = '_blank'; a.rel = 'noopener noreferrer';
  return true;
}
