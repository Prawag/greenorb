// Regulatory and market developments that change what sustainability reports must contain.
// Curated by hand: add new items at the top. `date` is when the development happened or was
// announced (YYYY-MM-DD, or YYYY-MM when only the month is known); `checked` is when the entry was last reviewed against its sources.
export const UPDATES_CHECKED = '2026-12-16';

export const UPDATES = [
  {
    id: 'imo-nzf-deferred',
    date: '2026-12-04',
    region: 'Global',
    topic: 'Climate policy',
    title: 'Shipping’s global carbon price is deferred again',
    summary:
      'Member states of the International Maritime Organization deferred, for the second time, a decision to adopt the Net-Zero Framework, which would put a price on shipping emissions worldwide.',
    inGreenOrb: 'Shipping and logistics companies report fuel emissions as Scope 1; compare them on the map with the Emissions layer.',
    sources: [{ label: 'WRI statement', url: 'https://www.wri.org/news/statement-another-delay-imo-leaves-shipping-industry-without-certainty-it-needs' }],
  },
  {
    id: 'issb-nature-ed',
    date: '2026-10-22',
    region: 'Global',
    topic: 'Standards',
    title: 'ISSB proposes nature-related disclosures',
    summary:
      'The ISSB published an exposure draft on nature-related disclosures, building on the TNFD recommendations. In December the IFRS Foundation published a comparison of the proposals with TNFD. Comments are open until February 2027.',
    inGreenOrb: 'Water withdrawal and waste are already read from reports; land and biodiversity metrics are the next to add once the standard settles.',
    sources: [
      { label: 'IFRS Foundation', url: 'https://www.ifrs.org/news-and-events/news/2026/10/issb-consults-on-proposals-nature-related-disclosures/' },
      { label: 'ISSB vs TNFD comparison', url: 'https://www.ifrs.org/news-and-events/news/2026/12/comparison-proposed-nature-related-disclosures-tnfd-recommendations-publication/' },
    ],
  },
  {
    id: 'epa-ghgrp-deadline',
    date: '2026-10-14',
    region: 'United States',
    topic: 'Climate disclosure',
    title: 'EPA pushes facility emissions reporting for 2025 to March 2027',
    summary:
      'The Environmental Protection Agency extended the deadline for reporting 2025 data under its Greenhouse Gas Reporting Program to 10 March 2027, while it reconsiders the programme.',
    inGreenOrb: 'Company-level Scope 1 in US sustainability reports remains the main public source while facility data is delayed.',
    sources: [
      { label: 'Federal Register', url: 'https://www.federalregister.gov/documents/2026/10/14/2026-20982/extending-the-reporting-deadline-under-the-greenhouse-gas-reporting-rule-for-reporting-year-2025-to' },
      { label: 'SBA Office of Advocacy', url: 'https://advocacy.sba.gov/2026/10/15/epa-extends-greenhouse-gas-reporting-rule-deadline-2/' },
    ],
  },
  {
    id: 'ghgp-scope2-feedback',
    date: '2026-07-29',
    region: 'Global',
    topic: 'Standards',
    title: 'Scope 2 rewrite: consultation pushes back on hourly matching',
    summary:
      'The GHG Protocol published feedback on its Scope 2 consultation, which drew nearly 1,100 responses. Hourly matching and deliverability requirements for market-based claims had low support, and the revised plan keeps two market-based methods. A joint standard with ISO is planned for 2028.',
    inGreenOrb: 'GreenOrb keeps location-based and market-based Scope 2 apart and uses market-based when a report gives both.',
    sources: [
      { label: 'GHG Protocol', url: 'https://ghgprotocol.org/scope-2-public-consultation-feedback' },
      { label: 'ESG News', url: 'https://esgnews.com/ghg-protocol-scope-2-market-based-methods/' },
    ],
  },
  {
    id: 'esrs-simplified',
    date: '2026-07-03',
    region: 'European Union',
    topic: 'CSRD',
    title: 'EU adopts simplified sustainability reporting standards (ESRS)',
    summary:
      'The European Commission adopted Delegated Regulation (EU) 2026/1563 with revised, shorter ESRS and a voluntary standard for smaller companies. It was published in the Official Journal on 21 September.',
    inGreenOrb: 'The core climate datapoints (Scope 1, 2 and 3, energy, water and waste) remain in the simplified standards.',
    sources: [
      { label: 'European Commission', url: 'https://finance.ec.europa.eu/news/commission-adopts-revised-sustainability-reporting-standards-reduce-administrative-burdens-eu-2026-07-03_en' },
      { label: 'EUR-Lex', url: 'https://eur-lex.europa.eu/eli/reg_del/2026/1563/oj/eng' },
    ],
  },
  {
    id: 'aasb-group2',
    date: '2026-07-01',
    region: 'Asia-Pacific',
    topic: 'Climate disclosure',
    title: 'Australia’s mandatory climate reporting reaches mid-sized companies',
    summary:
      'Group 2 entities must report under AASB S2 for financial years starting on or after 1 July 2026, after the largest (Group 1) companies started in 2025.',
    inGreenOrb: 'AASB S2 follows ISSB, so Australian reports can be read and compared the same way as others.',
    sources: [{ label: 'Utilified', url: 'https://utilified.com/insights/aasb-s2-group-2-reporting-obligations-2026' }],
  },
  {
    id: 'india-ndc-2035',
    date: '2026-04-24',
    region: 'India',
    topic: 'Climate policy',
    title: 'India submits its 2031–2035 climate pledge',
    summary:
      'India’s third Nationally Determined Contribution, covering 2031 to 2035, was recorded with the UN after Cabinet approval. It sets the next phase of national targets under the Paris Agreement.',
    inGreenOrb: 'Company emission trends on GreenOrb show how India’s largest emitters are moving against national goals.',
    sources: [
      { label: 'UNFCCC NDC registry', url: 'https://unfccc.int/node/656817' },
      { label: 'Drishti IAS summary', url: 'https://www.drishtiias.com/daily-updates/daily-news-analysis/indias-nationally-determined-contribution-2031-2035' },
    ],
  },
  {
    id: 'eu-2040',
    date: '2026-03-11',
    region: 'European Union',
    topic: 'Climate policy',
    title: 'EU writes a 90% emissions cut by 2040 into law',
    summary:
      'Regulation (EU) 2026/667 amends the European Climate Law with a binding 2040 target: a 90% cut in net greenhouse gas emissions from 1990 levels. The second emissions trading system for buildings and road transport (ETS2) was pushed to 2028.',
    inGreenOrb: 'Suppliers to EU companies will be asked for more emissions data; sourced Scope 1 and 2 figures make that easier.',
    sources: [
      { label: 'Council of the EU', url: 'https://www.consilium.europa.eu/en/press/press-releases/2026/03/05/2040-climate-target-council-gives-final-green-light/' },
      { label: 'EUR-Lex', url: 'https://eur-lex.europa.eu/eli/reg/2026/667/oj/eng' },
    ],
  },
  {
    id: 'uk-srs',
    date: '2026-02-25',
    region: 'United Kingdom',
    topic: 'Standards',
    title: 'UK publishes its Sustainability Reporting Standards',
    summary:
      'The Department for Business and Trade published UK SRS S1 and S2, based on the ISSB standards. The FCA then finalised rules (PS26/19) requiring listed companies to report against them on a comply-or-explain basis.',
    inGreenOrb: 'UK listed companies’ climate reports follow the same structure as ISSB reports elsewhere.',
    sources: [
      { label: 'GOV.UK', url: 'https://www.gov.uk/government/publications/uk-sustainability-reporting-standards-uk-srs-s1-and-uk-srs-s2' },
      { label: 'FCA PS26/19', url: 'https://www.fca.org.uk/publications/policy-statements/ps26-19-aligning-listed-issuers-sustainability-disclosures-international-standards' },
    ],
  },
  {
    id: 'ssbj-law',
    date: '2026-02',
    region: 'Asia-Pacific',
    topic: 'Standards',
    title: 'Japan makes SSBJ sustainability standards mandatory',
    summary:
      'Japan’s Financial Services Agency made the SSBJ standards, which incorporate IFRS S1 and S2, a legal requirement. The first companies, on the Prime Market with a market value of at least ¥3 trillion, report for financial years starting on or after 1 April 2027.',
    inGreenOrb: 'Japanese reports already in the archive can be compared with Indian and EU peers on the same metrics.',
    sources: [
      { label: 'Green Calculus', url: 'https://greencalculus.com/standards/japan-ssbj-sustainability-disclosure-standards/' },
      { label: 'EcoActive', url: 'https://ecoactivetech.com/japan-sustainability-reporting-mandate-2027/' },
    ],
  },
  {
    id: 'epa-endangerment',
    date: '2026-02-12',
    region: 'United States',
    topic: 'Climate policy',
    title: 'US EPA rescinds its 2009 greenhouse gas endangerment finding',
    summary:
      'The EPA finalised the rescission of the finding that underpinned federal greenhouse gas rules for vehicles and other sources.',
    inGreenOrb: 'With fewer federal rules, voluntary and state-level disclosure (such as California’s SB 253) carries more weight.',
    sources: [{ label: 'US EPA', url: 'https://www.epa.gov/regulations-emissions-vehicles-and-engines/final-rule-rescission-greenhouse-gas-endangerment' }],
  },
  {
    id: 'cbam-definitive',
    date: '2026-01-01',
    region: 'European Union',
    topic: 'Carbon market',
    title: 'EU carbon border charge enters its definitive phase',
    summary:
      'From 1 January 2026, importers of steel, aluminium, cement, fertilisers, hydrogen and electricity into the EU owe CBAM certificates for the emissions embedded in those goods. Certificate sales start on 1 February 2027 and the first annual declaration is due on 30 September 2027.',
    inGreenOrb: 'Indian steel, aluminium and cement exporters are on the map; search Products for steel or aluminium to see who sells what.',
    sources: [
      { label: 'CBAM Tools', url: 'https://cbam-tools.com/deadlines' },
      { label: 'Timeline for Indian exporters', url: 'https://carbonsettle.com/blog/2026-02-04-cbam-phase-in-timeline-key-dates-for-indian-exporters' },
    ],
  },
  {
    id: 'hkex-largecap',
    date: '2026-01-01',
    region: 'Asia-Pacific',
    topic: 'Climate disclosure',
    title: 'Hong Kong’s largest listed companies must make full climate disclosures',
    summary:
      'Under Part D of the HKEX ESG Code, aligned with IFRS S2, LargeCap issuers make full climate disclosures for financial years from 2026. Scope 1 and 2 emissions have been mandatory for all issuers since 2025.',
    inGreenOrb: 'Hong Kong and mainland Chinese reports in the archive gain comparable Scope 1 and 2 figures.',
    sources: [{ label: 'BDO Hong Kong', url: 'https://www.bdo.com.hk/en-gb/insights/articles/esg-disclosure-compliance-for-hong-kong-listed-companies-fy2026' }],
  },
  {
    id: 'china-climate-standard',
    date: '2025-12-19',
    region: 'Asia-Pacific',
    topic: 'Standards',
    title: 'China issues its first corporate climate disclosure standard',
    summary:
      'China’s Ministry of Finance and other authorities released Corporate Sustainability Disclosure Standard No. 1 – Climate (Trial), aligned with the ISSB’s climate standard.',
    inGreenOrb: 'Chinese companies’ climate figures should become more comparable with the rest of the world.',
    sources: [{ label: 'ESG Today', url: 'https://www.esgtoday.com/china-releases-corporate-climate-reporting-standard/' }],
  },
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

// Dates ahead that change what reports contain or when they appear. Sorted by date.
export const DEADLINES = [
  { date: '2027-01-24', region: 'India', what: 'Comments close on SEBI’s ESG rating provider proposals', ref: 'sebi-erp-consultation' },
  { date: '2027-02-01', region: 'European Union', what: 'CBAM certificates go on sale', ref: 'cbam-definitive' },
  { date: '2027-02-01', region: 'Global', what: 'SBTi starts validating targets against Net-Zero Standard v2', ref: 'sbti-v2' },
  { date: '2027-02', region: 'Global', what: 'Comments close on the ISSB’s nature-related proposals', ref: 'issb-nature-ed' },
  { date: '2027-03-10', region: 'United States', what: 'EPA facility emissions reports for 2025 due', ref: 'epa-ghgrp-deadline' },
  { date: '2027-03-19', region: 'European Union', what: 'Member states must have transposed the narrower CSRD', ref: 'eu-omnibus' },
  { date: '2027-03-31', region: 'India', what: 'FY2026-27 ends: the first year of BRSR Core assessment or assurance for the top 1,000', ref: 'brsr-core-1000' },
  { date: '2027-04-01', region: 'Asia-Pacific', what: 'Japan’s largest Prime Market companies start reporting under SSBJ', ref: 'ssbj-law' },
  { date: '2027-09-30', region: 'European Union', what: 'First annual CBAM declaration and certificate surrender', ref: 'cbam-definitive' },
];
