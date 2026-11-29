import { createContext, useContext, useEffect, useState } from 'react';
import createGraphClient from './client';

const GraphContext = createContext(null);
export const useGraph = () => useContext(GraphContext);

export default function GraphProvider({ children }) {
  const [generation, setGeneration] = useState(0);
  const [state, setState] = useState({ status: 'loading', progress: 0, label: 'Loading the demo graph' });
  useEffect(() => {
    let active = true;
    const update = (value) => { if (active) setState((previous) => ({ ...previous, ...value })); };
    const client = createGraphClient(update, (error) => update({ status: 'error', error: error.message }));
    update({ status: 'loading', client, overview: null, error: null, progress: 0 });
    client.request('init').then((overview) => update({ status: 'ready', overview })).catch((error) => update({ status: 'error', error: error.message }));
    return () => { active = false; client.close(); };
  }, [generation]);
  const reset = () => { setState((previous) => ({ ...previous, status: 'loading', overview: null, progress: 0 })); setGeneration((value) => value + 1); };
  return <GraphContext.Provider value={{ ...state, reset, generation }}>{children}</GraphContext.Provider>;
}
