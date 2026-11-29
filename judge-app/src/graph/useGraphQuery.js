import { useEffect, useState } from 'react';
import { useGraph } from './GraphProvider';

export default function useGraphQuery(op, args) {
  const { client, status, generation } = useGraph();
  const [version, setVersion] = useState(0);
  const [state, setState] = useState({ data: undefined, loading: true, error: null });
  const key = JSON.stringify(args);
  useEffect(() => {
    let active = true;
    if (status !== 'ready') return;
    setState({ data: undefined, loading: true, error: null });
    client.request(op, JSON.parse(key)).then((data) => { if (active) setState({ data, loading: false, error: null }); }).catch((error) => { if (active) setState({ data: undefined, loading: false, error: error.message }); });
    return () => { active = false; };
  }, [client, status, generation, op, key, version]);
  return { ...state, reload: () => setVersion((value) => value + 1) };
}
