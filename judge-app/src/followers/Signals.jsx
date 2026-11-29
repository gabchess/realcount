export default function Signals({ account }) {
  return <section className="panel"><h2>{account.score} profile points</h2><p>Points are reasons to inspect a profile.</p><div className="signal-list">{account.flags.map((flag) => <details key={flag.code}><summary>{flag.label}<span>{flag.weight} {flag.weight === 1 ? 'point' : 'points'}</span></summary><pre>{JSON.stringify(JSON.parse(flag.evidence), null, 2)}</pre></details>)}</div>{!account.flags.length && <p>No profile flags recorded.</p>}</section>;
}
