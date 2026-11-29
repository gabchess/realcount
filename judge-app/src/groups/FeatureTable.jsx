import { featureLabels } from './featureLabels';
import { number } from '@/followers/labels';

export default function FeatureTable({ features, pairs = false }) {
  return (
    <div className="evidence-table" role="table" aria-label="Shared feature evidence">
      <div className="evidence-head" role="row">
        <span role="columnheader">Shared feature</span>
        <span role="columnheader">Observed value</span>
        {pairs && <span role="columnheader">Pairs</span>}
      </div>
      {features.map((feature) => (
        <div className="evidence-row" role="row" key={`${feature.relation}:${feature.value}`}>
          <div role="cell"><strong>{featureLabels[feature.relation]}</strong><code>{feature.relation}</code></div>
          <code role="cell">{feature.value}</code>
          {pairs && (
            <span role="cell">
              {number(feature.pair_count)}
              <span className="pair-unit" aria-hidden="true">{feature.pair_count === 1 ? ' pair' : ' pairs'}</span>
            </span>
          )}
        </div>
      ))}
    </div>
  );
}
