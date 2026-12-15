// Regulatory and market developments that change what sustainability reports must contain.
// Curated by hand: add new items at the top. `date` is when the development happened or was
// announced (YYYY-MM-DD, or YYYY-MM when only the month is known); `checked` is when the entry was last reviewed against its sources.
export const UPDATES_CHECKED = '2026-12-15';

export const UPDATES = [
  {
    id: 'sebi-erp-consultation',
    date: '2026-12-10',
    region: 'India',
    topic: 'ESG ratings',
    title: 'SEBI proposes a single framework for ESG rating providers',
    summary:
      'A consultation paper proposes standalone regulations for ESG rating providers: one registration category instead of two, a lower entry net worth, and permission for every registered provider to certify green debt securities. Comments are open until 24 January 2027.',
    inGreenOrb:
      'Ratings lean on the same BRSR figures GreenOrb extracts. Every figure in GreenOrb links to the page it came from, so a rating input can be checked against the report.',
    sources: [
      { label: 'SEBI consultation paper', url: 'https://www.sebi.gov.in/reports-and-statistics/reports/dec-2026/consultation-paper-on-review-of-the-regulatory-framework-for-esg-rating-providers_106200.html' },
      { label: 'Summary (TaxGuru)', url: 'https://taxguru.in/sebi/sebi-proposes-standalone-esg-rating-providers-regulations-simplified-regulatory-framework.html' },
    ],
  },
  {
    id: 'carb-sb253-2027',
    date: '2026-12-08',
    region: 'United States',
    topic: 'Climate disclosure',
    title: 'California keeps Scope 1 and 2 reporting, extends first-year flexibility',
    summary:
      'The first Scope 1 and 2 reports under SB 253 were due on 10 November 2026, after the Ninth Circuit left that requirement in place. On 8 December CARB issued an enforcement notice extending first-year reporting flexibility to the 2027 cycle. Scope 3 and SB 261 climate-risk reports are not being enforced for now.',
    inGreenOrb:
      'US companies with over $1 billion in revenue now publish Scope 1 and 2 figures. Add those reports to compare them with Indian peers on the same map.',
    sources: [
      { label: 'Cooley', url: 'https://www.cooley.com/news/insight/2026/2026-12-14-carb-extends-sb-253-reporting-flexibility-to-2027' },
      { label: 'Debevoise', url: 'https://www.debevoise.com/insights/publications/2026/12/sb-253-carb-publishes-enforcement-notice-for-2027' },
    ],
  },
  {
    id: 'cop31',
    date: '2026-11-22',
    region: 'Global',
    topic: 'Climate policy',
    title: 'COP31 in Antalya ends without an overall agreement',
    summary:
      'The talks closed after two days of overtime without a cover decision, the first time since 2009. The proposed “Antalya pact” was rejected in the final hours. Countries did agree on a Just Transition work programme and launched a new global check on whether climate pledges are being met.',
    inGreenOrb:
      'With less pressure from the negotiations, company-level disclosure matters more. GreenOrb flags net-zero targets that have no interim milestone.',
    sources: [
      { label: 'UN News', url: 'https://news.un.org/en/story/2026/11/1168855' },
      { label: 'Carbon Brief', url: 'https://www.carbonbrief.org/cop31-key-outcomes-agreed-at-the-un-climate-talks-in-antalya' },
    ],
  },
  {
    id: 'brsr-core-1000',
    date: '2026-04',
    region: 'India',
    topic: 'BRSR',
    title: 'BRSR Core assessment or assurance reaches the top 1,000 listed companies',
    summary:
      'From FY2026-27 the top 1,000 listed companies by market capitalisation must have their BRSR Core figures independently assessed or assured, the last step of SEBI’s phased rollout. Since March 2025 companies may choose assessment instead of reasonable assurance, and value-chain disclosure is voluntary.',
    inGreenOrb:
      'BRSR Core covers emissions, energy, water, waste and more. Each company page shows which of these GreenOrb found and whether the report says they were assured.',
    sources: [
      { label: 'ESG World News', url: 'https://esgworldnews.com/sebi-brsr-core-top-1000-companies-fy-2026-27/' },
      { label: 'Anuj Desai & Associates', url: 'https://anujdesaiassociates.com/insights/blog/sebi-lodr-brsr-latest-changes-2026-27' },
    ],
  },
  {
    id: 'issb-s2-amendments',
    date: '2026-11-04',
    region: 'Global',
    topic: 'Standards',
    title: 'ISSB standards spread; IFRS S2 reliefs apply from 2027',
    summary:
      'The IFRS Foundation lists 23 jurisdictional profiles for IFRS S1 and S2. The December 2025 amendments to IFRS S2, effective from 1 January 2027, add reliefs for financed emissions and GHG measurement.',
    inGreenOrb: 'Scope 1, 2 and 3 are extracted the same way whatever the framework, so ISSB and BRSR reports can be compared.',
    sources: [{ label: 'ESGsource', url: 'https://esgsource.com/issb-s1-s2-guide' }],
  },
  {
    id: 'sbti-v2',
    date: '2026-06-11',
    region: 'Global',
    topic: 'Targets',
    title: 'SBTi publishes version 2 of its Corporate Net-Zero Standard',
    summary:
      'Version 2.0, the largest revision since 2021, was published on 11 June 2026. Companies can have targets validated against it from 1 February 2027.',
    inGreenOrb: 'Net-zero claims without an interim target are flagged for review.',
    sources: [{ label: 'Seedling', url: 'https://www.seedling.earth/en-us/post/the-sbti-corporate-net-zero-standard-v2-0-explained' }],
  },
  {
    id: 'eu-omnibus',
    date: '2026-02-24',
    region: 'European Union',
    topic: 'CSRD',
    title: 'EU narrows CSRD to companies with over 1,000 employees',
    summary:
      'Directive (EU) 2026/470 (“Omnibus I”) limits the CSRD to companies with more than 1,000 employees and over €450 million turnover, for financial years from 2027. Due-diligence duties (CSDDD) apply to groups above 5,000 employees and €1.5 billion from July 2029. Member states must transpose the CSRD changes by March 2027.',
    inGreenOrb: 'Fewer EU companies will publish full ESRS statements. Voluntary reports can still be added and checked.',
    sources: [
      { label: 'Council of the EU', url: 'https://www.consilium.europa.eu/en/press/press-releases/2026/02/24/council-signs-off-simplification-of-sustainability-reporting-and-due-diligence-requirements-to-boost-eu-competitiveness/' },
      { label: 'Euronext', url: 'https://www.corporatesolutions.euronext.com/blog/eu-omnibus-directive-csrd-csddd' },
    ],
  },
  {
    id: 'india-ccts',
    date: '2026-01',
    region: 'India',
    topic: 'Carbon market',
    title: 'India’s carbon market widens its emission-intensity targets',
    summary:
      'Emission-intensity targets under the Carbon Credit Trading Scheme cover about 490 plants in seven sectors from 2025-26. In January 2026 targets were notified for 208 more entities in refining, petrochemicals, textiles and secondary aluminium. The first carbon credit certificates were expected in October 2026; no issuance had been announced by early December.',
    inGreenOrb: 'GreenOrb reads absolute Scope 1 and 2 emissions for these plants’ parent companies. Intensity per unit of output is not extracted yet.',
    sources: [
      { label: 'Climate Decode', url: 'https://climate-decode.com/insights/india-ccts-series/india-ccts-first-issuance' },
      { label: 'EZ Sustainability', url: 'https://ezsustainability.com/en/blog/india-carbon-credit-trading-scheme-ccts-explained-intensity-targets-for-nine-industries' },
    ],
  },
];
