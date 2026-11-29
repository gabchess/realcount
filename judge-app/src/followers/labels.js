export const tierLabels = { healthy: 'Healthy / below threshold', dormant: 'Dormant', low_signal: 'Low-signal', protected: 'Protected by graph evidence', ring: 'Look-alike group' };
export const number = (value) => new Intl.NumberFormat('en-US').format(value);
export const percent = (value, total) => `${total ? Math.round(value * 10000 / total) / 100 : 0}%`;
export const utc = (value) => value ? value.replace('T', ' ').replace(/Z$|\+00:00$/, ' UTC') : 'Unknown';
