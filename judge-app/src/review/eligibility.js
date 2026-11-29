export default function isReviewEligible(account, hasProtection) {
  return Boolean(account && ['dormant', 'low_signal', 'ring'].includes(account.tier) && !hasProtection);
}
