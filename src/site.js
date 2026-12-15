// The public address of the app, used for canonical links and share previews. If GreenOrb moves to a
// custom domain, change it here, in index.html, public/robots.txt and the API's ALLOWED_ORIGINS.
export const SITE = 'https://greenorb-gilt.vercel.app';
export const DEFAULT_TITLE = 'GreenOrb – ESG report intelligence: emissions data traced to the page';
export const DEFAULT_DESCRIPTION =
  'GreenOrb reads company sustainability and BRSR reports and shows Scope 1, 2 and 3 emissions, energy, water and waste for hundreds of companies, with every figure linked to the page it came from.';

function setTag(selector, attr, value, create) {
  let el = document.head.querySelector(selector);
  if (!el && create) {
    el = create();
    document.head.appendChild(el);
  }
  if (el) el.setAttribute(attr, value);
}

/** Title, description and canonical address for the current page (read by search engines that run JavaScript). */
export function setPageMeta({ title, description } = {}) {
  const t = title ? `${title} | GreenOrb` : DEFAULT_TITLE;
  const d = description || DEFAULT_DESCRIPTION;
  const url = SITE + window.location.pathname;
  document.title = t;
  setTag('meta[name="description"]', 'content', d);
  setTag('meta[property="og:title"]', 'content', t);
  setTag('meta[property="og:description"]', 'content', d);
  setTag('meta[property="og:url"]', 'content', url);
  setTag('link[rel="canonical"]', 'href', url, () => Object.assign(document.createElement('link'), { rel: 'canonical' }));
}
