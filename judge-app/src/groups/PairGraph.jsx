import { featureLabels } from './featureLabels';

export default function PairGraph({ id, peer, features }) {
  return <figure className="pair-figure" aria-label={`Shared features between ${id} and ${peer}`}><div className="pair-accounts"><code>{id}</code><code>{peer}</code></div>
    <div className="pair-paths">{features.map((feature) => <div className="pair-path" key={`${feature.relation}:${feature.value}`}><span className="graph-edge" aria-hidden="true" /><div className="feature-node"><strong>{featureLabels[feature.relation]}</strong><code>{feature.relation}</code><span>{feature.value}</span></div><span className="graph-edge reverse" aria-hidden="true" /></div>)}</div>
    <figcaption>Both followers link to each shared feature.</figcaption></figure>;
}
