import GraphProvider from '@/graph/GraphProvider';
import AppHeader from './AppHeader';

export default function AppShell({ children }) {
  return <GraphProvider><a className="skip-link" href="#main-content">Skip to content</a><AppHeader />
    <main id="main-content" className="container app-main" tabIndex="-1">{children}</main>
    <footer className="container app-footer"><p>This demo loads an exported fictional graph. Practice stays in this tab and clears on refresh.</p>
      <a href="https://github.com/gabchess/realcount" target="_blank" rel="noreferrer">Source and method</a>
    </footer></GraphProvider>;
}
