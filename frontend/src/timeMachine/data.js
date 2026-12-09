export const base = '/time-machine'
export const runPath = (id, page = '') => `${base}/games/${id}${page ? `/${page}` : ''}`

export const eras = [
  { id: 'rate-hikes', date: '2022-01-03', market: 'ALL', days: 365, ko: '금리 인상', en: 'Rate Hikes', color: 'ochre' },
  { id: 'covid', date: '2020-01-02', market: 'ALL', days: 365, ko: '코로나 폭락', en: 'COVID Crash', color: 'plum' },
  { id: 'korea-rally', date: '2017-01-02', market: 'KR', days: 365, ko: '한국 증시 상승장', en: 'Korean Rally', color: 'teal' },
  { id: 'bull-run', date: '2009-03-09', market: 'US', days: 3650, ko: '장기 강세장', en: 'The 10-Year Bull Run', color: 'olive' },
  { id: 'financial-crisis', date: '2008-06-16', market: 'ALL', days: 580, ko: '금융 위기', en: 'Financial Crisis', color: 'rose' },
  { id: 'dot-com', date: '2000-03-10', market: 'US', days: 1095, ko: '닷컴 버블', en: 'Dot-Com Bubble', color: 'purple' },
  { id: 'imf', date: '1997-11-03', market: 'KR', days: 365, ko: '외환 위기', en: 'Asian Financial Crisis', color: 'rose' },
  { id: 'nineties', date: '1995-01-03', market: 'US', days: 1825, ko: '90년대 호황', en: 'The 1990s Boom', color: 'teal' },
  { id: 'black-monday', date: '1987-05-18', market: 'US', days: 580, ko: '블랙 먼데이', en: 'Black Monday', color: 'purple' },
  { id: 'high-rates', date: '1980-01-02', market: 'US', days: 1095, ko: '고금리 시대', en: 'High Rates', color: 'ochre' },
]

export const eligibleEras = (windows) => eras.filter((era) => {
  const end = new Date(Date.parse(era.date) + era.days * 86_400_000).toISOString().slice(0, 10)
  return windows.some(w => w.market === era.market && w.start_date <= era.date && end <= w.end_date)
})

export function formattedDate(value, lang) {
  if (!value) return '—'
  return new Intl.DateTimeFormat(lang, {
    year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC',
  }).format(new Date(`${value}T00:00:00Z`))
}

export function money(value, currency, lang) {
  if (value == null) return '—'
  return new Intl.NumberFormat(lang, { style: 'currency', currency, maximumFractionDigits: currency === 'USD' ? 2 : 0 })
    .format(Number(value))
}

export function percent(value, lang) {
  if (value == null) return '—'
  return new Intl.NumberFormat(lang, {
    style: 'percent', signDisplay: 'exceptZero', maximumFractionDigits: 1,
  }).format(Number(value))
}
